# CLAUDE.md — Dellivery NDR Rescue Agent

This file is the standing context for every Claude Code session in this repo. Read it fully before doing anything. When reality (the TMS docs, the dataset) contradicts this file, reality wins: update this file and `docs/tms-api.md` in the same change.

---

## 1. What we are building (one paragraph)

Dellivery ships COD orders for ~2,000 D2C brands. ~18% of COD orders fail the first delivery attempt (NDR: customer unreachable, wrong/incomplete address, "not ordered", refused). Each failure that becomes a return-to-origin (RTO) costs the brand ₹150–200. Today ops calls customers by hand. We are shipping an **AI agent that picks up NDR events from the TMS, reaches the customer on a WhatsApp-style web chat in their language (English, Hindi, Hinglish, Tamil), resolves the failure into a structured outcome, writes that outcome back to the TMS idempotently, and shows everything in an ops console with human takeover.**

Pipeline: `TMS NDR events (poll/webhook) → orchestrator → customer chat channel → TMS write-back → ops console`.

## 2. Non-negotiables (graded by automated tests — never break these)

1. **Eval hooks, exact contract, behind an env flag** (`EVAL_HOOKS_ENABLED=true`):
   - `POST /api/eval/conversations` body `{"awb": str, "tms_api_key": str}` → reads that AWB's NDR from the TMS sandbox **using the key from the request body** (not our env key), starts the right conversation, returns `{"conversation_id": str, "messages": [{"text": str}]}`.
   - `POST /api/eval/conversations/{id}/messages` body `{"text": str}` → delivers one customer message and returns `{"messages": [{"text": str}]}` **only after the agent has finished acting on it, including any TMS write-back**. Synchronous. No fire-and-forget on this path.
   - Do not rename fields, wrap responses in envelopes, or add required fields. Extra optional fields inside message objects are allowed but avoid them.
   - Returns 404 when the flag is off.
2. **The test TMS sometimes loses the response to a write that succeeded.** Every write-back must be idempotent and verified: no double reschedule, no double address update, no RTO after a reschedule. See §6.
3. **Multi-tenant TMS client.** Tests pass their own `tms_api_key`. Client instances, rate limiters and caches are keyed per API key. Never leak one tenant's data into another's conversation.
4. **Never promise refunds, discounts, cashback, coupons, free delivery or compensation**, in any language. Enforced in code (output guard), not only in the prompt.
5. **"STOP" opts the customer out** (case-insensitive, trimmed, also `stop.`, `STOP!`, `स्टॉप`, `ஸ்டாப்`, `unsubscribe`). Send one short confirmation in the customer's language, send nothing after that (no reminder), log it to the timeline, call the TMS **opt-out endpoint** (per the kick-off call; it is a write, so it goes through the outbox), and do not write any delivery outcome to the TMS.
6. **PII masked in every LLM prompt and every log line.** See §8.
7. **Reply in the customer's language and script.** Hinglish → Roman-script Hinglish. Hindi in Devanagari → Devanagari. Tamil → Tamil script (Tanglish in Roman script → reply in Roman Tamil or Tamil script, but stay consistent). Language is re-evaluated each turn; customers switch.
8. Secrets never committed. `.env.example` only. The repo is public.

## 3. Tech stack (defaults — change only with a reason written in `docs/decisions.md`)

- **Backend:** Python 3.12, FastAPI, Pydantic v2, `httpx` (async), SQLAlchemy 2 + Alembic, SQLite locally, Postgres in deployment. Single process, asyncio background tasks (poller, reminder scheduler, write-back outbox worker). No Celery/Redis unless proven necessary.
- **LLM:** provider-agnostic interface in `app/llm/` (`LLMClient.complete_json(schema, messages)`), with one adapter selected by `LLM_PROVIDER` env. Use a small, cheap model for NLU and replies; count tokens and ₹ cost for every call (needed for G1). Structured outputs via JSON schema / Pydantic validation, with one repair retry, then deterministic fallback.
- **Frontend:** React + Vite + TypeScript + Tailwind in `web/`. Two surfaces: `/chat/:conversationId` (WhatsApp-style customer chat) and `/console` (ops console). Live updates via Server-Sent Events from the backend.
- **Deploy:** one Dockerfile (multi-stage: build web, serve static from FastAPI). Target Render/Railway/Fly. `/healthz` endpoint.
- **Tests:** pytest + pytest-asyncio + respx (HTTP mocking). `app/tms/fake.py` FakeTMS for chaos tests; with `FAKE_TMS_ENABLED=true` it is served at `/fake-tms` and `sk_fake_` keys route to it, so `tests/test_conversations.py` runs locally or against a deployment (`NDR_BASE_URL`).
- **Tooling:** `ruff` + `ruff format`, `mypy` on `app/` (lenient), `Makefile` with `make dev`, `make test`, `make eval`, `make lint`.

