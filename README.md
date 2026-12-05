# Project Sentinel

**Project Sentinel** is an AI-powered Autonomous Operations System that monitors a multi-service Dockerized application, detects statistical anomalies, correlates cascading faults using a service dependency graph, performs evidence-grounded root cause analysis (RCA) with **Google Gemini 2.5 Flash**, and executes or escalates safe remediations with human-in-the-loop guardrails.

---

## Repository Structure

```text
project-sentinel/
├── README.md
├── .env.example
├── shared/                     # Shared Pydantic v2 data contracts
│   ├── __init__.py
│   └── schemas.py
├── target-stack/               # 4-service Dockerized target application
│   ├── docker-compose.yml
│   ├── dependency_graph.json
│   ├── web-api/                # Node.js + Express + ioredis (:8001)
│   └── orders-api/             # Python + FastAPI + psycopg2 (:8002)
├── chaos/                      # Controlled fault injector (6 scenarios)
│   ├── inject.py
│   └── bad-deploy/Dockerfile
├── control-plane/              # FastAPI orchestrator, SQLite, collector, detector, agents
│   ├── requirements.txt
│   ├── database.py
│   ├── collector.py
│   ├── detector.py
│   ├── agents.py
│   ├── remediator.py
│   └── main.py
├── dashboard/                  # Vite + React + Tailwind operational UI (:5173)
├── eval/                       # Ground-truth AI evaluation benchmark
│   ├── evaluate_ai.py
│   └── eval_report.json
├── deploy/                     # Single-VM Ubuntu cloud deployment bundle
│   ├── docker-compose.cloud.yml
│   └── deploy_vm.sh
├── docs/                       # TRIVORA 2026 architecture, AI, and demo docs
│   ├── ARCHITECTURE.md
│   ├── AI_IMPLEMENTATION.md
│   └── DEMO_SCRIPT.md
└── tests/                      # Unit & live E2E tests
```

---

## Quickstart (Windows + Docker Desktop)

1. **Configure Environment**
   ```powershell
   Copy-Item .env.example .env
   # Add your GEMINI_API_KEY to .env
   ```

2. **Install Control-Plane Dependencies**
   ```powershell
   pip install -r control-plane\requirements.txt
   ```

3. **Start the 4-Service Target Stack**
   ```powershell
   Set-Location target-stack
   docker compose up -d --build
   ```

4. **Start the Control Plane & Dashboard**
   ```powershell
   # Terminal 1 (from repo root)
   uvicorn control-plane.main:app --host 0.0.0.0 --port 8000

   # Terminal 2 (from dashboard/)
   cd dashboard
   npm install
   npm run dev -- --port 5173
   ```
   Open `http://localhost:5173` to view the Command Center, trigger chaos scenarios, approve/reject high-risk actions, and export Post-Incident Recovery Reports.

5. **Run Tests & AI Benchmark**
   ```powershell
   python -m unittest tests/test_phase3.py tests/test_phase4_e2e.py -v
   python eval/evaluate_ai.py
   ```

---

## Single-VM Cloud Deployment (Ubuntu)

On a fresh Ubuntu VM with Docker or `curl` available:
```bash
chmod +x deploy/deploy_vm.sh
./deploy/deploy_vm.sh
```
This installs Docker if needed, configures `.env`, and launches `target-stack`, `control-plane` (`:8000`), and `dashboard` (`:5173`) via [deploy/docker-compose.cloud.yml](file:///c:/projects/project-sentinel/deploy/docker-compose.cloud.yml).

---

## Documentation

- [docs/ARCHITECTURE.md](file:///c:/projects/project-sentinel/docs/ARCHITECTURE.md) — System architecture, data flow, and cloud trade-offs.
- [docs/AI_IMPLEMENTATION.md](file:///c:/projects/project-sentinel/docs/AI_IMPLEMENTATION.md) — Hybrid AI design, 4-layer `SafeguardValidator`, and live Gemini 2.5 Flash benchmark results.
- [docs/DEMO_SCRIPT.md](file:///c:/projects/project-sentinel/docs/DEMO_SCRIPT.md) — 4-minute live demo script and Judge Q&A cheat sheet.

---

## Third-Party Libraries, APIs & Tools Disclosure

| Component | Purpose | License / Provider |
| :--- | :--- | :--- |
| **FastAPI** | Control-plane REST API & `orders-api` service | MIT License |
| **Uvicorn** | ASGI server for FastAPI services | BSD-3-Clause |
| **Pydantic (v2)** | Typed data contracts & Gemini structured output schemas | MIT License |
| **Docker SDK for Python (`docker`)** | Container stats, log streaming, and restart remediation | Apache-2.0 |
| **Google GenAI SDK (`google-genai`) / Gemini 2.5 Flash** | Structured root-cause analysis (`RCAResult`) | Apache-2.0 / Google |
| **Adaption Labs SDK (`adaption`) / `qwen3.5-397b`** | Optional second-opinion SRE peer review (`AdaptionVerifier`) | Adaption Labs |
| **aiosqlite / SQLite** | Async storage for metrics, logs, and incident audit trails | MIT / Public Domain |
| **NumPy** | Rolling mean and standard deviation calculations | BSD-3-Clause |
| **httpx & python-dotenv** | Async health probing and `.env` configuration loading | BSD-3-Clause |
| **Node.js, Express & ioredis** | `web-api` gateway service and Redis client | MIT License |
| **PostgreSQL (`postgres:15-alpine`)** | Relational order persistence store | PostgreSQL License |
| **Redis (`redis:7-alpine`)** | In-memory order counter and cache | BSD-3-Clause |
| **React, Vite & Tailwind CSS** | Operational command center dashboard | MIT License |
| **Google Antigravity IDE** | AI-assisted development and verification environment | Google |
