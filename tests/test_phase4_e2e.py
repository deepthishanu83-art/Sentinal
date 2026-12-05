import asyncio
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

database = importlib.import_module("control-plane.database")
agents = importlib.import_module("control-plane.agents")
remediator = importlib.import_module("control-plane.remediator")
main_mod = importlib.import_module("control-plane.main")
from shared.schemas import AnomalyAlert, IncidentRecord, RCAResult


class TestPhase4SafeguardsAndAPI(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_db_path = database.DB_PATH
        self._tmpdir = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self._tmpdir.name) / "test_phase4.db"
        asyncio.run(database.init_db())

    def tearDown(self) -> None:
        database.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    def test_safeguard_validator_4_checks(self) -> None:
        validator = agents.SafeguardValidator(dry_run=False, auto_approve_low_risk=True)
        context = {
            "primary_suspect": "orders-api",
            "affected_services": ["orders-api", "web-api"],
            "alerts": [{"service_name": "orders-api", "metric": "cpu_percent", "observed_value": 92.5}],
            "error_warn_logs": [{"message": "CPU saturation detected"}],
            "recent_metrics": {},
        }

        # 1. Unauthorized target -> downgraded to no_action
        bad_target_rca = RCAResult(
            root_cause_service="unknown-svc",
            summary="Bad target",
            confidence=0.9,
            cited_evidence=["orders-api cpu_percent=92.5"],
            recommended_action="restart_container",
            action_target="unknown-svc",
            risk_level="low",
            reasoning="Test",
        )
        res_bad_target = validator.validate(bad_target_rca, context=context)
        self.assertEqual(res_bad_target["rca"].recommended_action, "no_action")
        self.assertTrue(res_bad_target["evidence_grounded"])

        # 2. Risk escalation on postgres even if LLM says low
        pg_rca = RCAResult(
            root_cause_service="postgres",
            summary="DB issue",
            confidence=0.9,
            cited_evidence=["ungrounded text"],
            recommended_action="restart_container",
            action_target="postgres",
            risk_level="low",
            reasoning="Test",
        )
        res_pg = validator.validate(pg_rca, context=context)
        self.assertEqual(res_pg["rca"].risk_level, "high")
        self.assertFalse(res_pg["approved"])
        self.assertFalse(res_pg["evidence_grounded"])

        # 3. Low-risk restart_container on orders-api -> auto-approved
        ok_rca = RCAResult(
            root_cause_service="orders-api",
            summary="CPU spike",
            confidence=0.95,
            cited_evidence=["orders-api cpu_percent=92.5"],
            recommended_action="restart_container",
            action_target="orders-api",
            risk_level="low",
            reasoning="Test",
        )
        res_ok = validator.validate(ok_rca, context=context)
        self.assertTrue(res_ok["approved"])
        self.assertEqual(res_ok["next_status"], "remediating")
        self.assertTrue(res_ok["evidence_grounded"])

    def test_fastapi_endpoints_reject_and_report(self) -> None:
        now = datetime.now(timezone.utc)
        inc = IncidentRecord(
            incident_id="inc-test-001",
            status="awaiting_approval",
            correlated_alerts=[
                AnomalyAlert(
                    alert_id="a1",
                    service_name="orders-api",
                    metric="cpu_percent",
                    observed_value=95.0,
                    baseline_mean=10.0,
                    z_score=8.0,
                    severity="critical",
                    timestamp=now,
                )
            ],
            rca=RCAResult(
                root_cause_service="orders-api",
                summary="High CPU",
                confidence=0.9,
                cited_evidence=["orders-api cpu_percent=95.0"],
                recommended_action="rollback_image",
                action_target="orders-api",
                risk_level="high",
                reasoning="Test",
            ),
            action_status="awaiting_approval",
            audit_trail=[
                {
                    "timestamp": now.isoformat(),
                    "agent": "SafeguardValidator",
                    "step": "policy_check",
                    "detail": "Requires approval",
                }
            ],
            created_at=now,
        )
        asyncio.run(database.save_incident(inc))

        os.environ["SENTINEL_DISABLE_BG_LOOP"] = "true"
        with TestClient(main_mod.app) as client:
            status_resp = client.get("/api/status")
            self.assertEqual(status_resp.status_code, 200)
            self.assertEqual(status_resp.json()["active_incident_count"], 1)

            reject_resp = client.post("/api/incidents/inc-test-001/reject")
            self.assertEqual(reject_resp.status_code, 200)
            self.assertEqual(reject_resp.json()["action_status"], "rejected")

            report_resp = client.get("/api/incidents/inc-test-001/report")
            self.assertEqual(report_resp.status_code, 200)
            self.assertIn("Post-Incident Recovery Report: inc-test-001", report_resp.json()["markdown"])


async def run_live_e2e() -> int:
    """Run live Docker cpu_burn -> autonomous restart -> resolved -> reset verification."""
    await database.init_db()
    orch = main_mod.SentinelOrchestrator()
    orch.start()
    try:
        # Warm up baseline metrics for 6 seconds
        await asyncio.sleep(6)

        print("[e2e] Injecting cpu_burn into orders-api...")
        subprocess.run(
            [sys.executable, str(ROOT_DIR / "chaos" / "inject.py"), "--scenario", "cpu_burn"],
            check=True,
        )

        resolved_incident = None
        for _ in range(25):
            await asyncio.sleep(1)
            incidents = await database.list_incidents()
            for item in incidents:
                payload = item["payload"]
                if (payload.get("rca") or {}).get("root_cause_service") == "orders-api":
                    if payload["status"] == "resolved":
                        resolved_incident = payload
                        break
            if resolved_incident:
                break

        if not resolved_incident:
            print("[e2e] ERROR: Timed out waiting for orders-api incident to resolve.")
            return 1

        print("[e2e] Incident resolved autonomously!")
        print("Audit trail:", resolved_incident["audit_trail"])
        return 0
    finally:
        await orch.stop()
        subprocess.run(
            [sys.executable, str(ROOT_DIR / "chaos" / "inject.py"), "--scenario", "reset"],
            check=False,
        )


if __name__ == "__main__":
    if "--live" in sys.argv:
        sys.exit(asyncio.run(run_live_e2e()))
    unittest.main()
