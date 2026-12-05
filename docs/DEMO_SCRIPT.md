# Project Sentinel — 4-Minute Live Demo Script & Judge Q&A

## Pre-Demo Checklist
1. Ensure Docker Desktop is running and `target-stack` is healthy:
   ```powershell
   cd c:\projects\project-sentinel\target-stack
   docker compose up -d --build
   ```
2. Start the FastAPI Control Plane (Terminal 1):
   ```powershell
   cd c:\projects\project-sentinel
   uvicorn control-plane.main:app --host 0.0.0.0 --port 8000
   ```
3. Start the React Dashboard (Terminal 2):
   ```powershell
   cd c:\projects\project-sentinel\dashboard
   npm run dev -- --port 5173
   ```
4. Open `http://localhost:5173` in a browser.

---

## Act 1 — Healthy Baseline Overview (~45 seconds)
1. Point out the **Service Dependency & Health Map**: `web-api (8001)` → `orders-api (8002)` → `postgres (5432)` and `web-api` → `redis (6379)`.
2. Highlight that all 4 services show green `healthy` badges with live CPU %, Memory MB (against `256 MB` limits on APIs), and sub-50ms HTTP `/health` latency.
3. Explain that the collector polls every 3 seconds while statistical anomaly detection filters normal noise—zero LLM tokens are spent while the system is healthy.

---

## Act 2 — Autonomous Self-Healing on `cpu_burn` (~90 seconds)
1. Click **CPU Burn** in the **Demo Chaos Trigger Bar** (or run `python chaos/inject.py --scenario cpu_burn`).
2. Within 3–6 seconds, show `orders-api` spiking to ~100% CPU and flipping to `degraded`.
3. Point out the **Active Incident & AI Root Cause Panel**:
   - `InvestigatorAgent` (`gemini-2.5-flash`) identifies `orders-api` as `root_cause_service`, cites the exact CPU metric, and recommends `restart_container` (`low` risk).
   - `SafeguardValidator` badges show **Whitelist Verified** and **Evidence Grounded**.
   - Because `restart_container` on `orders-api` is low-risk and `AUTO_APPROVE_LOW_RISK=true`, `RemediatorAgent` restarts the container automatically and `VerifierAgent` confirms recovery (`status: resolved`).
4. Click **View Recovery Report** and show the timestamped **Incident Audit Timeline** and copyable Markdown report.

---

## Act 3 — Safeguard & Human-in-the-Loop Escalation on `bad_deploy` (~90 seconds)
1. Click **Bad Deploy v2** in the **Demo Chaos Trigger Bar** (or run `python chaos/inject.py --scenario bad_deploy`).
2. `orders-api` is replaced with `sentinel-orders-api:v2-bad`, logs `FATAL: missing DB_ENCRYPTION_KEY in v2 release`, and exits with code `1`.
3. Show that `orders-api` (and downstream `web-api` `/health`) transitions to `down`, and `correlate_alerts()` traces the dependency graph to isolate `orders-api`.
4. Point out the **Human-in-the-Loop Approval Controls**:
   - Because `rollback_image` is classified as **HIGH RISK** by `SafeguardValidator` (or if a restart fails verification and escalates to `rollback_image`), Sentinel **refuses** to mutate the deployment autonomously and pauses with **Approve & Execute** / **Reject** buttons.
5. Click **Approve & Execute**:
   - `RemediatorAgent` rolls `orders-api` back to `sentinel-orders-api:v1`.
   - `VerifierAgent` confirms `/health` returns `200 OK` and marks the incident `resolved`.
6. Click **Reset Stack** (or run `python chaos/inject.py --scenario reset`) to leave the environment clean.

---

## Judge Q&A Cheat Sheet

- **Q1: Why use a hybrid statistical + LLM architecture instead of sending all logs/metrics to Gemini?**
  - *Answer*: Deterministic z-score ($\ge 2.5$) and EWMA ($\alpha = 0.3$) filtering runs locally in microseconds at zero token cost. `gemini-2.5-flash` is only invoked when an anomaly cluster forms, keeping average RCA latency at ~772 ms and avoiding API rate limits or noise.
- **Q2: How do you evaluate AI output quality?**
  - *Answer*: `eval/evaluate_ai.py` benchmarks 5 ground-truth failure modes + 1 adversarial prompt against live `gemini-2.5-flash`, achieving 100% root-cause accuracy, 100% evidence grounding, and 100% safeguard whitelist compliance.
- **Q3: What stops the AI from running a destructive command like `DROP DATABASE` or restarting Postgres?**
  - *Answer*: `SafeguardValidator` enforces 4 deterministic gates before execution: (1) strict 4-action whitelist, (2) dependency-graph target authorization, (3) evidence grounding check, and (4) mandatory human approval for `rollback_image`, `scale_service`, or any stateful target (`postgres`, `redis`).
- **Q4: How does this scale and what does it cost in the cloud?**
  - *Answer*: The entire stack runs on a single Ubuntu VM via `deploy/docker-compose.cloud.yml` (`deploy/deploy_vm.sh`). Typed Pydantic contracts (`shared/schemas.py`) allow swapping SQLite for PostgreSQL and Docker SDK for Kubernetes without rewriting the detection or AI layers.
