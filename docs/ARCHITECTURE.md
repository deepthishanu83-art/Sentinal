# Project Sentinel — System Architecture

## 1. Overview

**Project Sentinel** is an AI-powered Autonomous Operations System that continuously monitors a multi-service Dockerized application, detects statistical anomalies, correlates cascading faults across service dependencies, performs evidence-grounded root cause analysis (RCA) with Google Gemini 2.5 Flash, and executes or escalates safe container remediations.

---

## 2. System Architecture Diagram

```mermaid
flowchart TB
    subgraph TargetStack["Target Stack (Docker Compose: sentinel-net)"]
        WEB["web-api (Node.js/Express :8001)"]
        ORD["orders-api (Python/FastAPI :8002)"]
        REDIS["redis (redis:7-alpine :6379)"]
        PG["postgres (postgres:15-alpine :5432)"]
        WEB -->|"HTTP POST /orders"| ORD
        WEB -->|"TCP INCR order_count"| REDIS
        ORD -->|"SQL INSERT/SELECT"| PG
    end

    subgraph ControlPlane["Control Plane (FastAPI :8000)"]
        COL["Telemetry Collector (3s loop)"]
        DET["AnomalyDetector (Z-Score + EWMA)"]
        CORR["Dependency Correlator (15s window)"]
        MON["MonitorAgent"]
        INV["InvestigatorAgent (Gemini 2.5 Flash)"]
        SAFE["SafeguardValidator (4-Layer Policy Gate)"]
        REM["RemediatorAgent (Docker SDK / Compose)"]
        VER["VerifierAgent (10s Health Poll)"]
        DB[("SQLite (sentinel.db)")]

        COL -->|"ServiceHealth + Logs"| DB
        COL --> DET
        DET -->|"AnomalyAlert"| CORR
        CORR -->|"Incident Cluster"| MON
        MON -->|"Metrics + Logs + Graph"| INV
        INV -->|"RCAResult (JSON)"| SAFE
        SAFE -->|"Low Risk + Auto-Approve"| REM
        SAFE -->|"High Risk / Stateful"| HUMAN["Operator Approval (UI / API)"]
        HUMAN -->|"Approve"| REM
        REM --> VER
        VER -->|"Healthy -> Resolved"| DB
        VER -->|"Failed -> Escalated (rollback_image)"| HUMAN
    end

    UI["React + Tailwind Dashboard (:5173)"] <-->|"REST Polling (2s) / Chaos / Approve"| ControlPlane
    TargetStack <-->|"Docker Socket + HTTP /health"| COL
    TargetStack <-->|"Container Restart / Scale / Rollback"| REM
```

---

## 3. End-to-End Operational Data Flow

1. **Telemetry Collection (`control-plane/collector.py`)**: Every 3 seconds, the async collector inspects all containers defined in `target-stack/dependency_graph.json` via the Docker SDK (`cpu_stats` / `precpu_stats` delta, memory usage vs. `256m` limit), probes HTTP `/health` endpoints (`web-api:8001`, `orders-api:8002`), parses single-line JSON stdout logs, and persists validated `ServiceHealth` records to SQLite (`control-plane/sentinel.db`).
2. **Statistical Anomaly Detection & Correlation (`control-plane/detector.py`)**: `AnomalyDetector` evaluates the last 20 readings per service using rolling mean, standard deviation, EWMA ($\alpha = 0.3$), z-score ($\ge 2.5$ with safety floor), and hard ceilings (`cpu > 85%`, `memory > 85%`, `latency > 1500ms`, or `status == "down"`), with a 30-second per-`(service, metric)` cooldown. `correlate_alerts()` groups alerts within a 15-second window and traverses `dependency_graph.json` to pinpoint the deepest downstream suspect (e.g., tracing `web-api -> orders-api` to isolate `orders-api`).
3. **Multi-Agent Investigation & Safeguards (`control-plane/agents.py`)**:
   - `MonitorAgent` gathers recent metrics, dependency edges, and `ERROR`/`WARN` logs.
   - `InvestigatorAgent` calls `gemini-2.5-flash` with Pydantic `RCAResult` structured output.
   - `SafeguardValidator` enforces 4 deterministic checks: action whitelist, target authorization, evidence grounding, and risk escalation.
4. **Autonomous Remediation & Post-Action Verification (`control-plane/remediator.py`)**:
   - Low-risk approved actions (`restart_container` on `web-api`/`orders-api`) execute immediately via Docker SDK.
   - `VerifierAgent` polls container health for 10 seconds. If recovery succeeds, the incident is marked `resolved`. If recovery fails (e.g., `bad_deploy` exiting immediately), the incident is marked `escalated`, updated to `rollback_image` (`risk_level="high"`), and routed to human approval.
5. **Operator Dashboard (`dashboard/`)**: Polls `/api/status` and `/api/incidents` every 2 seconds, renders the dependency map, AI RCA with cited evidence, human-in-the-loop approval buttons, audit timeline, and copyable Markdown Post-Incident Recovery Reports.

---

## 4. Cloud Deployment Topology & Trade-Offs

For single-VM production or demo deployments (`deploy/docker-compose.cloud.yml` + `deploy/deploy_vm.sh`), all three layers (Target Stack, Control Plane, and Dashboard) run on a single Ubuntu VM:

- **Cost & Latency Efficiency**: Running SQLite (`aiosqlite`) and Docker Compose on one VM eliminates managed database/broker costs during MVP operation, while statistical pre-filtering ensures `gemini-2.5-flash` is only invoked when an anomaly cluster forms (~770 ms average inference latency).
- **Horizontal Extensibility**: Because all inter-component contracts are typed Pydantic v2 schemas (`shared/schemas.py`), SQLite can be swapped for PostgreSQL/TimescaleDB and Docker SDK calls for Kubernetes API calls without changing the detection, RCA, or safeguard layers.
