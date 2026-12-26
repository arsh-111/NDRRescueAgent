# Understanding and demoing the NDR Rescue Agent

Two parts. **Part 1** is how to understand the project well enough to answer any question about it. **Part 2**
is a timed demo script: what to click, what to type, and what to say.

Live app: https://ndr-rescue-agent.onrender.com (console at `/console`, no token needed on this deployment).

---

# Part 1: Understanding the project

## The problem in four sentences

Dellivery delivers cash-on-delivery (COD) orders for D2C brands. About 18% fail on the first attempt: the
customer wasn't reachable, the address was incomplete, there was no cash, or they refused the parcel (an
"NDR"). Each failure that ends in a return to the brand (RTO) costs the brand ₹150–200. Today ops staff phone
customers one by one. This agent does that job over chat, in the customer's language, and writes the result
back to the TMS without ever doing it twice.

## The pipeline

```
TMS (NDR events) ──► orchestrator ──► customer chat (en / Hinglish / Hindi / Tamil)
       ▲                  │                    │
       │                  ▼                    ▼
       └──── outbox (one verified write) ◄── outcome confirmed ──► ops console (live, takeover)
```

1. **Ingest.** A poller (and a webhook) reads new NDRs from the TMS. The graders use the eval hook instead:
   they post an AWB and their own TMS key.
2. **Converse.** A state machine decides what to ask. Rules read the customer's message; a free-tier LLM is
   asked only when the rules are unsure, and it only sees masked text.
3. **Confirm.** The agent reads the outcome back ("Thu 24 Dec, evening. Correct?") and waits for an explicit yes.
4. **Write back.** The outcome goes into an outbox and is written to the TMS once, verified afterwards.
5. **Watch.** Ops see every conversation and its shipment timeline live, and can take over.

## The four ideas that carry the design

| Idea | Why | Where |
|---|---|---|
| **The state machine decides, the LLM only reads.** Replies are templates. | The agent can't invent a date, a policy or a refund. Its behaviour is testable and costs almost nothing. | [orchestrator.py](../app/agent/orchestrator.py), [nlu.py](../app/agent/nlu.py), [responder.py](../app/agent/responder.py) |
| **Outbox + idempotency key + verify after write.** | The test TMS sometimes loses the response to a write that succeeded. Retrying blindly would book twice. | [outbox.py](../app/writeback/outbox.py) |
| **Everything is per tenant (TMS API key).** | Graders bring their own keys; one tenant must never see another's data or share its rate limit. | [client.py](../app/tms/client.py), [tenancy.py](../app/tms/tenancy.py) |
| **Guards in code, not just in the prompt.** | STOP, no promises of refunds or discounts, PII masking: these are graded and must hold every time. | [guards.py](../app/agent/guards.py) |

## Reading order (about an hour)

Read in this order; each step builds on the one before.

1. [README.md](../README.md): what is built and where. The requirement table maps each brief item to code.
2. [docs/discovery.md](discovery.md): the problem, the metrics and what is out of scope.
3. [app/agent/flows.py](../app/agent/flows.py): one flow per NDR reason, with the slots it needs and the
   outcomes it allows. Short and the best map of the agent's behaviour.
4. [app/agent/orchestrator.py](../app/agent/orchestrator.py): `start()` (greeting), `handle()` (one customer
   message: STOP, abuse, NLU, `_step`), `_step()` (collect → confirm → done), `tick()` (reminder, voice call,
   hand-off).
5. [app/agent/nlu.py](../app/agent/nlu.py): how "kal shaam", "நாளை மாலை" or "8 am" become a date and a slot.
6. [app/writeback/outbox.py](../app/writeback/outbox.py) with [ARCHITECTURE.md](../ARCHITECTURE.md),
   section 7 (write-back): the most heavily graded part.
7. [app/eval_hooks/routes.py](../app/eval_hooks/routes.py): the exact contract the graders call.
8. [docs/tms-api.md](tms-api.md): what the real TMS does, found by probing.
9. [docs/decisions.md](decisions.md): every choice with its alternatives.
10. Tests as a spec: [tests/test_outbox_chaos.py](../tests/test_outbox_chaos.py) (lost responses, 500s, 429s,
    restarts) and [tests/test_conversations.py](../tests/test_conversations.py) (real conversations in four
    languages).

## Where the brief's requirements live