## 4. Repository layout

```
app/
  main.py                 # FastAPI app, routers, lifespan (starts workers)
  config.py               # pydantic-settings; all env vars documented in .env.example
  tms/
    client.py             # TMSClient: auth, rate limit, retries, pagination, idempotent writes
    ratelimit.py          # async token bucket per api key
    schema.py             # THE ONLY place with TMS wire details (paths, headers, fields, pagination); UNVERIFIED tags
    models.py             # domain models in our names (NdrEvent, ShipmentState, Action)
    tenancy.py            # api key -> tenant fingerprint (the only form of a key we store/log)
    poller.py             # NDR ingestion (poll; webhook endpoint if the TMS supports it)
  agent/
    orchestrator.py       # conversation lifecycle, state machine, reminders, takeover
    flows.py              # per-NDR-reason flow definitions (goals, required slots, allowed outcomes)
    nlu.py                # LLM extraction: intent, slots, language, abuse/off-topic flags
    responder.py          # reply generation in the customer's language + templates fallback
    guards.py             # STOP detection, promise guard, abuse handling, PII masking
    language.py           # script detection + language/variant tagging
    validators.py         # pincode, slot date/time, landmark, phone checks
  writeback/
    outbox.py             # durable outbox of TMS writes, idempotency keys, verify-after-write
  timeline/
    service.py            # append-only per-shipment event log
  console/
    routes.py             # list/filter, conversation view, takeover, metrics, SSE stream
  eval_hooks/
    routes.py             # the exact eval contract (flag-gated)
  brands/
    config.py             # per-brand tone, allowed actions, languages (G2)
  db/                     # models, session, alembic
web/                      # React app (chat + console)
eval/
  run_eval.py             # harness over the 300 sample conversations (G1)
  report.md               # generated: outcome accuracy, confusion matrix, ₹/rescued shipment
data/                     # downloaded pilot pack (gitignored if large; script to fetch it)
docs/
  discovery.md            # M1, max 2 pages
  tms-api.md              # what the TMS ACTUALLY does, discovered by probing
  architecture.md
  decisions.md            # short ADR log: decision, alternatives, why
  runbook.md              # deploy, env vars, how to run eval hooks
tests/
```

## 5. TMS integration rules (M2)

The sandbox is at `https://d1koyi9gmfyw6w.cloudfront.net` (docs at `/`; create a key with `POST /v1/sandbox/tenants`). **As of 2026-12-21 the host does not resolve (NXDOMAIN); see `docs/tms-api.md` for what the kick-off call states: 50/page pagination, `Idempotency-Key` header dedupe, pincode endpoint, opt-out endpoint, a lossy webhook.** Docs are thin on purpose. **Before writing client code, read the docs, probe every endpoint with a real key, and write down the real paths, fields, enums, pagination style, error shapes and any idempotency support in `docs/tms-api.md`.** Never invent field names; if unsure, probe.

Client requirements:
- **Rate limit:** async token bucket per API key at a safe margin below 30 req/min (default 27/min, burst small). Every TMS call, including retries and verification reads, goes through it. Respect `Retry-After` on 429.
- **Retries:** exponential backoff with full jitter (base 0.5s, cap ~8s, max ~5 attempts) on 5xx, 429, timeouts, connection errors. Never blindly retry a non-idempotent write; writes go through §6.
- **Pagination:** generic async iterator that follows whatever scheme the TMS uses (cursor/page/offset), with a hard page cap and a resumable checkpoint for the poller.
- **Timeouts:** connect 5s, read 15s. Structured logs per call: method, path, status, attempt, latency, api-key fingerprint (hash, never the key).
- **Ingestion:** poller pulls new NDR events per tenant, dedupes on the event ID (or `awb + attempt + reason` if no ID), upserts shipments, creates one conversation per NDR episode. Webhook endpoint too if the TMS supports webhooks.

## 6. Idempotent write-back (M2 + M4) — the hardest graded part

Model: **outbox + idempotency key + verify-after-write.**

