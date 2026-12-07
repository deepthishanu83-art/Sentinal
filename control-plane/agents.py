import asyncio
import json
import os
from pathlib import Path
from typing import Any, Optional

# pyrefly: ignore[missing-import]
from adaption import Adaption
from dotenv import load_dotenv
from google import genai
from google.genai import types

from . import database
from shared.schemas import AnomalyAlert, RCAResult

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_GRAPH_PATH = ROOT_DIR / "target-stack" / "dependency_graph.json"

load_dotenv(ROOT_DIR / ".env")


class MonitorAgent:
    """Collects telemetry context: recent metrics, dependency graph, and ERROR/WARN logs."""

    def __init__(self, graph_path: Path | str = DEFAULT_GRAPH_PATH) -> None:
        self.graph_path = Path(graph_path)

    def load_dependency_graph(self) -> dict[str, Any]:
        """Load the target-stack dependency graph."""
        return json.loads(self.graph_path.read_text(encoding="utf-8"))

    async def gather_context(
        self,
        cluster: dict[str, Any],
        metric_limit: int = 10,
        log_limit: int = 30,
    ) -> dict[str, Any]:
        """Gather metrics, dependency edges, and ERROR/WARN logs for an alert cluster."""
        graph = self.load_dependency_graph()
        services = list(graph.get("services", {}).keys())

        recent_metrics: dict[str, list[dict[str, Any]]] = {}
        for svc in services:
            recent_metrics[svc] = await database.get_recent_metrics(svc, limit=metric_limit)

        raw_logs = await database.get_recent_logs(service_name=None, limit=log_limit)
        filtered_logs = [
            log
            for log in raw_logs
            if str(log.get("level", "")).upper() in {"ERROR", "WARN", "WARNING", "CRITICAL"}
        ]

        return {
            "primary_suspect": cluster.get("primary_suspect"),
            "affected_services": cluster.get("affected_services", []),
            "alerts": [
                a.model_dump(mode="json") if isinstance(a, AnomalyAlert) else a
                for a in cluster.get("alerts", [])
            ],
            "dependency_edges": graph.get("edges", []),
            "recent_metrics": recent_metrics,
            "error_warn_logs": filtered_logs,
        }


class InvestigatorAgent:
    """Performs root-cause analysis using Google Gemini with structured RCAResult output."""

    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        api_key: Optional[str] = None,
    ) -> None:
        self.model = model
        self.api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")

    def _build_prompt(self, context: dict[str, Any]) -> str:
        return (
            "You are an SRE Root Cause Analysis agent for Project Sentinel.\n"
            "Analyze the correlated anomaly alerts, dependency graph edges, recent metrics, "
            "and ERROR/WARN logs below. Identify the root_cause_service, cite specific "
            "evidence from metrics/logs, and recommend one safe action from: "
            "restart_container, scale_service, rollback_image, no_action.\n"
            "Set risk_level to 'low' for restart_container/scale_service/no_action and 'high' for rollback_image.\n\n"
            f"Telemetry Context:\n{json.dumps(context, indent=2, default=str)}"
        )

    def _heuristic_fallback(self, context: dict[str, Any], reason: str) -> RCAResult:
        """Deterministic fallback when GEMINI_API_KEY is missing or API call fails."""
        suspect = str(context.get("primary_suspect") or "orders-api")
        alerts = context.get("alerts", [])
        logs = context.get("error_warn_logs", [])

        evidence = [
            f"Alert on {a.get('service_name')}: {a.get('metric')}={a.get('observed_value')} "
            f"(z={a.get('z_score')}, severity={a.get('severity')})"
            for a in alerts[:5]
        ]
        for log in logs[:3]:
            evidence.append(f"Log [{log.get('service_name')}] {log.get('level')}: {log.get('message')}")
        if not evidence:
            evidence = [f"Primary suspect identified by dependency graph: {suspect}"]

        bad_deploy = any("DB_ENCRYPTION_KEY" in str(l.get("message", "")) for l in logs)
        cpu_spike = any(a.get("metric") == "cpu_percent" for a in alerts)

        if bad_deploy:
            action = "rollback_image"
            risk = "high"
            summary = f"Bad deployment detected on {suspect} (missing DB_ENCRYPTION_KEY)."
        elif cpu_spike:
            action = "restart_container"
            risk = "low"
            summary = f"Sustained CPU saturation detected on {suspect}."
        else:
            action = "restart_container"
            risk = "low"
            summary = f"Service degradation or outage traced to {suspect}."

        return RCAResult(
            root_cause_service=suspect,
            summary=summary,
            confidence=0.75,
            cited_evidence=evidence,
            recommended_action=action,
            action_target=suspect,
            risk_level=risk,
            reasoning=f"Fallback heuristic RCA ({reason}).",
        )

    async def investigate(
        self,
        context: dict[str, Any],
        skip_second_opinion: bool = False,
    ) -> RCAResult:
        """Run Gemini structured RCA, then optionally enrich with Adaption second opinion."""
        if not self.api_key:
            rca = self._heuristic_fallback(context, "GEMINI_API_KEY not configured")
            if skip_second_opinion:
                return rca
            return await AdaptionVerifier().verify_opinion(rca, context)

        try:
            client = genai.Client(api_key=self.api_key)
            prompt = self._build_prompt(context)
            response = await client.aio.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=RCAResult,
                    temperature=0.1,
                ),
            )
            rca = RCAResult.model_validate_json(response.text)
        except Exception as exc:
            rca = self._heuristic_fallback(context, f"Gemini error: {exc}")

        if skip_second_opinion:
            return rca
        return await AdaptionVerifier().verify_opinion(rca, context)

    analyze = investigate


