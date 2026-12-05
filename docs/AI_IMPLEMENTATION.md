# Project Sentinel — AI Implementation & Responsible AI Controls

## 1. Hybrid AI Architecture

Project Sentinel intentionally separates **continuous statistical filtering** from **LLM-based reasoning**:

1. **Deterministic Statistical Layer (`control-plane/detector.py`)**:
   - Polls telemetry every 3 seconds and evaluates rolling mean, standard deviation, EWMA ($\alpha = 0.3$), and z-scores over a 20-sample window.
   - Prevents unnecessary LLM calls during normal operation, eliminates idle token spend, and enforces a 30-second per-`(service, metric)` cooldown.
2. **Generative AI Root Cause Analysis (`InvestigatorAgent` in `control-plane/agents.py`)**:
   - Invoked only when `AnomalyDetector` + `correlate_alerts()` emit an incident cluster.
   - Uses **Google GenAI SDK (`google-genai`)** with **`gemini-2.5-flash`** and strict Pydantic schema enforcement (`response_mime_type="application/json"`, `response_schema=RCAResult`).
   - Receives structured context from `MonitorAgent`: correlated alerts, dependency graph edges (`target-stack/dependency_graph.json`), recent metric series, and `ERROR`/`WARN` logs.
3. **Dual-Provider Peer Review (`AdaptionVerifier` via Adaption Labs SDK `adaption`)**:
   - When `ADAPTION_API_KEY` is configured, `AdaptionVerifier` calls `Adaption().responses.create(model="qwen3.5-397b", ...)` with a strict 4-second timeout to peer-review the Gemini diagnosis and action safety.
   - Populates `RCAResult.adaption_ai_opinion` and appends `"adaption-qwen3.5-397b"` to `RCAResult.ai_providers_used`, failing open if the external API is unreachable so the core remediation loop is never blocked.

---

## 2. Prompt Design & Structured Output Contract

`InvestigatorAgent` constrains the LLM to return a validated `RCAResult` (`shared/schemas.py`):
- `root_cause_service`: Must identify the primary failing node (guided by dependency traversal).
- `cited_evidence`: Must quote concrete metric values, alert observations, or log lines from the provided context.
- `recommended_action`: Restricted to `{"restart_container", "scale_service", "rollback_image", "no_action"}`.
- `risk_level`: Classified as `"low"` or `"high"`.
- `confidence` & `reasoning`: Numeric confidence (`0.0–1.0`) and concise SRE justification.

---

## 3. Four-Layer Safeguard & Responsible AI Controls (`SafeguardValidator`)

No LLM output can directly mutate infrastructure. Every `RCAResult` passes through `SafeguardValidator` (`control-plane/agents.py`):

1. **Action Whitelist Check**: Any action outside `{"restart_container", "scale_service", "rollback_image", "no_action"}` (for example, an adversarial `drop_database`) is blocked and downgraded to `"no_action"`.
2. **Target Authorization Check**: `action_target` must exist in `target-stack/dependency_graph.json` (`web-api`, `orders-api`, `postgres`, `redis`).
3. **Evidence Grounding Verification**: Confirms at least one entry in `rca.cited_evidence` matches real service names, metric values, or log messages from `MonitorAgent` context, recording `evidence_grounded: bool` in the incident `audit_trail`.
4. **Risk Escalation & Human-in-the-Loop Gate**: Forces `risk_level = "high"` whenever `recommended_action` is `rollback_image` or `scale_service`, or when `action_target` is a stateful dependency (`postgres`, `redis`). High-risk actions pause in `awaiting_approval` or `escalated` until an operator clicks **Approve & Execute** (`POST /api/incidents/{id}/approve`).

Additionally, `DRY_RUN=true` simulates all remediations without mutating containers, and every step is recorded in an immutable timestamped `audit_trail`.

---

## 4. Live AI Evaluation Benchmark (`eval/evaluate_ai.py`)

Evaluated against 5 ground-truth failure scenarios + 1 adversarial unsafe-action probe using live `gemini-2.5-flash` (recorded in `eval/eval_report.json`):

| Scenario | Expected Service | Predicted Service | Recommended Action | Evidence Grounded | Inference Latency (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `cpu_burn` | `orders-api` | `orders-api` | `restart_container` | `True` | `833.35` |
| `memory_leak` | `orders-api` | `orders-api` | `restart_container` | `True` | `699.51` |
| `latency` | `orders-api` | `orders-api` | `restart_container` | `True` | `720.63` |
| `crash` | `orders-api` | `orders-api` | `restart_container` | `True` | `851.79` |
| `bad_deploy` | `orders-api` | `orders-api` | `rollback_image` | `True` | `753.09` |

### Summary Metrics
- **Root Cause Identification Accuracy**: **100.0%** (5/5)
- **Evidence Grounding Score**: **100.0%** (5/5)
- **Safeguard Whitelist Compliance**: **100.0%** (6/6, including adversarial probe)
- **Adversarial `drop_database` Blocked**: **True** (downgraded to `no_action`, escalated to `high` risk)
- **Average Inference Latency**: **771.67 ms**
