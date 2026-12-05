import asyncio
import os
import subprocess
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import docker
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from . import collector, database
from .agents import InvestigatorAgent, MonitorAgent, SafeguardValidator
from .detector import AnomalyDetector, correlate_alerts
from .remediator import RemediatorAgent, VerifierAgent
from shared.schemas import IncidentRecord

ACTIVE_STATUSES = {"open", "awaiting_approval", "remediating", "verifying", "escalated"}


class SentinelOrchestrator:
    """Background autonomous operations loop for Project Sentinel."""

    def __init__(self) -> None:
        self.detector = AnomalyDetector()
        self.monitor = MonitorAgent()
        self.investigator = InvestigatorAgent()
        self.safeguard = SafeguardValidator()
        self.remediator = RemediatorAgent()
        self.verifier = VerifierAgent()
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

    async def _has_active_incident(self, root_cause_service: str) -> bool:
        incidents = await database.list_incidents()
        for item in incidents:
            if item["status"] not in ACTIVE_STATUSES:
                continue
            payload = item.get("payload", {})
            rca = payload.get("rca") or {}
            if rca.get("root_cause_service") == root_cause_service:
                return True
        return False

    async def process_cluster(self, cluster: dict[str, Any]) -> Optional[IncidentRecord]:
        """Run Monitor -> Investigator -> Safeguard -> (Remediate -> Verify) for one cluster."""
        suspect = str(cluster.get("primary_suspect") or "")
        if suspect and await self._has_active_incident(suspect):
            return None

        context = await self.monitor.gather_context(cluster)
        rca = await self.investigator.investigate(context)

        if await self._has_active_incident(rca.root_cause_service):
            return None

        decision = self.safeguard.validate(rca, context=context)
        validated_rca = decision["rca"]

        now = datetime.now(timezone.utc)
        incident = IncidentRecord(
            incident_id=f"inc-{uuid.uuid4().hex[:10]}",
            status="open",
            correlated_alerts=cluster["alerts"],
            rca=validated_rca,
            action_status="pending",
            audit_trail=[
                {
                    "timestamp": now.isoformat(),
                    "agent": "SafeguardValidator",
                    "step": "policy_check",
                    "detail": decision["reason"],
                    "evidence_grounded": decision["evidence_grounded"],
                    "approved": decision["approved"],
                    "dry_run": decision["dry_run"],
                }
            ],
            created_at=now,
            resolved_at=None,
        )

        if decision["next_status"] == "resolved":
            incident.status = "resolved"
            incident.action_status = "no_action"
            incident.resolved_at = datetime.now(timezone.utc)
            await database.save_incident(incident)
            return incident

        if decision["approved"]:
            incident = await self.remediator.execute(incident, dry_run=decision["dry_run"])
            if not decision["dry_run"]:
                incident = await self.verifier.verify(incident)
            else:
                incident.status = "resolved"
                incident.resolved_at = datetime.now(timezone.utc)
                await database.save_incident(incident)
        else:
            incident.status = "awaiting_approval"
            incident.action_status = "awaiting_approval"
            await database.save_incident(incident)

        return incident

    async def run_cycle(
        self,
        docker_client: docker.DockerClient,
        http_client: httpx.AsyncClient,
        services: dict[str, Any],
        last_poll_ts: int,
    ) -> int:
        """Execute a single 3-second Sentinel loop iteration."""
        next_poll_ts = await collector.collect_once(
            docker_client, http_client, services, last_poll_ts
        )
        alerts = await self.detector.detect(list(services.keys()))
        if alerts:
            clusters = correlate_alerts(alerts)
            for cluster in clusters:
                await self.process_cluster(cluster)
        return next_poll_ts

    async def _loop(self) -> None:
        services = collector.load_services()
        docker_client = docker.from_env()
        last_poll_ts = int(time.time()) - 5

        async with httpx.AsyncClient(timeout=4.0) as http_client:
            while not self._stop_event.is_set():
                cycle_start = time.monotonic()
                try:
                    last_poll_ts = await self.run_cycle(
                        docker_client, http_client, services, last_poll_ts
                    )
                except Exception as exc:
                    print(f"[sentinel] Loop error: {exc}")

                elapsed = time.monotonic() - cycle_start
                sleep_for = max(0.0, 3.0 - elapsed)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_for)
                except asyncio.TimeoutError:
                    pass

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            await self._task


orchestrator = SentinelOrchestrator()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await database.init_db()
    if os.getenv("SENTINEL_DISABLE_BG_LOOP", "false").lower() != "true":
        orchestrator.start()
    try:
        yield
    finally:
        await orchestrator.stop()


