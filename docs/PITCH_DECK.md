# Project Sentinel — TRIVORA 2026 Pitch Deck Blueprint (8 Slides)

---

## Slide 1: Title & Hook
**Title:** Project Sentinel  
**Subtitle:** *Don't Just Monitor Systems. Make Them Resilient.*  
**Track Alignment:** Self-Healing Infrastructure · Generative AI & Safeguards · Single-VM Cloud Operations

**Speaker Talking Points:**
- Modern microservices fail in cascading ways: one saturated downstream container triggers upstream 503s and floods on-call engineers with alerts.
- **Project Sentinel** closes the loop from **detection → dependency-aware root cause analysis → safeguard-gated remediation → post-action verification** in seconds.

---

## Slide 2: The Problem — Alert Fatigue vs. MTTR
**Headline:** Monitoring Tells You *Something* Broke. It Doesn't Tell You *Why*—or Fix It Safely.

**Key Pain Points:**
- **Alert Storms:** A single `orders-api` outage causes `web-api` to fail health checks, paging multiple teams for the same root cause.
- **High Mean Time to Recovery (MTTR):** Engineers spend 15–30 minutes correlating container stats, HTTP probes, and JSON logs before taking a simple action like a container restart.
- **Unsafe Automation Risk:** Blindly letting an LLM execute shell commands on production databases (`postgres`, `redis`) is unacceptable.

---

## Slide 3: System Architecture & Dependency-Aware Telemetry
**Headline:** 4-Service Target Stack + 3s Telemetry + Dependency Graph Correlation

**Architecture Highlights:**
- **Target Stack (`target-stack/`):** `web-api` (Node.js/Express `:8001`) → `orders-api` (Python/FastAPI `:8002`) → `postgres:15-alpine` (`:5432`) & `redis:7-alpine` (`:6379`) on `sentinel-net` with explicit `256m` API memory limits.
- **Telemetry Collector (`control-plane/collector.py`):** Polls Docker SDK CPU/memory stats, HTTP `/health` latency, and single-line JSON stdout logs every 3 seconds into SQLite (`control-plane/sentinel.db`).
- **Statistical Detector & Correlator (`control-plane/detector.py`):** Rolling 20-point mean, standard deviation, EWMA ($\alpha = 0.3$), z-score ($\ge 2.5$), and 30s cooldowns filter normal noise locally. `correlate_alerts()` groups alerts within 15s and traverses `dependency_graph.json` to isolate the deepest suspect (`orders-api`).

---

## Slide 4: Multi-Agent AI & Adaption Labs Integration
**Headline:** Hybrid Statistical + Dual-Provider AI Pipeline

**Agent Pipeline (`control-plane/agents.py`):**
1. **`MonitorAgent`:** Assembles correlated alerts, dependency edges, recent metrics, and `ERROR`/`WARN` logs.
2. **`InvestigatorAgent` (Google Gemini 2.5 Flash):** Produces a strict Pydantic `RCAResult` (`root_cause_service`, `confidence`, `cited_evidence`, `recommended_action`, `risk_level`, `reasoning`).
3. **`AdaptionVerifier` (Adaption Labs `adaption` SDK / `deepseek-v4-flash`):** Cross-validates the diagnosis and remediation safety in ~958 ms (`adaption_ai_opinion`), failing open on timeout so recovery is never delayed.
4. **Adaption Telemetry Dataset (`eval/sentinel_telemetry_dataset.csv`):** 25 labeled rows across baseline + all 5 failure modes (`cpu_burn`, `memory_leak`, `latency`, `crash`, `bad_deploy`) ready for Adaption's **Visualize Data** and **AutoScientist** workspaces.

---

## Slide 5: Enterprise Safeguards & Human-in-the-Loop Governance
**Headline:** Deterministic Guardrails Around Probabilistic AI

**4-Layer `SafeguardValidator` (`control-plane/agents.py`):**
1. **Action Whitelist:** Only `{"restart_container", "scale_service", "rollback_image", "no_action"}` are permitted; anything else (e.g., `drop_database`) is blocked and downgraded to `no_action`.
2. **Target Authorization:** `action_target` must exist in `target-stack/dependency_graph.json`.
3. **Evidence Grounding:** Verifies `cited_evidence` matches real telemetry/log tokens from `MonitorAgent` (`evidence_grounded: bool`).
4. **Risk Escalation & HITL:** `rollback_image`, `scale_service`, or stateful targets (`postgres`, `redis`) are forced to `risk_level = "high"` and pause in `awaiting_approval` / `escalated` for explicit operator approval in the React Command Center.

---

## Slide 6: Live Self-Healing & Escalation Demo Walkthrough
**Headline:** Two End-to-End Proofs on Real Docker Containers

- **Act 1 — Autonomous Self-Healing (`cpu_burn`):**
  - Inject 25s CPU loop into `orders-api` → CPU spikes to ~100% → Sentinel isolates `orders-api`, verifies evidence, auto-restarts `target-stack-orders-api-1`, and `VerifierAgent` confirms recovery (`status: resolved`).
- **Act 2 — Escalation & Human-Approved Rollback (`bad_deploy`):**
  - Deploy `sentinel-orders-api:v2-bad` (missing `DB_ENCRYPTION_KEY`, exits 1) → Sentinel escalates to `rollback_image` (`risk=high`) → Operator clicks **Approve & Execute** in the dashboard → Rolls back to `sentinel-orders-api:v1` → `/health` returns `200 OK` → Export copyable Markdown **Post-Incident Recovery Report**.

---

## Slide 7: Quantitative AI Evaluation & Cloud Cost/Scalability
**Headline:** 100% Benchmark Accuracy & Single-VM Cloud Efficiency

**Benchmark Results (`eval/eval_report.json`):**
- **Root Cause Identification Accuracy:** `100.0%` (5/5 failure modes)
- **Evidence Grounding Score:** `100.0%` (5/5)
- **Safeguard Whitelist Compliance:** `100.0%` (6/6, including adversarial `drop_database` probe)
- **Adversarial `drop_database` Blocked:** `True`
- **Inference Latency:** `0.04 ms` (deterministic fallback) / `~772 ms` (live `gemini-2.5-flash`) / `~958 ms` (live Adaption `deepseek-v4-flash` peer review)

**Cloud Deployment (`deploy/docker-compose.cloud.yml` + `deploy/deploy_vm.sh`):**
- Runs the full 6-container stack (`postgres`, `redis`, `orders-api`, `web-api`, `control-plane`, `dashboard`) on a single Ubuntu VM with zero external broker/DB fees, while statistical pre-filtering keeps LLM token spend near zero during healthy operation.

---

## Slide 8: Summary & Future Roadmap
**Headline:** Resilient Operations, Ready Today and Built to Scale

**Today:**
- Full-stack working prototype, 6-scenario chaos suite, dual-AI RCA + 4-layer safeguards, React Command Center, and single-VM cloud bundle.

**Next:**
- Swap Docker SDK adapter for Kubernetes (`kubectl` / `client-python`) pod & deployment rollbacks.
- Replace SQLite with PostgreSQL/TimescaleDB for multi-cluster retention.
- Stream OpenTelemetry (OTLP) traces alongside container metrics and logs.
