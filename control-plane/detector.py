import json
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np

from . import database
from shared.schemas import AnomalyAlert

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_GRAPH_PATH = ROOT_DIR / "target-stack" / "dependency_graph.json"


def _compute_ewma(values: list[float], alpha: float = 0.3) -> float:
    """Compute exponentially weighted moving average for chronological values."""
    if not values:
        return 0.0
    ewma = values[0]
    for val in values[1:]:
        ewma = alpha * val + (1.0 - alpha) * ewma
    return float(ewma)


class AnomalyDetector:
    """Statistical anomaly detector using rolling z-score, EWMA, and safety thresholds."""

    def __init__(
        self,
        window_size: int = 20,
        alpha: float = 0.3,
        cooldown_seconds: float = 30.0,
    ) -> None:
        self.window_size = window_size
        self.alpha = alpha
        self.cooldown_seconds = cooldown_seconds
        self._last_alert_ts: dict[tuple[str, str], float] = {}

    def _in_cooldown(self, service_name: str, metric: str, now_monotonic: float) -> bool:
        key = (service_name, metric)
        last = self._last_alert_ts.get(key)
        if last is not None and (now_monotonic - last) < self.cooldown_seconds:
            return True
        return False

    def _record_alert(self, service_name: str, metric: str, now_monotonic: float) -> None:
        self._last_alert_ts[(service_name, metric)] = now_monotonic

    @staticmethod
    def _severity_from_stats(z_score: float, hard_breach: bool) -> str:
        if hard_breach or z_score >= 4.0:
            return "critical"
        if z_score >= 3.0:
            return "high"
        if z_score >= 2.5:
            return "medium"
        return "low"

    def evaluate_series(
        self,
        service_name: str,
        rows: list[dict[str, Any]],
        now_monotonic: Optional[float] = None,
    ) -> list[AnomalyAlert]:
        """Evaluate chronological metric rows (newest-first from DB) for anomalies."""
        if not rows:
            return []

        now_mono = time.monotonic() if now_monotonic is None else now_monotonic
        # DB returns newest-first; reverse to chronological order
        chronological = list(reversed(rows[: self.window_size]))
        latest = chronological[-1]
        now_dt = datetime.now(timezone.utc)
        alerts: list[AnomalyAlert] = []

        if latest.get("status") == "down":
            if not self._in_cooldown(service_name, "status", now_mono):
                self._record_alert(service_name, "status", now_mono)
                alerts.append(
                    AnomalyAlert(
                        alert_id=f"alt-{uuid.uuid4().hex[:10]}",
                        service_name=service_name,
                        metric="status",
                        observed_value=1.0,
                        baseline_mean=0.0,
                        z_score=10.0,
                        severity="critical",
                        timestamp=now_dt,
                    )
                )
            return alerts

        mem_limit = float(latest.get("memory_limit_mb") or 0.0)
        metric_specs = [
            {
                "name": "cpu_percent",
                "observed": float(latest["cpu_percent"]),
                "history": [float(r["cpu_percent"]) for r in chronological],
                "floor": 75.0,
                "ceiling": 85.0,
                "ratio_value": float(latest["cpu_percent"]),
            },
            {
                "name": "memory_mb",
                "observed": float(latest["memory_mb"]),
                "history": [float(r["memory_mb"]) for r in chronological],
                "floor": 0.78,
                "ceiling": 0.85,
                "ratio_value": (float(latest["memory_mb"]) / mem_limit) if mem_limit > 0 else 0.0,
            },
            {
                "name": "latency_ms",
                "observed": float(latest["latency_ms"]),
                "history": [float(r["latency_ms"]) for r in chronological],
                "floor": 800.0,
                "ceiling": 1500.0,
                "ratio_value": float(latest["latency_ms"]),
            },
        ]

        for spec in metric_specs:
            metric = spec["name"]
            if self._in_cooldown(service_name, metric, now_mono):
                continue

            history = spec["history"]
            baseline_vals = history[:-1] if len(history) > 1 else history
            mean = float(np.mean(baseline_vals))
            std = float(np.std(baseline_vals))
            ewma = _compute_ewma(baseline_vals, alpha=self.alpha)
            observed = spec["observed"]
            effective_baseline = 0.5 * mean + 0.5 * ewma
            z_score = (observed - effective_baseline) / std if std > 1e-6 else (
                10.0 if observed > effective_baseline * 1.5 and observed > 0 else 0.0
            )

            ratio_val = spec["ratio_value"]
            hard_breach = ratio_val > spec["ceiling"]
            stat_breach = z_score >= 2.5 and ratio_val > spec["floor"]

            if hard_breach or stat_breach:
                self._record_alert(service_name, metric, now_mono)
                alerts.append(
                    AnomalyAlert(
                        alert_id=f"alt-{uuid.uuid4().hex[:10]}",
                        service_name=service_name,
                        metric=metric,
                        observed_value=round(observed, 2),
                        baseline_mean=round(effective_baseline, 2),
                        z_score=round(float(z_score), 2),
                        severity=self._severity_from_stats(z_score, hard_breach),
                        timestamp=now_dt,
                    )
                )

        return alerts

    async def detect(self, service_names: list[str]) -> list[AnomalyAlert]:
        """Fetch recent metrics from SQLite for all services and return new alerts."""
        all_alerts: list[AnomalyAlert] = []
        for service_name in service_names:
            rows = await database.get_recent_metrics(service_name, limit=self.window_size)
            all_alerts.extend(self.evaluate_series(service_name, rows))
        return all_alerts