| Brief | What to show | Proof |
|---|---|---|
| M1 discovery | Metrics, scope, open questions | [discovery.md](discovery.md) |
| M2 TMS integration | Rate limit 27/min per key, retries with jitter, pagination, idempotent writes | `tests/test_tms_client.py`, `tests/test_ratelimit.py`, live suite (`LIVE_TMS=1`) |
| M3 conversation agent | Multi-turn slot filling, read-back, 4 languages, abuse, off-topic | `tests/test_conversations.py`, demo Part 2 |
| M4 write-back + timeline | One change per outcome, even when responses are lost | `tests/test_outbox_chaos.py`, console timeline |
| M5 ops console | Live list, filters, takeover, metrics | demo Part 2 |
| M6 safety | STOP, promise guard, PII masking in prompts and logs | `tests/test_guards_language.py`, [ARCHITECTURE.md](../ARCHITECTURE.md) section 9 |
| G1 eval | 300/300 on the labelled set, ₹0 per rescued shipment on free tiers | [eval/report.md](../eval/report.md), `make eval` |
| G2 brand config | Tone, languages, allowed actions per brand | [brands.yaml](../app/brands/brands.yaml) |
| Bonus | Pincode serviceability, native scripts, voice call (built; live call needs a paid Twilio account) | `tests/test_voice.py` |

## Numbers worth remembering

- **225 tests pass** locally, plus **20 live tests** against the real sandbox TMS (`LIVE_TMS=1`).
- **Eval: 300/300** final outcomes correct, mean **1.9 customer turns** to resolve.
- **₹0 LLM cost per rescued shipment**: the rules resolve the labelled set alone; the LLM chain (Groq →
  OpenRouter → Gemini) is free tier and only used when the rules are unsure.
- **27 requests/min** per TMS key (the TMS allows 30), shared by retries and verification reads.

## Known gaps (say them before you're asked)

- **Voice:** built, tested with Twilio mocked, but a Twilio trial account refuses the live call. Upgrading the
  account needs no code change.
- **Hindi address read-back** can repeat "near" ("पास में SBI ATM के पास") when the customer already wrote
  "पास में". Cosmetic.
- **Midnight "kal":** at 00:20, "kal" is read as the next calendar day, which may not be what the customer meant.
  The role-play in [walkthrough.md](walkthrough.md) is built on this.
- **The chat is a web page**, not WhatsApp. The brief allows that; the channel is one module to swap.

---

# Part 2: Demo script (about 15 minutes)

## Before the call (10 minutes)

1. Wake the free-tier instance (the first request after idling takes up to a minute):
   open https://ndr-rescue-agent.onrender.com/healthz. Expect `{"status":"ok","llm":["groq"]}`.
2. Fill the console with fresh conversations:

   ```bash
   .venv/Scripts/python.exe scripts/demo_seed.py      # Windows; python scripts/demo_seed.py elsewhere
   ```

   It creates nine failed deliveries in a fake TMS, plays seven through the agent (English reschedule,
   Hinglish prepaid switch, Hindi address fix, Tamil reschedule, "not ordered" return, STOP, refund ask),
   leaves two open, and prints a chat link for each plus everything the TMS received. Keep that output open.
3. Open three tabs:
   - the console: https://ndr-rescue-agent.onrender.com/console
   - the chat link printed for **LIVE1** (Wakefit, English, formal tone)
   - the chat link printed for **LIVE2** (Sugar Cosmetics, Hinglish)
4. Have [eval/report.md](../eval/report.md) and a terminal in the repo ready.

## 1. The problem (1 minute)

> "18% of COD orders fail on the first try. Each one that goes back to the brand costs ₹150–200, and today
> people phone customers one by one. This agent picks up the failure from the TMS, chats with the customer in
> their language, gets a clear outcome, and writes it back to the TMS idempotently. Ops watch it all live and
> can step in."

## 2. A customer's view: messy, multi-turn (3 minutes)

Switch to the **LIVE1** chat tab. Type each line and pause on the reply.

| Type | What happens | Say |
|---|---|---|
| `can you come at 8 am?` | "We can't deliver at 8 am. Our earliest window is morning (9am-12pm)", then reads back the nearest morning slot and asks yes/no | "It understood a clock time, knows the courier windows, and didn't pretend 8 am was possible." |
| `no, day after tomorrow afternoon` | Drops its suggestion and reads back the new date, afternoon (12-4pm), yes/no | "Nothing is written yet. It always reads back first, and the customer can change their mind." |
| tap **yes** | "This is confirmed…" (formal tone) | "Only now does it write to the TMS, and only once." |

Point out the greeting: Wakefit is set to a formal tone in [brands.yaml](../app/brands/brands.yaml), so it
says "Dear Kavya". That's G2 brand config.

## 3. The ops console (4 minutes)

Switch to the console tab.

1. **The live list.** Point at the status tabs and counts, then filter by **language** (Tamil) and **reason**
   (address issue). "Every conversation from the seed script and the one I just had are here, live, with no
   refresh."
