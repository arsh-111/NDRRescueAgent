# Architecture

## 1. Overview

The NDR Rescue Agent is a modular monolith: one FastAPI process that ingests failed-delivery (NDR) events from
the Dellivery TMS, talks to the customer in English, Hinglish, Hindi or Tamil, writes the agreed outcome back to
the TMS, and shows everything to ops in a live console. The React front end (customer chat and ops console) is
built into the same container and served by FastAPI.

| Concern | Choice |
|---|---|
| Runtime | Python 3.12, FastAPI, asyncio; one process, no queue or broker |
| Persistence | SQLAlchemy 2 + Alembic. PostgreSQL in deployment, SQLite locally and in tests |
| Control flow | Deterministic state machine. An LLM is used only to extract fields when rules are unsure |
| Replies | Fixed templates in four languages. No generated text reaches the customer |
| TMS writes | Durable outbox, deterministic idempotency key, read before write, re-read after a lost response |
| Front end | React + Vite + TypeScript + Tailwind, live updates over Server-Sent Events |

Status words used below: **tested** means covered by the automated suite (`tests/`); **verified live** means
observed against the TMS sandbox or the Render deployment; **not live** means implemented but not exercised
end to end in production.

## 2. System diagram

```mermaid
flowchart LR
    subgraph EXT[External services]
        TMS[(TMS sandbox)]
        LLM[Free-tier LLM providers]
        TW[Twilio Voice]
    end

    subgraph APP[FastAPI process]
        CLI[TMS client<br/>per-key auth, rate limit, retries]
        POLL[Poller and webhook]
        EVAL[Eval hooks API]
        ORC[Orchestrator<br/>state machine]
        NLU[NLU<br/>rules first]
        GRD[Guards<br/>STOP, promises, PII]
        TPL[Reply templates]
        SCH[Reminder scheduler]
        VOX[Voice adapter]
        OUT[Outbox]
        TL[Timeline]
        API[Console and chat API<br/>REST + SSE]
    end

    DB[(PostgreSQL / SQLite)]

    subgraph UI[User interfaces]
        CHAT[Customer chat]
        OPS[Ops console]
    end

    TMS -- NDR feed and webhook --> POLL
    POLL --> CLI
    EVAL --> CLI
    CLI <--> TMS
    POLL --> ORC
    EVAL --> ORC
    ORC --> NLU
    NLU -- masked text --> LLM
    ORC --> GRD
    ORC --> TPL
    SCH --> ORC
    SCH --> OUT
    ORC --> VOX
    VOX <--> TW
    ORC -- confirmed outcome --> OUT
    OUT --> CLI
    ORC --> TL
    OUT --> TL
    ORC --> DB
    OUT --> DB
    TL --> DB
    DB --> API
    API <--> CHAT
    API <--> OPS
    OPS -- takeover, reply --> ORC
```

The eval hooks are a separate entry point used by the automated graders: they bring their own TMS API key
per request and do not depend on the poller.

## 3. Components

