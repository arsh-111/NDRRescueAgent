# Dellivery NDR Rescue Agent

When a cash-on-delivery order fails its first delivery attempt (an NDR), this agent reaches the customer on a
WhatsApp-style web chat in their language (English, Hinglish, Hindi, Tamil), resolves the failure into a
structured outcome, writes it back to the TMS idempotently, and shows everything in an ops console with human
takeover.

**Live:** https://ndr-rescue-agent.onrender.com · health: [`/healthz`](https://ndr-rescue-agent.onrender.com/healthz) ·
console: `/console` · customer chat: `/chat/<conversation_id>`

> The free Render instance sleeps when idle. The first request after a pause can take ~30 s.

## Architecture

```mermaid
flowchart LR
    TMS[(Dellivery TMS<br/>sandbox)]
    subgraph App["FastAPI, single process"]
        ING[Ingestion<br/>poller + webhook + eval hook]
        ORC[Orchestrator<br/>state machine per NDR reason]
        NLU[NLU<br/>rules first, LLM if unsure]
        GRD[Guards<br/>STOP · promise · abuse · PII mask]
        OUT[Write-back outbox<br/>idempotency key + verify]
        TL[(Timeline<br/>append-only)]
        CON[Console API + SSE]
    end
    LLM[Free-tier LLM chain<br/>Groq → OpenRouter → Gemini]
    CHAT[Customer web chat]
    OPS[Ops console]

    TMS -- NDR events --> ING --> ORC
    ORC <--> NLU
    NLU -- masked text only --> LLM
    ORC <--> GRD
    ORC <--> CHAT
    ORC -- confirmed outcome --> OUT -- read · write · re-read --> TMS
    ORC --> TL
    OUT --> TL
    TL --> CON --> OPS
    OPS -- takeover / reply --> ORC
```

**Main design choices** (full log in [docs/decisions.md](docs/decisions.md)):

- **A deterministic state machine controls the flow. The LLM only extracts.** Each NDR reason has a flow with
  required slots and allowed outcomes ([app/agent/flows.py](app/agent/flows.py)). Rule-based NLU handles ~99% of
  turns. The LLM runs only when the rules are unsure, and it only ever sees PII-masked text. Replies come from
  templates, so the LLM never writes anything the customer reads.
- **Write-back goes through an outbox.** Each confirmed outcome becomes one row with
  `sha256(tenant | awb | episode | action)` as its idempotency key. The worker reads the shipment first, skips the
  write if the change is already there, sends the TMS `Idempotency-Key`, and after a lost response re-reads the
  shipment (looking for a tag in the TMS timeline) instead of retrying blindly. It also blocks RTO over an applied
  re-attempt, which the TMS itself doesn't block.
- **The TMS client is multi-tenant.** HTTP client, token bucket (27/min, below the 30/min limit) and caches are
  kept per API key. Keys are logged only as hashes.

What the TMS actually does, found by probing: [docs/tms-api.md](docs/tms-api.md). Components, the message
path and the write-back algorithm in detail: [ARCHITECTURE.md](ARCHITECTURE.md).

## What's in it

Status: **Done** = implemented and covered by `make test`; **Live** = also run against the TMS sandbox and the
Render deployment; **Not live** = implemented and tested with mocks, not working in production.

| Requirement | Status | Where |
|---|---|---|
| M1 Discovery | Done | [docs/discovery.md](docs/discovery.md) |
| M2 TMS client: retries with jittered backoff, `Retry-After`, rate limit, pagination | Done, Live | [app/tms/client.py](app/tms/client.py), [app/tms/ratelimit.py](app/tms/ratelimit.py) |
| M3 Conversation agent: flow per reason, 4 languages, slots, pincode check, confirm-back, one reminder | Done, Live | [app/agent/](app/agent/) |
| M4 Idempotent write-back + per-shipment timeline | Done, Live (lost-response cases tested with fault injection; not seen on the sandbox) | [app/writeback/outbox.py](app/writeback/outbox.py), [app/timeline/service.py](app/timeline/service.py) |
| M5 Ops console: live list, filters, takeover, metrics | Done, Live | [app/console/](app/console/), [web/src/Console.tsx](web/src/Console.tsx) |
| M6 PII masking (prompts + logs), promise guard, STOP opt-out | Done (masking is pattern-based; limits in [ARCHITECTURE.md](ARCHITECTURE.md) section 9) | [app/agent/guards.py](app/agent/guards.py) |
| G1 Eval harness + ₹ per rescued shipment | Done | [eval/run_eval.py](eval/run_eval.py) → [eval/report.md](eval/report.md) |
| G2 Per-brand config: tone, languages, allowed actions, support contact | Done | [app/brands/brands.yaml](app/brands/brands.yaml) |
| Bonus: pincode serviceability, Hindi/Tamil script replies | Done, Live | `GET /v1/pincodes/{p}` before an address write; replies in the customer's script |
| Bonus: outbound voice call | Not live | [app/voice/](app/voice/): Twilio call when the customer is still silent after the reminder (and a "Call customer" button in the console). Speech or keypad answers go through the same agent, read-back and write-back. Tested with Twilio mocked; the live call is blocked on a Twilio trial account (see the note under Deploy) |

