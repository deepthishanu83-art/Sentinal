import importlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

database = importlib.import_module("control-plane.database")
detector = importlib.import_module("control-plane.detector")
agents = importlib.import_module("control-plane.agents")
from shared.schemas import AnomalyAlert, RCAResult, ServiceHealth


class TestAnomalyDetector(unittest.TestCase):
    def _make_row(
        self,
        service_name: str = "orders-api",
        status: str = "healthy",
        cpu: float = 10.0,
        mem: float = 64.0,
        mem_limit: float = 256.0,
        latency: float = 25.0,
    ) -> dict:
        return {
            "service_name": service_name,
            "status": status,
            "cpu_percent": cpu,
            "memory_mb": mem,
            "memory_limit_mb": mem_limit,
            "latency_ms": latency,
            "error_rate": 0.0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def test_down_service_triggers_critical_alert(self) -> None:
        det = detector.AnomalyDetector()
        rows = [self._make_row(status="down"), self._make_row(status="healthy")]
        alerts = det.evaluate_series("orders-api", rows, now_monotonic=100.0)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, "critical")
        self.assertEqual(alerts[0].metric, "status")

    def test_cpu_spike_zscore_and_cooldown(self) -> None:
        det = detector.AnomalyDetector(cooldown_seconds=30.0)
        baseline = [self._make_row(cpu=10.0 + (i % 2)) for i in range(15)]
        spike = self._make_row(cpu=92.0)
        # DB returns newest-first
        rows = [spike] + baseline

        alerts = det.evaluate_series("orders-api", rows, now_monotonic=100.0)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].metric, "cpu_percent")
        self.assertEqual(alerts[0].severity, "critical")
        self.assertGreaterEqual(alerts[0].z_score, 2.5)

        # Within 30s cooldown -> suppressed
        suppressed = det.evaluate_series("orders-api", rows, now_monotonic=115.0)
        self.assertEqual(len(suppressed), 0)

        # After 30s cooldown -> emitted again
        after_cooldown = det.evaluate_series("orders-api", rows, now_monotonic=131.0)
        self.assertEqual(len(after_cooldown), 1)

    def test_memory_and_latency_ceilings(self) -> None:
        det = detector.AnomalyDetector()
        baseline = [self._make_row(mem=60.0, latency=20.0) for _ in range(10)]
        breach = self._make_row(mem=225.0, mem_limit=256.0, latency=1800.0)
        rows = [breach] + baseline

        alerts = det.evaluate_series("orders-api", rows, now_monotonic=200.0)
        metrics = {a.metric for a in alerts}
        self.assertIn("memory_mb", metrics)
        self.assertIn("latency_ms", metrics)


class TestAlertCorrelation(unittest.TestCase):
    def test_correlates_within_15s_and_picks_deepest_suspect(self) -> None:
        t0 = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        alerts = [
            AnomalyAlert(
                alert_id="a1",
                service_name="web-api",
                metric="latency_ms",
                observed_value=2600.0,
                baseline_mean=30.0,
                z_score=10.0,
                severity="critical",
                timestamp=t0,
            ),
            AnomalyAlert(
                alert_id="a2",
                service_name="orders-api",
                metric="latency_ms",
                observed_value=2550.0,
                baseline_mean=20.0,
                z_score=10.0,
                severity="critical",
                timestamp=t0 + timedelta(seconds=5),
            ),
            AnomalyAlert(
                alert_id="a3",
                service_name="redis",
                metric="cpu_percent",
                observed_value=90.0,
                baseline_mean=5.0,
                z_score=8.0,
                severity="critical",
                timestamp=t0 + timedelta(seconds=25),
            ),
        ]

        clusters = detector.correlate_alerts(alerts)
        self.assertEqual(len(clusters), 2)
        self.assertEqual(clusters[0]["primary_suspect"], "orders-api")
        self.assertEqual(clusters[0]["affected_services"], ["orders-api", "web-api"])
        self.assertEqual(clusters[1]["primary_suspect"], "redis")


class TestAgents(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._orig_db_path = database.DB_PATH
        self._tmpdir = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self._tmpdir.name) / "test_sentinel.db"
        await database.init_db()

    async def asyncTearDown(self) -> None:
        database.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    async def test_monitor_investigator_and_safeguard_flow(self) -> None:
        now = datetime.now(timezone.utc)
        await database.insert_metric(
            ServiceHealth(
                service_name="orders-api",
                status="degraded",
                cpu_percent=94.5,
                memory_mb=80.0,
                memory_limit_mb=256.0,
                latency_ms=45.0,
                error_rate=0.0,
                timestamp=now,
            )
        )
        await database.insert_log(
            service_name="orders-api",
            level="ERROR",
            message="CPU saturation detected",
            raw_json='{"level":"ERROR","message":"CPU saturation detected"}',
            timestamp=now.isoformat(),
        )
        await database.insert_log(
            service_name="web-api",
            level="INFO",
            message="Health check passed",
            raw_json='{"level":"INFO","message":"Health check passed"}',
            timestamp=now.isoformat(),
        )

        cluster = {
            "primary_suspect": "orders-api",
            "affected_services": ["orders-api", "web-api"],
            "alerts": [
                AnomalyAlert(
                    alert_id="a1",
                    service_name="orders-api",
                    metric="cpu_percent",
                    observed_value=94.5,
                    baseline_mean=12.0,
                    z_score=8.5,
                    severity="critical",
                    timestamp=now,
                )
            ],
        }

        monitor = agents.MonitorAgent()
        context = await monitor.gather_context(cluster)
        self.assertEqual(context["primary_suspect"], "orders-api")
        self.assertEqual(len(context["error_warn_logs"]), 1)
        self.assertEqual(context["error_warn_logs"][0]["level"], "ERROR")

        investigator = agents.InvestigatorAgent(api_key="")
        rca = await investigator.investigate(context)
        self.assertIsInstance(rca, RCAResult)
        self.assertEqual(rca.root_cause_service, "orders-api")
        self.assertEqual(rca.recommended_action, "restart_container")

        safeguard = agents.SafeguardAgent(dry_run=False, auto_approve_low_risk=True)
        decision = safeguard.evaluate(rca)
        self.assertTrue(decision["approved"])
        self.assertEqual(decision["next_status"], "remediating")

        high_risk_rca = rca.model_copy(
            update={"recommended_action": "rollback_image", "risk_level": "high"}
        )
        high_decision = safeguard.evaluate(high_risk_rca)
        self.assertFalse(high_decision["approved"])
        self.assertEqual(high_decision["next_status"], "awaiting_approval")


if __name__ == "__main__":
    unittest.main()