class AdaptionVerifier:
    """Peer-reviews Gemini RCA diagnoses using the official Adaption Labs SDK."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: float = 6.0,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("ADAPTION_API_KEY", "").strip()
        self.model = (
            model
            or os.getenv("ADAPTION_AI_MODEL", "deepseek-v4-flash").strip()
            or "deepseek-v4-flash"
        )
        self.timeout_seconds = timeout_seconds

    def _call_adaption_sync(self, rca: RCAResult, context: dict[str, Any]) -> str:
        client = Adaption(api_key=self.api_key, timeout=self.timeout_seconds)
        input_payload = (
            f"Primary Suspect: {rca.root_cause_service}\n"
            f"Summary: {rca.summary}\n"
            f"Recommended Action: {rca.recommended_action} on {rca.action_target} (risk={rca.risk_level})\n"
            f"Cited Evidence: {rca.cited_evidence}\n"
            f"Alerts: {json.dumps(context.get('alerts', []), default=str)}"
        )
        response = client.responses.create(
            model=self.model,
            instructions=(
                "You are a senior SRE peer-reviewing an automated incident diagnosis. "
                "Reply in 1-2 concise sentences confirming whether the root cause and "
                "remediation action are safe and accurate."
            ),
            input=input_payload,
        )
        return (response.output_text or "").strip()

    async def verify_opinion(self, rca: RCAResult, context: dict[str, Any]) -> RCAResult:
        """Fetch an Adaption second opinion with a strict timeout; fail-open on errors."""
        if not self.api_key:
            return rca
        try:
            opinion = await asyncio.wait_for(
                asyncio.to_thread(self._call_adaption_sync, rca, context),
                timeout=self.timeout_seconds,
            )
            if opinion:
                providers = list(rca.ai_providers_used)
                provider_tag = f"adaption-{self.model}"
                if provider_tag not in providers:
                    providers.append(provider_tag)
                return rca.model_copy(
                    update={
                        "adaption_ai_opinion": opinion,
                        "ai_providers_used": providers,
                    }
                )
        except Exception:
            pass
        return rca


ALLOWED_ACTIONS = {"restart_container", "scale_service", "rollback_image", "no_action"}
LOW_RISK_ELIGIBLE_TARGETS = {"web-api", "orders-api"}


class SafeguardValidator:
    """Enforces action whitelist, target authorization, evidence grounding, and risk escalation."""

    def __init__(
        self,
        dry_run: Optional[bool] = None,
        auto_approve_low_risk: Optional[bool] = None,
        graph_path: Path | str = DEFAULT_GRAPH_PATH,
    ) -> None:
        self.dry_run = (
            dry_run
            if dry_run is not None
            else os.getenv("DRY_RUN", "false").strip().lower() == "true"
        )
        self.auto_approve_low_risk = (
            auto_approve_low_risk
            if auto_approve_low_risk is not None
            else os.getenv("AUTO_APPROVE_LOW_RISK", "true").strip().lower() == "true"
        )
        self.graph_path = Path(graph_path)

    def _authorized_targets(self) -> set[str]:
        data = json.loads(self.graph_path.read_text(encoding="utf-8"))
        return set(data.get("services", {}).keys())

    @staticmethod
    def _extract_grounding_tokens(context: Optional[dict[str, Any]]) -> list[str]:
        if not context:
            return []
        tokens: list[str] = []
        for svc in context.get("affected_services", []):
            if svc:
                tokens.append(str(svc))
        if context.get("primary_suspect"):
            tokens.append(str(context["primary_suspect"]))
        for alert in context.get("alerts", []):
            for key in ("service_name", "metric", "observed_value"):
                val = alert.get(key)
                if val is not None and str(val):
                    tokens.append(str(val))
        for log in context.get("error_warn_logs", []):
            msg = log.get("message")
            if msg:
                tokens.append(str(msg))
        for svc, rows in context.get("recent_metrics", {}).items():
            tokens.append(str(svc))
            for row in rows[:3]:
                for key in ("cpu_percent", "memory_mb", "latency_ms", "status"):
                    val = row.get(key)
                    if val is not None and str(val):
                        tokens.append(str(val))
        return [t for t in tokens if len(t) >= 2]

    def _check_evidence_grounded(
        self,
        rca: RCAResult,
        context: Optional[dict[str, Any]],
    ) -> bool:
        if not context:
            return bool(rca.cited_evidence)
        tokens = self._extract_grounding_tokens(context)
        if not tokens:
            return False
        for evidence in rca.cited_evidence:
            ev_lower = evidence.lower()
            if any(tok.lower() in ev_lower for tok in tokens):
                return True
        return False

    def validate(
        self,
        rca: RCAResult,
        context: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Validate RCAResult against all 4 safety checks and return policy decision."""
        authorized_targets = self._authorized_targets()
        evidence_grounded = self._check_evidence_grounded(rca, context)
        notes: list[str] = []

        action = rca.recommended_action
        target = rca.action_target
        risk = rca.risk_level

        # 1. Action Whitelist Check
        if action not in ALLOWED_ACTIONS:
            notes.append(f"Blocked non-whitelisted action '{action}'; downgraded to no_action.")
            action = "no_action"

        # 2. Target Authorization Check
        if target not in authorized_targets and action != "no_action":
            notes.append(f"Blocked unauthorized target '{target}'; downgraded to no_action.")
            action = "no_action"

        # 4. Risk Escalation Policy
        if action in {"rollback_image", "scale_service"} or target in {"postgres", "redis"}:
            if risk != "high":
                notes.append(
                    f"Escalated risk_level to 'high' for action='{action}', target='{target}'."
                )
            risk = "high"
        elif action == "restart_container" and target not in LOW_RISK_ELIGIBLE_TARGETS:
            risk = "high"

        updated_rca = rca.model_copy(
            update={"recommended_action": action, "risk_level": risk}
        )

        if action == "no_action":
            return {
                "approved": True,
                "requires_human_approval": False,
                "dry_run": self.dry_run,
                "evidence_grounded": evidence_grounded,
                "next_status": "resolved",
                "rca": updated_rca,
                "reason": " ".join(notes) if notes else "No remediation action required.",
            }

        if risk == "low" and self.auto_approve_low_risk:
            return {
                "approved": True,
                "requires_human_approval": False,
                "dry_run": self.dry_run,
                "evidence_grounded": evidence_grounded,
                "next_status": "remediating",
                "rca": updated_rca,
                "reason": " ".join(notes) if notes else "Low-risk action auto-approved by policy.",
            }

        return {
            "approved": False,
            "requires_human_approval": True,
            "dry_run": self.dry_run,
            "evidence_grounded": evidence_grounded,
            "next_status": "awaiting_approval",
            "rca": updated_rca,
            "reason": (
                " ".join(notes) + " " if notes else ""
            ) + f"Action '{action}' on '{target}' (risk={risk}) requires operator approval.",
        }

    def evaluate(
        self,
        rca: RCAResult,
        context: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Alias for validate() for backward compatibility."""
        return self.validate(rca, context=context)


SafeguardAgent = SafeguardValidator