| Component | Code | Responsibility |
|---|---|---|
| Configuration | [app/config.py](app/config.py) | All settings from environment variables (`.env.example` lists them) |
| TMS client | [app/tms/client.py](app/tms/client.py), [schema.py](app/tms/schema.py) | One client per API key: bearer auth, token bucket, retries for reads, pagination. Every TMS path, header and field name lives in `schema.py` |
| Tenancy | [app/tms/tenancy.py](app/tms/tenancy.py) | API key → 16-hex `sha256` fingerprint, the only form of a key that is stored or logged |
| Ingestion | [app/tms/poller.py](app/tms/poller.py), [app/eval_hooks/routes.py](app/eval_hooks/routes.py) | Poller, webhook trigger and the eval start endpoint |
| Orchestrator | [app/agent/orchestrator.py](app/agent/orchestrator.py) | Conversation lifecycle, state machine, reminders, voice trigger, takeover, opt-out |
| Flows | [app/agent/flows.py](app/agent/flows.py) | Maps TMS reason code + courier remark to a flow and its allowed outcomes |
| NLU | [app/agent/nlu.py](app/agent/nlu.py), [language.py](app/agent/language.py), [validators.py](app/agent/validators.py) | Rule-based extraction (dates in Asia/Kolkata, slots, clock times, address parts, intents), language detection, validation |
| LLM chain | [app/llm/chain.py](app/llm/chain.py) | One OpenAI-compatible client over an ordered free-tier chain (`LLM_CHAIN`, e.g. Groq → OpenRouter → Gemini) |
| Replies | [app/agent/responder.py](app/agent/responder.py) | Templates in en / Hinglish / hi / ta, friendly or formal per brand |
| Guards | [app/agent/guards.py](app/agent/guards.py) | STOP detection, abuse, refund/discount asks, outgoing promise guard, PII masking for prompts and logs |
| Brand config | [app/brands/brands.yaml](app/brands/brands.yaml), [config.py](app/brands/config.py) | Tone, enabled languages, allowed actions, support contact |
| Outbox | [app/writeback/outbox.py](app/writeback/outbox.py) | Durable, idempotent TMS writes (section 7) |
| Timeline | [app/timeline/service.py](app/timeline/service.py) | Append-only event log per shipment |
| Voice | [app/voice/](app/voice/) | Twilio outbound call and signed webhooks (section 6) |
| Console and chat | [app/console/](app/console/), [web/src/](web/src/) | Ops REST API + SSE stream, customer chat API + SSE stream, React UI |
| Background loops | [app/main.py](app/main.py) | Started in the FastAPI lifespan (section 10) |

## 4. External TMS integration

Wire behaviour was probed against the sandbox on 2026-12-21; findings are in [tms-api.md](docs/tms-api.md).

| Aspect | Implementation |
|---|---|
| Auth | `Authorization: Bearer <api key>`, one `httpx.AsyncClient` per key |
| Rate limit | The TMS allows 30 requests/min per key. Each key gets a token bucket at **27/min with a burst of 3** (`TMS_RATE_PER_MIN`, `TMS_BURST`). Every call acquires a token: polling, lookups, retries, pre-write and verification reads, writes and webhook registration |
| 429 | `Retry-After` (integer seconds) pauses the whole bucket for that key, so other callers on the same key wait too. HTTP-date `Retry-After` is not parsed |
| Retries | `TMSClient.request()` retries reads on 5xx, 429, timeouts and connection errors: up to 5 attempts, full-jitter backoff (base 0.5 s, cap 8 s). Other 4xx are not retried |
| Writes | `TMSClient.write()` calls `send_once()`: **one attempt, never retried by the client**. The resend decision belongs to the outbox |
| Timeouts | 5 s connect, 15 s read |
| Pagination | `page`/`per_page`/`next_page`; hard cap of 200 pages (`TMS_PAGE_CAP`) with a warning when truncated |
| Logging | Method, path, status, attempt, latency and tenant fingerprint per call; never the key |

Request budget: one `GET /v1/ndr?awb=` per eval start; a write costs one read, one write and one verification
read in the normal case. Because the outbox retry loop (5 iterations) wraps a read that itself retries up to
5 times, a persistently failing TMS can consume up to 25 reads for one outbox row; they are all rate limited.

## 5. NDR ingestion and conversation lifecycle

### Ingestion

| Source | Behaviour |
|---|---|
| Poller (`POLLER_ENABLED=true`, uses `TMS_API_KEY`) | Every `POLL_INTERVAL_S`, reads page 1 to learn the last page, walks backwards from the last page and stops at the first page with nothing new (new NDRs are appended at the end; closed ones drop out and shift offsets), then ingests page 1 |
| Webhook `POST /api/webhooks/tms/{tenant_fp}` | Treated only as a trigger: takes the AWB from the payload and re-reads the NDR with our own key. Unknown fingerprints get 404. The payload is not signed or verified (the TMS documents no signature; payload shape is still unobserved) |
| Eval hook `POST /api/eval/conversations` | Registers the key from the request body, looks the AWB up with that key, and starts a conversation |