def _load_downstream_map(graph_path: Path | str = DEFAULT_GRAPH_PATH) -> dict[str, list[str]]:
    """Return mapping of service -> list of downstream dependencies."""
    data = json.loads(Path(graph_path).read_text(encoding="utf-8"))
    services = data.get("services", {})
    return {
        name: list(meta.get("downstream", meta.get("depends_on", [])))
        for name, meta in services.items()
    }


def _find_deepest_culprit(
    alerted_services: set[str],
    downstream_map: dict[str, list[str]],
) -> str:
    """Trace dependency edges to find the deepest downstream alerted service."""
    # A service in alerted_services that has no downstream neighbor also in alerted_services
    # is the deepest root-cause candidate in the dependency chain.
    sink_candidates: list[str] = []
    for svc in alerted_services:
        downstream_alerted = [
            dep for dep in downstream_map.get(svc, []) if dep in alerted_services
        ]
        if not downstream_alerted:
            sink_candidates.append(svc)

    if len(sink_candidates) == 1:
        return sink_candidates[0]

    # If multiple sinks or cycle, pick the one with highest downstream reachability / in-degree from alerted nodes
    reverse_counts: dict[str, int] = defaultdict(int)
    for svc in alerted_services:
        for dep in downstream_map.get(svc, []):
            if dep in alerted_services:
                reverse_counts[dep] += 1

    candidates = sink_candidates if sink_candidates else sorted(alerted_services)
    return sorted(candidates, key=lambda s: (-reverse_counts[s], s))[0]


def correlate_alerts(
    alerts: list[AnomalyAlert],
    graph_path: Path | str = DEFAULT_GRAPH_PATH,
    window_seconds: float = 15.0,
) -> list[dict[str, Any]]:
    """Group alerts within a 15-second window and identify the primary suspect service."""
    if not alerts:
        return []

    downstream_map = _load_downstream_map(graph_path)
    sorted_alerts = sorted(alerts, key=lambda a: a.timestamp)

    clusters: list[list[AnomalyAlert]] = []
    current_cluster: list[AnomalyAlert] = [sorted_alerts[0]]
    cluster_start = sorted_alerts[0].timestamp

    for alert in sorted_alerts[1:]:
        if (alert.timestamp - cluster_start).total_seconds() <= window_seconds:
            current_cluster.append(alert)
        else:
            clusters.append(current_cluster)
            current_cluster = [alert]
            cluster_start = alert.timestamp
    clusters.append(current_cluster)

    correlated: list[dict[str, Any]] = []
    for idx, cluster in enumerate(clusters, start=1):
        alerted_services = {a.service_name for a in cluster}
        primary_suspect = _find_deepest_culprit(alerted_services, downstream_map)
        correlated.append(
            {
                "cluster_id": f"cluster-{idx}",
                "primary_suspect": primary_suspect,
                "affected_services": sorted(alerted_services),
                "alerts": cluster,
                "window_start": cluster[0].timestamp.isoformat(),
                "window_end": cluster[-1].timestamp.isoformat(),
            }
        )

    return correlated
