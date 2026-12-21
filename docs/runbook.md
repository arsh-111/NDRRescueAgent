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
| `LLM_PROVIDER` / `ANTHROPIC_API_KEY` / `LLM_MODEL` | none / – / claude-haiku-5-5 | optional LLM NLU overlay |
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

## Deploy (Render)
1. Push to GitHub; CI (`.github/workflows/ci.yml`) runs ruff, mypy, pytest and a docker build + healthz smoke.
2. Render: **New + → Blueprint →** pick the repo (`render.yaml`). Health check: `/healthz`.
3. Free plan uses ephemeral SQLite (state resets on redeploy); attach Postgres for persistence.