Deduplication: `ndr_events` has a unique constraint on `(tenant_fp, ndr_id)`. The poller and webhook go through
`Orchestrator.ingest()`, which checks `(tenant_fp, ndr_id)` under a per-tenant lock and skips known NDRs. The
eval hook calls `start()` directly, so each eval call creates a new conversation (the NDR row itself is
upserted, not duplicated). This is intentional: graders may replay the same AWB.

### States

Conversation `status` ([models.py](app/db/models.py), set in the orchestrator):

| Status | Meaning |
|---|---|
| `open` | The agent is collecting or confirming |
| `resolved` | The customer confirmed **and** the outbox row finished `done` or `skipped` |
| `needs_human` | Handed to ops: customer asked, unsupported flow, silence after reminder (and call), or write-back not confirmed within `WRITEBACK_WAIT_S` / failed |
| `closed_opt_out` | STOP received (or another conversation for the same phone opted out). Terminal |
| `closed_abuse` | Abusive message; one closing reply. Terminal |

`taken_over` is a separate flag: while true, the agent stores customer messages but does not reply.

The state machine's `stage` (inside `conversations.state`) is `collect` → `confirm` → `done`. A change of mind
after `done` returns to `collect` with a new `revision`.

Outbox row `status`: `pending` → `in_flight` → `done` (write sent and verified) | `skipped` (already applied,
nothing sent) | `failed` (rejected, read failed, or attempts exhausted) | `blocked` (conflict, e.g. RTO over a
booked re-attempt).

How these combine:

| Moment | Conversation | Outbox | Customer sees |
|---|---|---|---|
| Outcome read back | `open`, stage `confirm` | none | "So: … Is that correct?" |
| Explicit yes | `open` | row `pending` → `in_flight` | nothing yet (the request is still being handled) |
| Write verified or already applied | `resolved`, stage `done` | `done` / `skipped` | "Done! …" |
| Write not finished in `WRITEBACK_WAIT_S` (20 s), failed or blocked | `needs_human`, stage `done` | `pending`/`in_flight` (keeps running), or `failed`/`blocked` | "Thanks, I've noted this. Our team will confirm it with you here shortly." |

The "Done" message is only sent after the outbox reports `done` or `skipped`. One limitation: if a slow write
finishes after the 20 s wait, the conversation stays `needs_human` even though the TMS was updated; the
timeline shows `writeback_verified`.

## 6. Agent orchestration

One customer message ([orchestrator.py](app/agent/orchestrator.py) `handle()`, serialised per conversation
by an in-process lock):

1. Store the message and append `message_in`.
2. If the conversation is closed or taken over, stop.
3. Re-detect the language, limited to the brand's enabled languages; log `language_detected` on a change.
4. STOP (`guards.is_stop`: exact keywords after trimming punctuation, including `stop`, `unsubscribe`,
   `स्टॉप`, `ஸ்டாப்`, plus "don't message me" phrases): one confirmation, close, record the opt-out
   (per phone hash, or per shipment with `OPT_OUT_SCOPE=shipment`), and enqueue the TMS opt-out write for
   the affected shipments. No delivery outcome is written.
5. NLU: rules first. The LLM is called only when the rules found nothing usable, or found partial details while
   required slots are still missing. The LLM output is validated against a schema (one repair retry per
   provider, then the next provider); if every provider fails, the rules result is used.
6. `_step()`: abuse → close; human requested → `needs_human`; refund/discount ask → decline and offer the brand
   contact; otherwise merge new slots, ask only for what is missing or invalid, or read back the full outcome.
   Address flows check the 6-digit pincode, confirm once if it doesn't match the city, and ask the TMS whether
   it is serviceable before proposing.
7. After an explicit yes: `_commit()` appends `outcome_confirmed`, enqueues the write and waits (section 7).
8. Every outgoing message, from the agent or from ops, passes `guards.check_outgoing()`. A match on the
   multilingual refund/discount/cashback/coupon/free/compensation patterns replaces the agent's message with a
   safe template and logs `promise_blocked`; an ops message is refused.

