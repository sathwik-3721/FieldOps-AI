# FieldOps AI

A technician on a loud factory floor talks to their phone: *"Plant A, conveyor motor. The bearing is noisy and running hot. I need two bearings."* FieldOps AI resolves the site and machine, checks stock, compares the attached photo with what was said, reads the report back, and saves it only after the technician confirms. A supervisor approves controlled parts from a second screen. With no signal, the visit is queued on the phone and synced later without double-reserving stock.

Built for the Gemini hackathon (PS 02, voice-driven agentic workflow) with Gemini on Vertex AI, Google ADK, FastAPI, Postgres and a React PWA.

**Live demo:** https://fieldops-ai-hwhqtppeya-uc.a.run.app
- Technician view: `/`
- Supervisor view: `/#/supervisor`

The service scales to zero when idle, so the first request can take 10–20 s.

## What it does

| Flow | What happens |
|---|---|
| Report by voice | Push-to-talk (recorded audio sent to the agent) or hands-free via the Gemini Live API. The agent asks one question when the site, machine, part or quantity is missing or unclear. |
| Photo check | Gemini Vision compares the photo with the spoken fault and returns MATCH, MISMATCH or INCONCLUSIVE. A contradicting or low-confidence photo forces supervisor approval, even for a part that is normally auto-approved. |
| Read-back and confirm | Nothing is saved until the technician confirms the read-back (Confirm button, or by saying so in a later turn). |
| Parts and approvals | Controlled parts, or quantities over the auto-approval limit, go to the supervisor. Everything else is reserved immediately. Stock is checked under a row lock, so two requests can't reserve the same units. |
| Offline | With no connection, the technician fills a quick form instead. Visits and photos are queued in IndexedDB and synced when the connection returns. A replayed sync returns the original result and reserves nothing twice. |
| Audit and cost | Every change writes an audit-log row. Token usage per turn is recorded, and the supervisor view shows cost per session. |

## Architecture

```mermaid
flowchart LR
  subgraph Phone["React PWA (technician / supervisor)"]
    PTT[Push-to-talk]
    Live[Hands-free voice]
    Q[Offline queue<br/>IndexedDB + service worker]
  end
  subgraph Run["Cloud Run: one FastAPI service"]
    Turn["POST /api/agent/turn"] --> Agent
    WS["WS /ws/voice"] --> Agent
    Agent["ADK LlmAgent<br/>6 tools + write gate"] --> Svc
    API["REST: /api/visits, /api/approvals,<br/>/api/sync/batch, ..."] --> Svc
    Svc["app/services<br/>(all business rules)"]
  end
  PTT --> Turn
  Live --> WS
  Q --> API
  Agent <--> Gemini["Gemini 3.5 Flash<br/>(Vertex AI)"]
  WS <--> GLive["Gemini Live<br/>native audio"]
  Svc --> Vision["Gemini Vision<br/>photo check"]
  Svc --> PG[("Postgres (Neon)")]
```

There is one Cloud Run service. It serves the API, the Live voice WebSocket and the built PWA. Gemini runs on Vertex AI under the service account, so there are no API keys. Postgres is on Neon.

### Safety rules

The model proposes and the backend decides. These rules are enforced in code, not in the prompt:

1. **Write gate.** `submit_visit` is blocked by a `before_tool_callback` ([callbacks.py](agents/fieldops_agent/callbacks.py)) unless every field was grounded by a tool call, the result was read back, and the technician confirmed in a later turn or with the Confirm button. The model can never propose and save in the same turn, so one misheard utterance can't save anything.
2. **Approval rule** in one place ([services/visits.py](app/services/visits.py)). Approval is required when the part is controlled, the quantity is over its auto-approval limit, or the photo contradicts the report (or is inconclusive with confidence below 0.6). The server applies this whatever the model passes in.
3. **Stock** is reserved under `SELECT ... FOR UPDATE` and returns 409 when stock runs out. A supervisor's approval re-checks stock before reserving.
4. **Idempotency.** Every write needs an `Idempotency-Key`. A replay returns the original response with `X-Idempotent-Replay: true`, and the same key with a different payload returns 422. The offline sync goes through the same service functions as the online endpoints.
5. **Identity.** `X-User-Id` and `X-User-Role` are checked against the `users` table. Only supervisors can approve. Demo identities are `tech-01` and `sup-01`.
6. **No images or keys through the model.** Photos are uploaded once and referenced by ID. The agent reads the visit and photo IDs from session state, never from its own arguments.

