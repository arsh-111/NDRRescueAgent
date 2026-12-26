# Architecture

One FastAPI process with three background workers (NDR poller, reminder scheduler, write-back outbox) and a
React front end served from the same container. Postgres in deployment, SQLite locally.

```mermaid
flowchart LR
    TMS[(TMS)] -- "poll /v1/ndr, webhook trigger, eval hook" --> ING[Ingestion]
    ING --> ORC[Orchestrator]
    ORC <--> NLU["NLU: rules, then LLM if unsure"]
    NLU -- masked text --> LLM[Free-tier LLM chain]
    ORC <--> G[Guards]
    ORC <--> CH[Customer chat]
    ORC -- confirmed outcome --> OB[Outbox] -- "read, write, re-read" --> TMS
    ORC & OB --> TL[(Timeline)] --> C[Console API + SSE] --> OPS[Ops console]
    OPS -- "takeover, reply, hand back" --> ORC
```

## Components

| Part | Code | Job |
|---|---|---|
| TMS client | [app/tms/client.py](../app/tms/client.py) | One client per API key. Token bucket at 27/min (TMS limit 30), retries with full-jitter backoff on 5xx/429/timeouts, honours `Retry-After`, paginates `/v1/ndr`. Wire details only in [schema.py](../app/tms/schema.py). |
| Ingestion | [app/tms/poller.py](../app/tms/poller.py), [app/eval_hooks/routes.py](../app/eval_hooks/routes.py) | Poller walks the open-NDR feed; the webhook only triggers a re-read by AWB; the eval hook reads one AWB with the caller's key. All three dedupe on `ndr_id` and create one conversation per NDR. |
| Orchestrator | [app/agent/orchestrator.py](../app/agent/orchestrator.py) | Deterministic state machine per conversation: `collect` → `confirm` → `done`. Owns every decision: what to ask, when to propose, when to write. |
| Flows | [app/agent/flows.py](../app/agent/flows.py) | Maps TMS reason code + courier remark to a flow (reschedule, address, COD, refused, not ordered, hand-off) with its required slots and allowed outcomes. |
| NLU | [app/agent/nlu.py](../app/agent/nlu.py) | Rules first (dates in IST, slots, clock times, addresses, intents in 4 languages). The LLM is asked only when the rules are unsure; it sees masked text and can only fill fields, never decide. |
| Replies | [app/agent/responder.py](../app/agent/responder.py) | Templates in en / Hinglish / Hindi / Tamil, formal or friendly per brand. No generated text reaches the customer. |
| Guards | [app/agent/guards.py](../app/agent/guards.py) | STOP detection, abuse, refund/discount asks, the outgoing promise guard, PII vault for prompts and the log filter. |
| Outbox | [app/writeback/outbox.py](../app/writeback/outbox.py) | Durable, idempotent TMS writes (below). |
| Timeline | [app/timeline/service.py](../app/timeline/service.py) | Append-only events per shipment; the console's live stream reads it. |
| Voice | [app/voice/](../app/voice/) | One Twilio call when a customer stays silent after the reminder (or from the console). Signed webhooks turn speech or keypad answers into a customer message for the orchestrator, so calls and chat share every rule. |
| Brands | [app/brands/brands.yaml](../app/brands/brands.yaml) | Tone, enabled languages, allowed actions, support contact. |
| Console | [app/console/](../app/console/), [web/src/](../web/src/) | Ops desk (list, filters, conversation + timeline, takeover, metrics) and the customer chat, both live over SSE. |

## One customer message

1. Store the message, append `message_in`, re-detect the language (limited to the brand's enabled languages).
2. Closed or taken over: stop here, the agent stays silent.
3. STOP: confirm once, enqueue the TMS opt-out, close. Abuse: one calm close with the support contact.
4. NLU extracts intents and slots; new slots merge with what's known.
5. The state machine either asks only for what's missing, reads the full outcome back, or (after an explicit
   yes) commits it.
6. Every reply passes the promise guard, then is stored and streamed to the chat.

## Write-back: exactly one change per outcome

1. A confirmed outcome becomes one outbox row with key `sha256(tenant | awb | ndr episode | action)`; a unique
   constraint makes a double enqueue impossible. A change of mind is a new episode (`<ndr_id>#r<n>`).
2. Read the shipment first. Already applied (same slot, same address, RTO already marked): mark done, write
   nothing. RTO over a booked re-attempt: refuse and hand to ops (the TMS itself allows it).
3. Write with the TMS `Idempotency-Key` header. Re-attempt and RTO writes carry a tag `ndr-agent:<12 hex>`
   that the TMS copies into the shipment timeline.
4. Lost response (timeout, reset, 5xx after sending): don't retry blindly. Re-read the shipment and look for
   our tag or the target state; re-send only if it clearly didn't land.
5. Each step lands in the timeline: `writeback_attempted`, `writeback_verified`,
   `writeback_skipped_already_applied`, `writeback_failed`.
6. The eval message endpoint waits for its conversation's outbox row (up to `WRITEBACK_WAIT_S`) before
   replying, so the TMS already shows the change when the reply arrives.

Covered by [tests/test_outbox_chaos.py](../tests/test_outbox_chaos.py): lost response on a successful write,
500 then success, 429 storm, duplicate confirmation, restart before and after the write landed.

## Tenancy and secrets

API keys are never stored or logged. Everything is keyed by a fingerprint (`sha256` prefix of the key,
[tenancy.py](../app/tms/tenancy.py)); the outbox worker looks keys up in memory, filled when a tenant calls.

## PII

Before any LLM call, names, phone numbers, emails, the original address and house numbers become
placeholders, and are put back only in our code. The same masking runs on every log line. Real output from
the code (`guards.PiiVault` and `guards.PiiLogFilter`):

```text
prompt: <NAME_1> here, call <PHONE_1>. <NUM_1>, Shanti Apartments, near SBI ATM
log:    INFO app.agent.orchestrator customer reply awb=DLV6B25A01 text='Call me on <PHONE_1> or <PHONE_2>, email <EMAIL_1>, <NUM_1> Shanti Apts'
```

Input was "Kavya here, call 9876543210. Flat 302, Shanti Apartments, near SBI ATM" and "Call me on
9876543210 or +91 98765 43210, email kavya.s@gmail.com, Flat 302 Shanti Apts". Tests:
[tests/test_guards_language.py](../tests/test_guards_language.py), and
`test_no_raw_pii_reaches_any_provider` in [tests/test_llm_chain.py](../tests/test_llm_chain.py).