Reminders and voice (`tick()`, every `REMINDER_CHECK_S`): if the agent spoke last and the customer has been
silent for `REMINDER_AFTER_MINUTES`, send one reminder. After another silent window, if voice is configured and
the flow collects a date, place one Twilio call; otherwise, or one window after the call, set `needs_human`.
Silence never triggers an RTO.

Voice ([app/voice/](app/voice/)): the customer's number is read from the TMS at call time. TwiML asks in the
customer's language; speech or keypad answers are converted into a text message and passed to `handle()`, so
calls use the same rules and write-back as chat. Every Twilio webhook is checked against `X-Twilio-Signature`.
Status: **tested** with Twilio mocked; **not live**: the Twilio trial account refuses the call (see the
README).

## 7. Reliable and idempotent TMS write-back

The goal is that each confirmed outcome results in at most one change in the TMS, including when a response is
lost. The mechanism ([outbox.py](app/writeback/outbox.py)):

1. **Deterministic key.** `idempotency_key = sha256(tenant_fp | awb | episode_id | action)`, where
   `episode_id = <ndr_id>#r<revision>` (opt-out uses the episode `opt-out`). `writeback_outbox.idempotency_key`
   is unique, so a duplicate confirmation maps to the same row instead of a second write.
2. **Durable before sending.** The row is committed `in_flight` with `attempts += 1` and a
   `writeback_attempted` event before the request is sent.
3. **Read before write.** The shipment is read first. If the change is already present (same slot and status,
   same address fields, RTO marked, prepaid mode, opted out) or our tagged event is in the shipment timeline, the
   row finishes `skipped` (never sent) or `done` (sent earlier, now confirmed) without writing.
4. **Conflict guard.** RTO over a scheduled re-attempt, or any delivery write on a shipment already RTO, finishes
   `blocked`. The TMS itself allows these, so this check is the only protection.
5. **Single-attempt write** with the `Idempotency-Key` header. The TMS replays the original response for a
   repeated key, even if the body differs. Re-attempt notes and RTO reasons carry the tag
   `ndr-agent:<first 12 hex of the key>`, which the TMS copies into the shipment timeline.
6. **Ambiguous result.** A timeout, connection error, 5xx or 429 after sending means the write may or may not
   have landed. The outbox does not resend immediately: it backs off, re-reads the shipment (step 3) and only
   sends again if the change is clearly absent, with the same key.
7. **Permanent rejection.** Any other 4xx (e.g. unserviceable pincode, `409 OPTED_OUT`) finishes `failed`. A
   non-retryable error on the pre-write read also finishes `failed`; a retryable read error just loops.
8. **Bounded attempts.** Up to 5 iterations (`TMS_MAX_ATTEMPTS`), then `failed` with `exhausted_attempts`.
9. **Recovery.** Rows left `pending` or `in_flight` (crash, restart, eval timeout) are resumed by
   `process_pending()` on every scheduler tick, using the same read-first logic. On the eval path the write
   task is shielded, so the 20 s bounded wait never cancels it mid-request.

Timeline events: `writeback_attempted`, `writeback_verified`, `writeback_skipped_already_applied`,
`writeback_failed` (with a reason).

Limits of this guarantee: it depends on the TMS honouring `Idempotency-Key` and on state or tag checks being
able to see a landed write. Per-row locks are in-process, so it holds for a single application instance (see
section 10). Lost responses after a successful write were not observed on the sandbox in about 25 writes
(open question in [tms-api.md](docs/tms-api.md)); the behaviour is covered by fault-injection tests.

## 8. Persistence and multi-tenant isolation

### Data model

Defined in [models.py](app/db/models.py), migrated with Alembic ([migrations/](migrations/)). Only two links are
database foreign keys (solid lines below); the others are joins on `(tenant_fp, awb)` or `conversation_id` done
in code (dashed lines).