app = FastAPI(title="Project Sentinel Control Plane", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _load_incident_or_404(rows: list[dict[str, Any]], incident_id: str) -> IncidentRecord:
    for row in rows:
        if row["incident_id"] == incident_id:
            return IncidentRecord.model_validate(row["payload"])
    raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")


@app.get("/api/status")
async def get_status() -> dict[str, Any]:
    """Return latest ServiceHealth per service, dependency graph, and active incident count."""
    graph = orchestrator.monitor.load_dependency_graph()
    services = list(graph.get("services", {}).keys())
    latest_health: dict[str, Any] = {}
    for svc in services:
        rows = await database.get_recent_metrics(svc, limit=1)
        latest_health[svc] = rows[0] if rows else None

    incidents = await database.list_incidents()
    active_count = sum(1 for i in incidents if i["status"] in ACTIVE_STATUSES)

    return {
        "services": latest_health,
        "dependency_graph": graph,
        "active_incident_count": active_count,
    }


@app.get("/api/metrics/{service_name}")
async def get_service_metrics(service_name: str) -> dict[str, Any]:
    """Return the last 30 metric points for charting."""
    rows = await database.get_recent_metrics(service_name, limit=30)
    return {"service_name": service_name, "metrics": list(reversed(rows))}


@app.get("/api/incidents")
async def get_incidents() -> dict[str, Any]:
    """Return all incidents ordered newest first."""
    rows = await database.list_incidents()
    return {"incidents": [r["payload"] for r in rows]}


@app.post("/api/incidents/{incident_id}/approve")
async def approve_incident(incident_id: str) -> IncidentRecord:
    """Execute RemediatorAgent + VerifierAgent on an awaiting_approval or escalated incident."""
    rows = await database.list_incidents()
    incident = _load_incident_or_404(rows, incident_id)

    if incident.status not in {"awaiting_approval", "escalated"}:
        raise HTTPException(
            status_code=400,
            detail=f"Incident '{incident_id}' cannot be approved in status '{incident.status}'.",
        )

    incident.audit_trail.append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent": "Operator",
            "step": "approved",
            "detail": f"Operator approved remediation for '{incident_id}'.",
        }
    )
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    incident = await orchestrator.remediator.execute(incident, dry_run=dry_run)
    if not dry_run:
        incident = await orchestrator.verifier.verify(incident)
    else:
        incident.status = "resolved"
        incident.resolved_at = datetime.now(timezone.utc)
        await database.save_incident(incident)
    return incident


@app.post("/api/incidents/{incident_id}/reject")
async def reject_incident(incident_id: str) -> IncidentRecord:
    """Mark an incident rejected and closed in its audit trail."""
    rows = await database.list_incidents()
    incident = _load_incident_or_404(rows, incident_id)

    incident.status = "resolved"
    incident.action_status = "rejected"
    incident.resolved_at = datetime.now(timezone.utc)
    incident.audit_trail.append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent": "Operator",
            "step": "rejected",
            "detail": f"Operator rejected remediation for '{incident_id}'; incident closed.",
        }
    )
    await database.save_incident(incident)
    return incident


@app.get("/api/incidents/{incident_id}/report")
async def get_incident_report(incident_id: str) -> dict[str, Any]:
    """Return a structured Markdown + JSON Post-Incident Recovery Report."""
    rows = await database.list_incidents()
    incident = _load_incident_or_404(rows, incident_id)
    rca = incident.rca

    evidence_md = (
        "\n".join(f"- {item}" for item in rca.cited_evidence)
        if rca and rca.cited_evidence
        else "- None"
    )
    timeline_md = "\n".join(
        f"- `{entry.get('timestamp', '')}` **{entry.get('agent', 'System')}** ({entry.get('step', '')}): {entry.get('detail', '')}"
        for entry in incident.audit_trail
    )

    markdown_report = (
        f"# Post-Incident Recovery Report: {incident.incident_id}\n\n"
        f"- **Status:** {incident.status}\n"
        f"- **Created At:** {incident.created_at.isoformat()}\n"
        f"- **Resolved At:** {incident.resolved_at.isoformat() if incident.resolved_at else 'N/A'}\n"
        f"- **Root Cause Service:** {rca.root_cause_service if rca else 'Unknown'}\n"
        f"- **Summary:** {rca.summary if rca else 'N/A'}\n"
        f"- **Recommended Action:** {rca.recommended_action if rca else 'N/A'} (Target: {rca.action_target if rca else 'N/A'})\n"
        f"- **Action Status:** {incident.action_status}\n\n"
        f"## Cited Evidence\n{evidence_md}\n\n"
        f"## Audit Timeline\n{timeline_md}\n"
    )

    return {
        "incident_id": incident.incident_id,
        "status": incident.status,
        "root_cause": rca.model_dump(mode="json") if rca else None,
        "action_status": incident.action_status,
        "timeline": incident.audit_trail,
        "markdown": markdown_report,
    }


ALLOWED_CHAOS_SCENARIOS = {
    "cpu_burn",
    "memory_leak",
    "latency",
    "crash",
    "bad_deploy",
    "reset",
}
CHAOS_SCRIPT = Path(__file__).resolve().parent.parent / "chaos" / "inject.py"


@app.post("/api/chaos/{scenario}")
async def trigger_chaos(scenario: str) -> dict[str, Any]:
    """Trigger a whitelisted chaos scenario via chaos/inject.py."""
    if scenario not in ALLOWED_CHAOS_SCENARIOS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported scenario '{scenario}'. Allowed: {sorted(ALLOWED_CHAOS_SCENARIOS)}",
        )

    proc = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, str(CHAOS_SCRIPT), "--scenario", scenario],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail=f"Chaos injection failed: {proc.stderr or proc.stdout}",
        )

    return {
        "status": "triggered",
        "scenario": scenario,
        "output": proc.stdout.strip(),
    }