## Setup

Requires Python 3.12, [uv](https://docs.astral.sh/uv/) and Node 22.

```bash
uv sync
cp .env.example .env          # set TMS_API_KEY etc.
make web                      # build the React app; FastAPI serves web/dist
make dev                      # alembic upgrade + uvicorn on :8000
make test                     # pytest (FakeTMS; no network)
make lint                     # ruff + mypy
make eval                     # replay the 300 labelled conversations → eval/report.md
```

On Windows machines with Application Control, call tools as `uv run python -m <tool>` (the Makefile already does).

**Local demo without the real TMS:**

```bash
CONSOLE_TOKEN=dev-console FAKE_TMS_ENABLED=true EVAL_HOOKS_ENABLED=true uv run python -m uvicorn app.main:app
KEY=$(curl -s -X POST localhost:8000/fake-tms/_debug/tenants -H 'content-type: application/json' -d '{}' | jq -r .api_key)
# seeded AWBs DEMO000000..DEMO000019; start them through the eval hooks below, then open /console#token=dev-console
```

## Test logins

| Where | Login |
|---|---|
| Live ops console, [/console](https://ndr-rescue-agent.onrender.com/console) | None. The deployment sets `CONSOLE_AUTH=false` because it holds sandbox data only |
| Local ops console | Open `/console#token=<CONSOLE_TOKEN>`; the local demo above uses `dev-console` |
| Customer chat, `/chat/<conversation_id>` | None. The conversation id comes from the eval start endpoint or the console |
| Eval hooks / TMS | Your own TMS sandbox key in the request body (create one with `POST /v1/sandbox/tenants`). On the deployment, a key from `POST /fake-tms/_debug/tenants` (`sk_fake_…`) uses the in-memory fake TMS with seeded AWBs `DEMO000000`–`DEMO000019` |

No real credentials are needed or stored in the repo; [.env.example](.env.example) lists every variable.

## Environment variables

All variables are documented in [.env.example](.env.example). These are the ones you'll touch:

| Var | Default | Purpose |
|---|---|---|
| `EVAL_HOOKS_ENABLED` | `false` | `/api/eval/*` returns 404 unless `true` |
| `TMS_BASE_URL` | sandbox URL | TMS base URL |
| `TMS_API_KEY` | empty | our own tenant, for the poller and webhook (eval calls bring their own key) |
| `TMS_RATE_PER_MIN` / `TMS_BURST` | `27` / `3` | token bucket per API key |
| `DATABASE_URL` | SQLite file | `postgres://…` in production (rewritten to psycopg automatically) |
| `CONSOLE_TOKEN` | empty | bearer token for the ops console; empty = console API off |
| `CONSOLE_AUTH` | `true` | `false` opens the console without a token. The deployment uses `false`: it only holds sandbox data |
| `FAKE_TMS_ENABLED` | `false` | serves FakeTMS at `/fake-tms`; `sk_fake_` keys route to it |
| `POLLER_ENABLED` / `POLL_INTERVAL_S` | `false` / `60` | NDR polling for `TMS_API_KEY` |
| `REMINDER_AFTER_MINUTES` | `30` | one reminder after this much silence; one more window → hand to ops |
| `OPT_OUT_SCOPE` | `phone` | `phone` = STOP silences every shipment to that number for the tenant; `shipment` = only that NDR (the deployment uses `shipment`: sandbox NDRs share one phone) |
| `LLM_CHAIN` + `GROQ_API_KEY` / `OPENROUTER_API_KEY` / `GEMINI_API_KEY` | empty (rules only) | ordered free-tier LLM chain |
| `VOICE_ENABLED` + `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_FROM_NUMBER` | off | outbound calls; also needs a public URL (`PUBLIC_BASE_URL`, or Render's own) for Twilio's webhooks |
| `VOICE_TEST_TO` | empty | sends every call to this number instead (Twilio trial accounts only call verified numbers; sandbox phones are fake) |
| `WRITEBACK_WAIT_S` | `20` | how long the eval message endpoint waits for the TMS write |
| `OPS_CONTACT` | `help@dellivery.example` | contact offered on abuse close and refund asks |

## Eval hooks

Set `EVAL_HOOKS_ENABLED=true` (already set on the deployment through [render.yaml](render.yaml)).

```bash
URL=https://ndr-rescue-agent.onrender.com

# Start: reads the AWB's NDR from the TMS using the key in the body
curl -X POST $URL/api/eval/conversations -H 'content-type: application/json' \
  -d '{"awb":"<AWB>","tms_api_key":"<sandbox key>"}'
# → {"conversation_id":"…","messages":[{"text":"…"}]}

# One customer message. Returns once the agent has acted, including any TMS write-back.
curl -X POST $URL/api/eval/conversations/<id>/messages -H 'content-type: application/json' \
  -d '{"text":"kal shaam ko bhej do"}'
# → {"messages":[{"text":"…"}]}
```

## Tests

- `make test`: unit and integration tests against an in-process FakeTMS with fault injection. Covers lost
  responses on successful writes, 500s, 429 storms, duplicate confirmations, restart mid-write, the eval-hook
  contract, guards in all four languages, and the PII masker.
- `LIVE_TMS=1 uv run python -m pytest -m live tests/test_live_sandbox.py`: 5 reasons × 4 languages against the
  real sandbox (~5 min, paced under the rate limit).
- `NDR_BASE_URL=https://<deploy> uv run python -m pytest tests/test_conversations.py`: conversation scripts
  against a deployment.
- CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs ruff, mypy, pytest, and a Docker build with a
  `/healthz` smoke test.

## Deploy

One multi-stage [Dockerfile](Dockerfile) builds the web app and serves it from FastAPI. On Render:
**New → Blueprint →** this repo. [render.yaml](render.yaml) creates the web service and a Postgres database. Set
`TMS_API_KEY` and the LLM keys in the dashboard. Details in [docs/runbook.md](docs/runbook.md).

**Voice call status (2026-12-23):** the deployment reaches Twilio and authenticates, but Twilio refuses the
call: *"Invalid or disallowed parameters provided - trial accounts have limited parameter access, upgrade your
account to unlock full functionality"*. On the trial account, Voice settings (including Geo permissions for
India) are also locked behind an upgrade. The call flow is covered by `tests/test_voice.py` with Twilio mocked.
To go live: upgrade the Twilio account, allow India under Geo permissions, set the `TWILIO_*` keys and
`VOICE_TEST_TO`, then press **Call customer** in the console.

## AI usage log

| What | Tool | How it was checked |
|---|---|---|
| Code, tests and docs | Claude Code (Claude Opus 5.5), guided by [CLAUDE.md](CLAUDE.md) as the standing spec. All 33 commits so far carry a `Co-Authored-By: Claude` line | `make test`, `make lint`, `make eval`, and runs against the sandbox and the deployment before each push |
| TMS behaviour | Claude Code probed the sandbox (rate-limited) and wrote down what it found | Findings recorded in [docs/tms-api.md](docs/tms-api.md); `tests/test_live_sandbox.py` (opt-in) |
| Web UI redesign | Claude Code with the frontend-design skill | Checked in the browser on the live deployment |
| Design choices | Proposed with Claude Code, decided by the author | Logged in [docs/decisions.md](docs/decisions.md) |
| Runtime LLM (in the product) | Free-tier chain `groq → openrouter → gemini`, used only to extract fields when the rules are unsure; never writes replies | Masked prompts (`test_no_raw_pii_reaches_any_provider`); tokens and ₹ per call logged to the timeline and summed in [eval/report.md](eval/report.md) |

## Docs

[discovery](docs/discovery.md) · [architecture](ARCHITECTURE.md) · [TMS API as probed](docs/tms-api.md) · [data notes](docs/data-notes.md) ·
[decisions](docs/decisions.md) · [runbook](docs/runbook.md) · [walkthrough prep](docs/walkthrough.md) · [understanding + demo script](docs/demo.md)
