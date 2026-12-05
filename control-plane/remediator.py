import asyncio
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import docker
import httpx

from . import collector, database
from .agents import ALLOWED_ACTIONS
from shared.schemas import IncidentRecord

ROOT_DIR = Path(__file__).resolve().parent.parent
TARGET_STACK_DIR = ROOT_DIR / "target-stack"
COMPOSE_FILE = TARGET_STACK_DIR / "docker-compose.yml"
COMPOSE_ENV_FILE = TARGET_STACK_DIR / ".env"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _find_docker_bin() -> str:
    found = shutil.which("docker")
    if found:
        return found
    win_default = Path(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe")
    if win_default.exists():
        return str(win_default)
    raise RuntimeError("docker CLI not found in PATH or standard Docker Desktop location.")


class RemediatorAgent:
    """Executes whitelisted container remediation actions via Docker SDK or Compose."""

    def _append_audit(
        self,
        incident: IncidentRecord,
        step: str,
        detail: str,
        **extra: Any,
    ) -> None:
        entry: dict[str, Any] = {
            "timestamp": _now_iso(),
            "agent": "RemediatorAgent",
            "step": step,
            "detail": detail,
        }
        entry.update(extra)
        incident.audit_trail.append(entry)

    def _restart_container(self, target: str) -> str:
        client = docker.from_env()
        containers = client.containers.list(
            all=True,
            filters={"label": f"com.docker.compose.service={target}"},
        )
        if not containers:
            raise RuntimeError(f"No container found for service '{target}'.")
        restarted: list[str] = []
        for container in containers:
            container.restart(timeout=5)
            restarted.append(container.name)
        return f"Restarted container(s): {', '.join(restarted)}"

    def _scale_service(self, target: str) -> str:
        docker_bin = _find_docker_bin()
        cmd = [
            docker_bin,
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "up",
            "-d",
            "--scale",
            f"{target}=2",
            "--no-recreate",
        ]
        subprocess.run(cmd, check=True)
        return f"Scaled '{target}' to 2 replicas."

    def _rollback_image(self, target: str) -> str:
        docker_bin = _find_docker_bin()
        if COMPOSE_ENV_FILE.exists():
            COMPOSE_ENV_FILE.unlink()
        env = os.environ.copy()
        if target == "orders-api":
            env["ORDERS_API_IMAGE"] = "sentinel-orders-api:v1"
        env["INJECT_DELAY_MS"] = "0"
        cmd = [
            docker_bin,
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "up",
            "-d",
            "--no-build",
            target,
        ]
        subprocess.run(cmd, env=env, check=True)
        return f"Rolled back '{target}' to known-good v1 image."

    async def execute(
        self,
        incident: IncidentRecord,
        dry_run: bool = False,
    ) -> IncidentRecord:
        """Execute the incident's recommended remediation action."""
        if incident.rca is None:
            incident.action_status = "skipped:no_rca"
            self._append_audit(incident, "skip", "No RCA attached to incident.")
            await database.save_incident(incident)
            return incident

        action = incident.rca.recommended_action
        target = incident.rca.action_target

        if action not in ALLOWED_ACTIONS:
            incident.action_status = f"blocked:{action}"
            self._append_audit(incident, "blocked", f"Action '{action}' is not whitelisted.")
            await database.save_incident(incident)
            return incident

        if action == "no_action":
            incident.action_status = "no_action"
            self._append_audit(incident, "no_action", "No remediation action required.")
            await database.save_incident(incident)
            return incident

        incident.status = "remediating"
        self._append_audit(
            incident,
            "start",
            f"Executing '{action}' on '{target}' (dry_run={dry_run}).",
        )
        await database.save_incident(incident)

        if dry_run:
            incident.action_status = f"dry_run:{action}"
            self._append_audit(
                incident,
                "simulated",
                f"[DRY_RUN] Simulated '{action}' on '{target}' without mutating containers.",
            )
            await database.save_incident(incident)
            return incident

        try:
            if action == "restart_container":
                msg = await asyncio.to_thread(self._restart_container, target)
            elif action == "scale_service":
                msg = await asyncio.to_thread(self._scale_service, target)
            elif action == "rollback_image":
                msg = await asyncio.to_thread(self._rollback_image, target)
            else:
                msg = f"Unsupported action '{action}'."

            incident.action_status = f"executed:{action}"
            self._append_audit(incident, "executed", msg)
        except Exception as exc:
            incident.action_status = f"failed:{action}"
            self._append_audit(incident, "error", f"Execution failed: {exc}")

        await database.save_incident(incident)
        return incident


class VerifierAgent:
    """Verifies target service recovery after remediation and escalates if recovery fails."""

    async def verify(
        self,
        incident: IncidentRecord,
        wait_seconds: int = 10,
    ) -> IncidentRecord:
        if incident.rca is None:
            return incident

        target = incident.rca.action_target
        incident.status = "verifying"
        incident.audit_trail.append(
            {
                "timestamp": _now_iso(),
                "agent": "VerifierAgent",
                "step": "start",
                "detail": f"Verifying recovery of '{target}' for {wait_seconds}s.",
            }
        )
        await database.save_incident(incident)

        docker_client = docker.from_env()
        health_url = collector.HTTP_HEALTH_ENDPOINTS.get(target)
        samples: list[dict[str, Any]] = []
        healthy_streak = 0

        polls = max(1, wait_seconds // 2)
        async with httpx.AsyncClient(timeout=4.0) as http_client:
            for _ in range(polls):
                d_res = await asyncio.to_thread(
                    collector.inspect_container_sync, docker_client, target, 0
                )
                http_ok, latency_ms = await collector.probe_http_health(http_client, health_url)
                mem_limit = d_res["memory_limit_mb"]
                mem_pct = (d_res["memory_mb"] / mem_limit * 100.0) if mem_limit > 0 else 0.0
                is_healthy = (
                    d_res["running"]
                    and http_ok
                    and latency_ms <= 1000.0
                    and d_res["cpu_percent"] <= 80.0
                    and mem_pct <= 80.0
                )
                samples.append(
                    {
                        "running": d_res["running"],
                        "http_ok": http_ok,
                        "cpu_percent": d_res["cpu_percent"],
                        "memory_mb": d_res["memory_mb"],
                        "latency_ms": latency_ms,
                        "healthy": is_healthy,
                    }
                )
                healthy_streak = healthy_streak + 1 if is_healthy else 0
                await asyncio.sleep(2)

        if samples and samples[-1]["healthy"] and healthy_streak >= 1:
            incident.status = "resolved"
            incident.resolved_at = datetime.now(timezone.utc)
            incident.audit_trail.append(
                {
                    "timestamp": _now_iso(),
                    "agent": "VerifierAgent",
                    "step": "resolved",
                    "detail": f"Service '{target}' verified healthy after remediation.",
                    "verification_metrics": samples[-1],
                }
            )
        else:
            incident.status = "escalated"
            incident.rca = incident.rca.model_copy(
                update={
                    "recommended_action": "rollback_image",
                    "risk_level": "high",
                }
            )
            incident.audit_trail.append(
                {
                    "timestamp": _now_iso(),
                    "agent": "VerifierAgent",
                    "step": "escalated",
                    "detail": "Recovery verification failed; escalated to rollback_image awaiting approval",
                    "verification_metrics": samples[-1] if samples else {},
                }
            )

        await database.save_incident(incident)
        return incident