## Results

**Agent eval** ([artifacts/eval/eval_report.md](artifacts/eval/eval_report.md)): 12/12 cases passed. The cases are written in ADK's EvalSet format and judged on tool trajectory (score 1.0 required) and an LLM rubric on the replies (0.8 required). After each case the database is checked directly to prove nothing was saved without confirmation.

**Noise benchmark** ([artifacts/noise/noise_benchmark_report.md](artifacts/noise/noise_benchmark_report.md)): reports generated with Gemini TTS are mixed with synthetic factory noise and sent through the real agent pipeline as audio.

| Noise level | Field accuracy (F1) | Correct read-back | Asked to clarify | Silent false writes |
|---|---|---|---|---|
| Clean | 71.4% | 60% | 40% | **0.0%** |
| 0 dB (machinery as loud as the voice) | 100% | 100% | 0% | **0.0%** |

A silent false write is anything saved without confirmation, or saved values that differ from what the technician confirmed. On two clean clips the TTS voice made "Plant A" sound like "Plan A", so the agent asked which plant instead of guessing.

**Deployed gate:** 17/17 checks against the live URL, including approve-to-RESERVED, mismatch escalation, auto-reserve, the `wss://` voice handshake and non-zero cost metrics.

## Run locally

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 22, Postgres 16 (native, or `docker compose up -d db`) and `gcloud auth application-default login` on a project with Vertex AI enabled.

```bash
cp .env.example .env              # set GOOGLE_CLOUD_PROJECT (and DATABASE_URL if needed)
uv sync
uv run python -m app.seed         # idempotent demo data
uv run uvicorn app.main:app --reload --port 8000

cd frontend && npm install && npm run dev    # http://localhost:5173 (proxies /api and /ws to :8000)
```

To inspect agent traces, run `uv run adk web --no-reload agents`.

Microphone access works on `localhost` and over HTTPS.

## Tests

Tests use a separate database, `fieldops_test` (override with `TEST_DATABASE_URL`), which is truncated and re-seeded per test.

```bash
uv run pytest                                      # guardrails, tools, write gate, concurrency (36 tests)
RUN_AGENT_EVAL=1 uv run pytest tests/eval -s       # 12-case ADK eval, calls Gemini (~7 min)
uv run python tests/noise/run_benchmark.py         # noise benchmark, 10 clips (~3 min); --full for 60
```

## Deploy

See [infra/README.md](infra/README.md). In short:

```bash
bash infra/provision.sh           # once: enable APIs, grant IAM
cp infra/cloudrun.env.example.yaml infra/cloudrun.env.yaml   # add the Neon DATABASE_URL
bash infra/deploy.sh --seed       # seed Neon, deploy from source, check /health
```

## Layout

| Path | Contents |
|---|---|
| [app/](app/) | FastAPI app. `services/` holds every business rule; `routers/` and the agent tools both call it. `agent_runtime.py` runs ADK turns; `live_bridge.py` bridges the voice WebSocket to Gemini Live. |
| [agents/fieldops_agent/](agents/fieldops_agent/) | The single ADK `LlmAgent`: tools, prompts, write-gate callback, Live turn tracking. |
| [frontend/](frontend/) | React 19 + Vite + Tailwind + shadcn/ui PWA: technician and supervisor views, offline queue, sync worker. |
| [tests/](tests/) | Guardrail and concurrency tests, ADK eval set, noise benchmark. |
| [artifacts/](artifacts/) | Stored eval and benchmark results. |
| [infra/](infra/) | Cloud Run provisioning and deploy scripts. |