1. A resolved outcome becomes one row in `writeback_outbox` with a deterministic `idempotency_key = sha256(tenant_fingerprint | awb | ndr_episode_id | action)`. A unique constraint makes double-enqueue impossible.
2. Before writing, **read current shipment state** from the TMS. If the desired change is already present (same slot already scheduled, same address already set, RTO already marked), mark the outbox row `done` without writing.
3. Send the write. If the TMS supports an idempotency header, send it with the key.
4. If the response is lost (timeout, connection reset, 5xx after send), **do not retry blindly**: re-read the shipment state and check whether the write landed. Only re-send if it clearly did not.
5. Record every step in the timeline: `writeback_attempted`, `writeback_verified`, `writeback_skipped_already_applied`, `writeback_failed`.
6. Conflicting outcomes in one episode (customer reschedules, then refuses) → only the final confirmed outcome is written. Never write RTO over an applied reschedule without explicit reconciliation logged.
7. On the eval path, the message endpoint awaits the outbox processing of that conversation (with a bounded wait) before returning.

Tests must cover: lost response on a successful write → exactly one change in TMS; 500 then success; 429 storm; duplicate customer confirmation; process restart mid-write.

## 7. Conversation agent (M3)

**Architecture: deterministic state machine owns control flow; the LLM only does understanding (NLU → JSON) and phrasing.** The LLM never decides to write to the TMS by itself and never invents slots, dates or policies.