```mermaid
erDiagram
    shipments ||..o{ ndr_events : "tenant_fp + awb"
    ndr_events ||--o{ conversations : ndr_event_id
    conversations ||--o{ messages : conversation_id
    conversations ||..o{ timeline_events : conversation_id
    conversations ||..o{ writeback_outbox : conversation_id
    conversations ||..o| opt_outs : conversation_id

    shipments {
        int id PK
        string tenant_fp
        string awb
        string brand
        string pincode
        string payment_mode
        string phone_hash
        json raw
    }
    ndr_events {
        int id PK
        string tenant_fp
        string ndr_id
        string awb
        string reason_code
        text courier_remark
        int attempt_no
        json raw
    }
    conversations {
        string id PK
        string tenant_fp
        string awb
        int ndr_event_id FK
        string status
        string language
        json state
        json outcome
        bool taken_over
        datetime reminder_sent_at
    }
    messages {
        int id PK
        string conversation_id FK
        string direction
        string sender
        text text
        json nlu
    }
    timeline_events {
        int id PK
        string tenant_fp
        string awb
        string conversation_id
        string type
        json data
    }
    writeback_outbox {
        int id PK
        string idempotency_key UK
        string tenant_fp
        string awb
        string episode_id
        string action
        json payload
        string status
        int attempts
        text last_error
    }
    opt_outs {
        int id PK
        string tenant_fp
        string phone_hash
        string conversation_id
    }
```

| Table | Holds | Key constraints and notes |
|---|---|---|
| `shipments` | Latest known shipment state per AWB: brand, city, pincode, payment mode, COD amount, `phone_hash`, last raw TMS payload | Unique `(tenant_fp, awb)`. `raw` contains customer PII |
| `ndr_events` | One row per failed attempt: reason code, courier remark, attempt number, raw payload | Unique `(tenant_fp, ndr_id)`; `ndr_id` is the TMS id, or `awb\|attempt\|reason` if absent |
| `conversations` | One chat episode: status, language, state-machine slots and stage (`state`), confirmed `outcome`, `taken_over`, reminder time | Primary key is a random UUID, which is also the customer chat URL |
| `messages` | Every inbound and outbound message, with sender (`customer`, `agent`, `ops`) and the raw NLU JSON for inbound turns | FK to `conversations` |
| `timeline_events` | Append-only event log per shipment (`type` + JSON `data`) | Never updated or deleted by the code |
| `writeback_outbox` | One row per TMS write: action, payload, status, attempts, last error | Unique `idempotency_key` (section 7) |
| `opt_outs` | STOP records | Unique `(tenant_fp, phone_hash)`. With `OPT_OUT_SCOPE=shipment` the opt-out closes only that shipment's conversation |

All tenant-owned rows carry `tenant_fp`.

### Isolation and credentials

Isolation: TMS clients, rate limiters and the in-memory key registry are keyed by fingerprint, and every
query filters by `tenant_fp`. Phone numbers used for opt-out matching are stored as
`sha256(tenant_fp | phone)`.

Credentials: API keys are **not persisted**. `register_key()` keeps the key in an in-memory map
(fingerprint → key), filled when the eval hook receives a key or, at startup, from `TMS_API_KEY` (when the
poller is enabled or a public URL is set for webhook registration). Background work (outbox resume, voice
lookups) finds the key through this map.

After a restart the map is empty:

| What | Effect |
|---|---|
| Outbox rows | Still in the database. `process_pending()` skips rows whose tenant has no key (logged) and resumes them once that key is registered again (the next eval call with it, or `TMS_API_KEY` at startup) |
| Conversations | Still in the database. A confirmation for a tenant with no key cannot be written; the customer gets the "team will confirm" reply and the conversation goes to `needs_human` |
| FakeTMS tenants (`sk_fake_`) | Lost completely: the fake TMS is in memory |
| Rate limiter, LLM circuit state, voice | Reset; voice calls for unknown tenants fail (see section 12) |

This is a deliberate trade-off (keys are never written to disk; [decisions.md](docs/decisions.md)). It means a
grader's pending write cannot complete after a restart until that grader calls again.

## 9. Security and PII protection

