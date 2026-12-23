# Runbook

## Local
```bash
uv sync                                   # Python deps
cp .env.example .env                      # then set TMS_API_KEY etc.
make dev                                  # migrate + uvicorn on :8000  (or: uv run python -m uvicorn app.main:app --reload)
make test | make lint
cd web && npm install && npm run build    # optional: UI served by FastAPI from web/dist
```
On the dev box, Windows Application Control blocks venv `.exe` shims: always use `uv run python -m <tool>`.

## Environment variables
See `.env.example`. Key ones:

| Var | Default | Purpose |
|---|---|---|
| `EVAL_HOOKS_ENABLED` | false | `/api/eval/*` return 404 unless true |
| `TMS_BASE_URL` | sandbox URL | real TMS; eval requests use the `tms_api_key` from their body |
| `FAKE_TMS_ENABLED` | false | serve FakeTMS at `/fake-tms`; keys starting `sk_fake_` go to it |
| `LLM_CHAIN` + `GROQ_API_KEY` / `OPENROUTER_API_KEY` / `GEMINI_API_KEY` | empty (rules only) | free-tier LLM chain, called only when the rules are unsure |
| `WRITEBACK_WAIT_S` | 20 | max wait for a TMS write before the eval message endpoint replies |
| `DATABASE_URL` | SQLite file | `postgresql+asyncpg://…` in production |

## Eval hooks
```bash
# start (reads the NDR from the TMS with the key in the body)
curl -X POST $URL/api/eval/conversations -H 'content-type: application/json' \
  -d '{"awb":"<AWB>","tms_api_key":"<key>"}'
# customer message (returns after the agent acted, incl. TMS write-back)
curl -X POST $URL/api/eval/conversations/<id>/messages -H 'content-type: application/json' -d '{"text":"kal shaam"}'
```
Demo without a real TMS (`FAKE_TMS_ENABLED=true`):
```bash
KEY=$(curl -s -X POST $URL/fake-tms/_debug/tenants -H 'content-type: application/json' -d '{}' | jq -r .api_key)
# 20 seeded AWBs DEMO000000..DEMO000019 with mixed reasons; changes: GET $URL/fake-tms/_debug/writes?api_key=$KEY
```

## Conversation tests against a deployment
```bash
NDR_BASE_URL=https://<deploy-url> uv run python -m pytest -q tests/test_conversations.py
```

## Live sandbox suite (real TMS)

Put a sandbox key in `.env` (`TMS_API_KEY=`; create one with `POST /v1/sandbox/tenants {"name": "..."}`), then:

```
LIVE_TMS=1 uv run python -m pytest -m live tests/test_live_sandbox.py -v
```

20 cases (5 reason codes × 4 languages), about 6 TMS calls each, ~5 minutes: the shared per-key token bucket
keeps it under 30 req/min. Each case creates a fresh NDR with `POST /v1/sandbox/ndr`, drives it through our eval
hooks with the real key, then asserts the shipment state and timeline read back from the TMS.

## Eval harness

```
uv run python -m eval.run_eval [--only labelled|synthetic-dev|synthetic-test]   # writes eval/report.md
uv run python scripts/gen_synthetic.py [--n 400]   # local Ollama; resumable; --fresh to restart
```

## Ops console and customer chat

- **Console:** `/console`. On the demo deployment it opens without a token (`CONSOLE_AUTH=false`, sandbox data only). Anywhere with real customers, keep `CONSOLE_AUTH=true` and set `CONSOLE_TOKEN` (a long random value) on the server; without it the console API returns 404, because it shows customer messages. Paste the token at the prompt, or open `/console#token=<token>` (the fragment never reaches the server and is removed from the address bar). The token is sent only as an `Authorization` header, including on the live stream, so it never appears in access logs.
- **What ops can do:** filter the live list (status, NDR reason, language, brand, needs a person), read a conversation next to the shipment timeline, **Take over** (the agent goes silent at once), reply (replying takes over; the promise guard still applies, and nothing can be sent after STOP), **Hand back to agent**. Metrics follow `docs/discovery.md`.
- **Customer chat:** `/chat/<conversation_id>`. The id is the customer's link. Agent replies, ops replies and the reminder all arrive on the same stream.
- **Local demo:** `CONSOLE_TOKEN=dev-console FAKE_TMS_ENABLED=true EVAL_HOOKS_ENABLED=true uv run uvicorn app.main:app`, build the web app (`cd web && npm run build`), then start a few conversations with a `sk_fake_` key through the eval hooks.

## Deploy (Render)

`render.yaml` creates a free Postgres (`ndr-db`) and passes its `connectionString` as `DATABASE_URL`; the app
rewrites `postgres://` to `postgresql+psycopg://`, and the container runs `alembic upgrade head` on start
(verified locally against `postgres:16-alpine`). Set `TMS_API_KEY` (our tenant, for the poller/webhook) and the
free-tier LLM keys (`GROQ_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`) in the dashboard; all are `sync: false`. Render sets `RENDER_EXTERNAL_URL`, which is used to
register the TMS webhook at startup.

1. Push to GitHub; CI (`.github/workflows/ci.yml`) runs ruff, mypy, pytest and a docker build + healthz smoke.
2. Render: **New + → Blueprint →** pick the repo (`render.yaml`). Health check: `/healthz`.
3. State lives in the blueprint's Postgres. Render's free Postgres expires after 30 days; upgrade it before any real pilot.