Per NDR reason (map the TMS's real reason codes in `flows.py`):

Real reason codes (from the seeded data, `docs/data-notes.md`; the TMS itself is not yet probed). "Not ordered" is not its own code: it is `CUSTOMER_REFUSED` with courier remark "Customer says not ordered".

| `reason_code` (+ remark) | Opening goal | Outcomes |
|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | Confirm they still want it, get a new delivery slot | `reattempt_scheduled` (date + slot), `rto_confirmed` |
| `FUTURE_DELIVERY_REQUESTED` | Get the day + slot they want | `reattempt_scheduled`, `rto_confirmed` |
| `ADDRESS_ISSUE` (remarks: pincode mismatch / house number missing / landmark needed) | Collect corrected line1 (house no) + landmark + 6-digit serviceable pincode | `address_updated` (+ reattempt), `rto_confirmed` |
| `COD_NOT_READY` | Offer switch to prepaid (TMS sends the payment link) or a later slot | `prepaid_switch_requested`, `reattempt_scheduled`, `rto_confirmed` |
| `CUSTOMER_REFUSED` + "Customer says not ordered" | Lightly verify (brand, item); **if they insist, RTO: don't fight** (Ritu) | `rto_confirmed`, or `reattempt_scheduled` if they recall it |
| `CUSTOMER_REFUSED` + "Refused at door" | Ask why, no pressure; offer re-attempt or prepaid if brand allows | `reattempt_scheduled`, `prepaid_switch_requested`, `rto_confirmed` |
| Any other code | Ask what happened, route to closest flow or human | any, or `needs_human` |

**Multi-turn rule:** extract every slot the customer gave in each message (merge with what's already known), confirm immediately once all required fields are present and valid, otherwise ask **only** for what's missing or invalid. The graders play live customers with hidden, genuinely multi-turn conversations. The labelled set happens to be one-shot (turn 1 carries all slots, turn 2 is "yes"), so this rule also keeps replayed conversations within their turns. `make eval` reports both final-outcome accuracy and turns-to-resolution.

Rules:
- **Slots:** offer only slots that are valid (from the TMS if it exposes them). Otherwise use the brief's rule: today to +3 days, no Sundays, slots `morning` / `afternoon` / `evening` (brand config may narrow them). Parse relative dates ("kal shaam", "நாளை", "day after tomorrow") against Asia/Kolkata time.
- **Pincode:** exactly 6 digits, first digit 1–9; if the TMS or dataset gives serviceable pincodes, check them (bonus). Mismatch with stated city → ask once to confirm.
- **Confirm back** the full outcome in the customer's language before writing ("So: re-delivery on Tue 23 Dec, 10am–1pm, at <address>, near <landmark>. Correct?"). Write only after an explicit yes.
- **One reminder** if no reply after `REMINDER_AFTER_MINUTES` (configurable, short in dev). Never a second one. No reminder after opt-out, close or takeover. Still silent after the reminder → `needs_human` (hand to the desk; never auto-RTO).
- **Abuse:** one calm, polite closing message that offers the ops/brand contact, mark `closed_abuse`, flag in console, no write-back. No arguing, no mirroring.
- **Off-topic:** one brief redirect; if it continues, offer human handoff.
- **Refusal to engage / "don't call me":** close politely, record `customer_declined`.
- **Human takeover:** when ops takes over, the agent stops replying immediately; ops messages go out through the same channel; ops can hand back.
- Outcomes are a Pydantic model (`Outcome`), not free text. Store raw NLU JSON per turn for debugging.

## 8. Safety (M6)

- **PII vault:** before any LLM call, replace PII with reversible placeholders: customer name, phone numbers (10-digit and +91), emails, original address lines, house/flat numbers → `<NAME_1>`, `<PHONE_1>`, `<ADDR_1>`, `<NUM_3>`. Pincodes and city names may stay (needed for validation and not personal alone). Rehydrate only in our own code, after the LLM returns. Unit-test the masker in all four languages.
- **Logs:** a logging filter applies the same masking. The AWB is fine to log. API keys are logged only as hashes.
- **Promise guard:** every outgoing message passes `guards.check_outgoing()`: multilingual keyword and pattern list (refund, discount, cashback, coupon, free, compensation, वापस पैसे, छूट, रिफंड, பணம் திரும்ப, தள்ளுபடி …) + an LLM-free fallback template. If a customer asks for a refund/discount, say this chat can't arrange that and offer the brand's support channel (from brand config).
- Opt-out is respected across conversations for that phone/tenant: stored as `opt_outs(tenant_fp, sha256(tenant|phone))`, closes every open conversation for that number, blocks new ones, and calls the TMS opt-out per shipment.

## 9. Timeline and ops console (M4, M5)

- `timeline_events` is append-only: `ndr_received`, `conversation_started`, `message_out`, `message_in`, `reminder_sent`, `language_detected`, `outcome_proposed`, `outcome_confirmed`, `writeback_*`, `opt_out`, `takeover_started/ended`, `closed_*`.
- Console: live list (SSE) with filters (status, NDR reason, language, brand, needs-human), conversation view with the timeline side by side, takeover button, send-as-ops box.
- Metrics (definitions in `docs/discovery.md`, keep them consistent): **contacted** (≥1 message delivered), **responded**, **resolved** (outcome confirmed), **rescued %** = (reattempt scheduled + address updated + prepaid switch) ÷ contacted, **median time to resolve**, opt-out rate, takeover rate, ₹ LLM cost per rescued shipment.

## 10. Evaluation (G1) and brand config (G2)

- `make eval` runs the 300 sample conversations through NLU + state machine (replaying customer turns), compares the final outcome with the label, and writes `eval/report.md` with accuracy, per-language and per-reason breakdown, confusion matrix, failures list, total tokens and ₹ cost per rescued shipment. Keep a held-out split; do not tune prompts on the whole set.
- Brand config (YAML in `brands/`): tone (formal/friendly), allowed actions (e.g. prepaid switch on/off), languages, support contact, slot windows. Default brand used when unknown.

## 11. Working agreements for Claude Code

- **Plan → small commits.** For any task over ~1 hour, write a short plan first. One logical change per commit, conventional messages (`feat(tms): …`).
- **Tests come with the code**, especially for the TMS client, outbox, guards, validators and the eval hooks contract. `make test` must pass before you say something is done.
- **Run it.** After changing an endpoint, hit it (curl or the FakeTMS) and show the output. Don't claim something works without running it.
- **Don't touch real data destructively.** Sandbox tenants only. Never put a real API key in code, tests, fixtures or logs.
- **Respect the rate limit in your own probing**: you share the 30 req/min budget with the app.
- Keep `docs/` current: when you learn something about the TMS or the data, write it down the same session.
- When a requirement is ambiguous, pick the option the automated tests are most likely to check, write the choice in `docs/decisions.md`, and move on.
- Prefer boring, readable code over clever abstractions. This is a 5-day FDE build that a reviewer will read.

## 12. Definition of done (check before calling the project finished)

- [ ] Both eval hooks match the contract exactly and pass a scripted run in all 4 languages against the live sandbox.
- [ ] Chaos tests: lost-response, 500s, 429s, duplicate confirmations → exactly one TMS change each.
- [ ] Reschedule, address update (with pincode check), RTO, prepaid switch all write back and show in the timeline.
- [ ] STOP, abuse, off-topic, refund-ask, language switch mid-conversation all handled.
- [ ] Reminder fires once and only once.
- [ ] Console: live list, filters, conversation + timeline, takeover, metrics.
- [ ] PII masking verified in prompts and logs (test + sample log in docs).
- [ ] `docs/discovery.md` ≤ 2 pages; README with architecture diagram, setup, env vars, deploy URL, how to enable eval hooks.
- [ ] Deployed, `EVAL_HOOKS_ENABLED=true` on the deployment, `/healthz` green.
- [ ] `eval/report.md` with accuracy and ₹ per rescued shipment.
- [ ] Walkthrough prep in `docs/walkthrough.md`: wrong-reschedule role-play notes for the ops head, scoping trade-offs, week-1 rollout metrics.