| Area | What is implemented | Limits |
|---|---|---|
| LLM prompts | Before any LLM call, `PiiVault` replaces the customer's known name (each word over 2 letters), the original address line (exact match), emails, Indian mobile numbers (10-digit, optional +91) and house-number patterns (English, Hindi, Tamil keywords, `#12`, `A-12`, `302,`) with placeholders such as `<NAME_1>`, `<PHONE_1>`. Values are restored in our code after the call | **Redaction, not anonymisation.** Not masked: names the agent doesn't already know, landlines, street names, landmarks, pincodes and cities (kept on purpose for validation). In "मकान नंबर 42B" a trailing letter can remain |
| Logs | A filter on the root handlers masks emails, mobile numbers and house numbers in every formatted message. API keys appear only as fingerprints | Names are not masked in logs; exception tracebacks are not passed through the filter |
| Database | Stores full message text and the raw NDR payload (`shipments.raw`, `ndr_events.raw`), which includes the customer's name, phone number and address | Needed for the console; access is through the console API only |
| Console API | Bearer token (`CONSOLE_TOKEN`, constant-time compare) when `CONSOLE_AUTH=true` (default). The demo deployment sets `CONSOLE_AUTH=false` because it holds sandbox data only | No per-user accounts or roles |
| Customer chat | Anyone with a conversation URL (random UUID) can read and post in it | Acceptable for a demo channel; a real channel (WhatsApp) would replace it |
| Webhooks | Twilio: `X-Twilio-Signature` HMAC-SHA1 checked on every request. TMS: no signature available; the payload is only used as a trigger and the NDR is re-read with our key | A forged TMS webhook costs one rate-limited read |
| Promises | Every outgoing message passes the multilingual promise guard (section 6) | Pattern-based; phrasing outside the patterns would not be caught |
| Secrets | Read from environment variables only; `.env.example` holds names, not values; Render keys are `sync: false` | |

Example from the masking tests (synthetic data):

```text
input:  Kavya here, call 9876543210. Flat 302, Shanti Apartments, near SBI ATM
prompt: <NAME_1> here, call <PHONE_1>. <NUM_1>, Shanti Apartments, near SBI ATM
```

## 10. Deployment architecture

| Item | Configuration |
|---|---|
| Platform | Render, from [render.yaml](render.yaml): one Docker web service (free plan) and one managed PostgreSQL database |
| Container | [Dockerfile](Dockerfile): stage 1 builds `web/` with Node 22; stage 2 installs Python deps with `uv sync --frozen`, copies the app, migrations and built web assets. Start command: `alembic upgrade head && uvicorn app.main:app` |
| Processes | One uvicorn process. In its lifespan it starts: the scheduler loop (reminder `tick()` then `process_pending()`, every `REMINDER_CHECK_S`); the poller when `POLLER_ENABLED=true` and `TMS_API_KEY` is set; a one-off webhook registration when a public URL is known. There is no separate outbox worker: writes run inline on confirmation and are resumed by the scheduler loop |
| Database | `DATABASE_URL` from the Render database (`postgres://` is rewritten to `postgresql+psycopg://`). SQLite file by default locally |
| Health | `GET /healthz` returns `{"status":"ok","llm":[providers with a key]}` |
| External dependencies | TMS sandbox (required), LLM providers (optional; rules work alone), Twilio (optional) |
| Deployment settings | `EVAL_HOOKS_ENABLED=true`, `FAKE_TMS_ENABLED=true`, `CONSOLE_AUTH=false`, `OPT_OUT_SCOPE=shipment` (sandbox NDRs share one phone number), `POLLER_ENABLED=false`, `LLM_CHAIN=groq,openrouter,gemini`. Secret values are set in the Render dashboard |

Restart behaviour: migrations run on start; database state survives; in-memory state (API keys, FakeTMS
tenants, rate limiters, LLM circuit breakers, per-conversation locks) is lost (section 8). The free plan
sleeps when idle, so the first request after idling can take up to a minute.

Scalability: the design assumes **one instance**. Running several replicas would need: a database lock or
`SELECT … FOR UPDATE SKIP LOCKED` for outbox rows and conversations instead of in-process `asyncio.Lock`s; a
shared rate limiter per API key (e.g. Redis) so replicas together stay under 30/min; durable, encrypted
storage or a secrets service for tenant keys; a single leader for the poller and scheduler; and moving the
FakeTMS out of process. The SSE streams already poll the database (1 s), so they would work across replicas.