2. **Open the Hindi address case (…HI).** Conversation on the left, shipment timeline on the right:
   `ndr_received → message_in → outcome_proposed → outcome_confirmed → writeback_attempted →
   writeback_verified`. "Every step is logged. *Verified* means we re-read the shipment from the TMS to check
   the change landed. That's how we survive the TMS losing a response."
3. **Open the STOP case (…ST).** One confirmation in Hinglish, then nothing. The timeline shows `opt_out` and a
   TMS opt-out call, and no delivery outcome. "STOP works in any language and script, and nothing goes out
   after it, not even the reminder."
4. **Open the refund case (…RF).** "Customers ask for discounts. The agent never promises money. This is
   enforced in code on every outgoing message, in all four languages, not just in the prompt. It offers the
   brand's support contact instead."
5. **Takeover.** Open **LIVE2**, press **Take over**, type a message as ops (e.g. `Hi Kavya, I'm Ritu from
   Dellivery. When can we come?`) and send. Switch to the LIVE2 chat tab: the message arrived on the same
   channel. Reply as the customer; the agent stays silent. Press **Hand back to agent**. "The human always
   wins, instantly."
6. **Metrics strip.** Contacted, responded, resolved, rescued %, median time to resolve, opt-out rate, takeover
   rate, LLM ₹ per rescued shipment. "Definitions are in the discovery doc, and the console uses the same ones."

## 4. Reliable, idempotent write-back (3 minutes)

> "The hardest graded part: the test TMS sometimes loses the response to a write that succeeded. A naive retry
> books the slot twice, or marks RTO on a shipment we just rescued."

Show the "What the TMS received" block from the seed output: one line per resolved shipment, nothing for the
open chats or for STOP (only the opt-out). Then run the chaos tests:

```bash
.venv/Scripts/python.exe -m pytest tests/test_outbox_chaos.py -q
```

> "These simulate lost responses, 500s, 429 storms, duplicate confirmations and a restart in the middle of a
> write. Every one ends with a single change in the TMS. Each outcome has a deterministic idempotency key,
> we read the shipment before writing, send the key as a header, and after a lost response we re-read instead
> of retrying blindly. An RTO can never overwrite a reschedule."

## 5. Accuracy and cost (1 minute)

Open [eval/report.md](../eval/report.md).

> "300 labelled conversations replayed through the real agent: 300 correct, about two customer turns each,
> broken down by language and reason. LLM cost per rescued shipment is ₹0: rules handle these, and the LLM
> fallback runs on free tiers with masked input."

## 6. Close (1 minute)

> "What's not done: real WhatsApp delivery, and the live voice call, which is built and tested but needs a
> paid Twilio account. For week one I'd watch rescued %, wrong-outcome complaints, takeover rate and opt-outs,
> with the thresholds in the walkthrough doc."

Then take questions; the role-play and trade-offs are in [walkthrough.md](walkthrough.md).

## Likely questions

| Question | Answer |
|---|---|
| Why not let the LLM run the conversation? | It would decide when to write to the TMS and could invent dates or refunds. Here it only fills fields; the state machine decides and templates speak. It's testable and nearly free. |
| What if the TMS is down? | Writes stay in the outbox and are retried with backoff; a restart resumes them. The customer's confirmation isn't lost. |
| How do you stop double bookings? | Deterministic idempotency key with a unique constraint, read before write, the key sent as a header, and re-read after a lost response. See `tests/test_outbox_chaos.py`. |
| What if two graders use different TMS keys at once? | Clients, rate limiters and caches are per key; keys are stored and logged only as hashes. |
| Is customer data sent to the LLM? | Only masked: names, phones, emails and house numbers become placeholders like `<NAME_1>` before any call, and the log filter masks the same. |
| What if the customer goes silent? | One reminder, then (where configured) one phone call, then the desk. Silence never triggers an automatic return. |
| Can you add a language? | Templates in [responder.py](../app/agent/responder.py), words in [nlu.py](../app/agent/nlu.py) and [language.py](../app/agent/language.py), and enable it per brand. |

## If something goes wrong live

- **Console shows nothing:** the instance was asleep. Reload after `/healthz` answers, or rerun the seed script.
- **A chat link gives "not found" after a redeploy:** the fake TMS lives in memory and is reset on restart.
  Rerun the seed script for fresh links.
- **The agent misreads something live:** say so. Show what it proposed in the timeline (turn on "Show every
  event and raw data" to see each event's details; the per-message NLU JSON is in
  `GET /api/console/conversations/<id>`) and explain that the read-back step exists exactly so a misread is caught
  before anything is written.
