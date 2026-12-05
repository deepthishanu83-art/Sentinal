from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class ServiceHealth(BaseModel):
    """Telemetry snapshot for a single monitored service."""

    service_name: str
    status: Literal["healthy", "degraded", "down"]
    cpu_percent: float
    memory_mb: float
    memory_limit_mb: float
    latency_ms: float
    error_rate: float
    timestamp: datetime


class AnomalyAlert(BaseModel):
    """Statistical anomaly alert emitted when a metric deviates from baseline."""

    alert_id: str
    service_name: str
    metric: str
    observed_value: float
    baseline_mean: float
    z_score: float
    severity: Literal["low", "medium", "high", "critical"]
    timestamp: datetime


class RCAResult(BaseModel):
    """Structured root-cause analysis and remediation recommendation."""

    root_cause_service: str
    summary: str
    confidence: float = Field(ge=0.0, le=1.0)
    cited_evidence: list[str]
    recommended_action: Literal[
        "restart_container",
        "scale_service",
        "rollback_image",
        "no_action",
    ]
    action_target: str
    risk_level: Literal["low", "high"]
    reasoning: str
    adaption_ai_opinion: Optional[str] = None
    ai_providers_used: list[str] = Field(default_factory=lambda: ["gemini-2.5-flash"])


class IncidentRecord(BaseModel):
    """Full lifecycle record for a correlated operational incident."""

    incident_id: str
    status: Literal[
        "open",
        "awaiting_approval",
        "remediating",
        "verifying",
        "resolved",
        "escalated",
    ]
    correlated_alerts: list[AnomalyAlert]
    rca: Optional[RCAResult] = None
    action_status: str
    audit_trail: list[dict[str, Any]]
    created_at: datetime
    resolved_at: Optional[datetime] = None