## 11. Failure handling and recovery

| Failure | Handling |
|---|---|
| TMS 5xx / timeout on a read | Retried with backoff (up to 5); then the caller handles it (eval start returns 502; pincode check treats it as serviceable and the write decides) |
| TMS 429 | Bucket paused for `Retry-After`, then retried |
| Lost response on a write | Re-read, check state and tag, resend only if absent, with the same idempotency key (section 7) |
| Permanent TMS rejection | Outbox `failed`, `writeback_failed` in the timeline, conversation `needs_human` |
| Process restart mid-write | Row stays `pending`/`in_flight`; resumed by `process_pending()` once the tenant's key is registered |
| LLM provider failure or slow (> 3 s) | Circuit opens; next provider; if all fail, the rules result is used |
| Customer silent | One reminder, optionally one call, then `needs_human` |
| Scheduler or poller exception | Logged; the loop continues on the next interval |

Observability: structured log lines per TMS call and per outbox transition; the append-only timeline records
every message, proposal, confirmation, write-back step, opt-out, takeover, LLM call (tokens and ₹) and voice
event, and the console shows it next to the conversation.

## 12. Trade-offs and known limitations

| Decision or limitation | Reason / impact |
|---|---|
| State machine + templates instead of an LLM agent | Predictable, testable, cheap; replies are less varied |
| Keys only in memory | No secrets at rest; pending writes for a tenant wait for that tenant's next call after a restart |
| Single instance, in-process locks | Simple; not safe to scale horizontally without the changes in section 10 |
| Bounded 20 s wait on confirmation | Eval contract needs a synchronous answer; slow writes leave the conversation `needs_human` even if they later succeed |
| PII redaction is pattern-based | Reduces exposure to LLM providers; does not anonymise |
| Raw NDR payload stored | Needed for the console; the database holds customer contact details |
| Webchat instead of WhatsApp | Allowed by the brief; the channel is one module |
| Voice | Tested with mocks; not live on a Twilio trial account. `call_customer()` does not catch a missing tenant key, so after a restart the console's call button returns 404 and a scheduled call can end that scheduler tick early |
| TMS webhook | Registration verified; delivery payload never observed |

## 13. Testing and verification

`make test` runs pytest with respx and an in-process FakeTMS that can inject lost responses, 5xx and 429.

| Area | Tests |
|---|---|
| TMS client | [test_tms_client.py](tests/test_tms_client.py): read retries, `Retry-After`, no retry on 4xx, writes single-attempt, pagination with faults and checkpoint, tenant isolation, no key in logs |
| Rate limiter | [test_ratelimit.py](tests/test_ratelimit.py): burst then throttle, 429 pause blocks all callers, one bucket per tenant, default under 30/min |
| Write-back | [test_outbox_chaos.py](tests/test_outbox_chaos.py): lost response on a successful write, 500 then success, 429 burst, duplicate enqueue, restart before and after the write landed, already applied, RTO never over a reschedule, every action under lost responses, randomised chaos |
| Conversations | [test_conversations.py](tests/test_conversations.py): multi-turn flows in four languages, STOP, abuse, off-topic, refund asks, language switches, brand config |
| Eval contract | [test_eval_hooks_contract.py](tests/test_eval_hooks_contract.py): response shapes, key taken from the body, 404 when disabled |
| Guards and PII | [test_guards_language.py](tests/test_guards_language.py), `test_no_raw_pii_reaches_any_provider` in [test_llm_chain.py](tests/test_llm_chain.py) |
| Reminders, ingestion | [test_ingest_reminders.py](tests/test_ingest_reminders.py) |
| Console, voice | [test_console.py](tests/test_console.py), [test_voice.py](tests/test_voice.py) |
| Live sandbox | [test_live_sandbox.py](tests/test_live_sandbox.py), opt-in with `LIVE_TMS=1` |

`make eval` replays the 300 labelled conversations through the NLU and state machine and writes
[eval/report.md](eval/report.md) (final-outcome accuracy, turns to resolution, cost per rescued shipment).
