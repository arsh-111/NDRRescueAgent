# Walkthrough prep

There are three things the walkthrough asks about: a role-play explaining a wrong reschedule to Ritu (Head of
Last-Mile Ops), my scoping trade-offs, and what I'd measure in week 1. Every claim here points to code or docs
in this repo.

---

## 1. Role-play: explaining a wrong reschedule to Ritu

### The scenario I'd use

A customer in Lucknow, on a `CUSTOMER_NOT_REACHABLE` NDR, writes at **00:20 on Tuesday**: *"kal shaam ko bhej
do"*. To them "kal" means Tuesday evening, because they haven't slept yet. Our parser counts from the calendar
date in Asia/Kolkata, so "kal" becomes **Wednesday** evening
([app/agent/nlu.py](../app/agent/nlu.py), `DAY_OFFSETS`). The agent reads back "Wed 24 Dec, evening" and the
customer replies "haan". The outbox books it, and the courier skips Tuesday. The customer complains to the
brand, and the brand escalates to Ritu.

Other ways the same thing can happen, all real in this code:

| Cause | Where |
|---|---|
| "kal" means both yesterday and tomorrow. We skip it only when the clause has a past-tense hint ("tha") | `nlu.py`, `PAST_HINT` |
| A Sunday request is moved to Monday inside the confirmation, not asked about | [docs/decisions.md](decisions.md), "Sunday request → propose Monday" |
| A same-day slot needs 2 h lead time. The courier cut-off is unknown (open question Q3) | [app/agent/validators.py](../app/agent/validators.py), `MIN_LEAD_HOURS` |
| The customer changes their mind after a write. A second reschedule replaces the first in the TMS (verified, #24), but the courier app may already have the old run | [docs/tms-api.md](tms-api.md) |

### How I'd run the conversation

Order: own it, give the facts, fix this shipment, fix the cause, say what I'm measuring. No jargon and no
blaming the customer.

1. **Own it, in one sentence.**
   *"We booked AWB … for Wednesday evening. The customer meant Tuesday. That's on us, not the customer or the
   courier."*
2. **Show the facts from the timeline**, not from memory. The console shows the shipment timeline next to the
   chat:
   - `message_in` "kal shaam ko bhej do" at 00:20 IST
   - `outcome_proposed` with the date we read back
   - the customer's "haan", then `outcome_confirmed`
   - `writeback_attempted` and `writeback_verified`, and in the TMS timeline the `REATTEMPT_SCHEDULED` event
     tagged `ndr-agent:<hash>`, which proves it was our write and that it landed exactly once.

   *"The read-back was supposed to catch this. It didn't, because we wrote the date as 'Wed 24 Dec' and the
   customer saw 'Wednesday', not the date."*
3. **Fix this shipment first.**
   - Ops takes over the conversation (the agent goes silent at once) and confirms the slot the customer wants.
   - The new reschedule goes through the outbox as a **new episode** (`<ndr_id>#r1`), so it isn't deduplicated
     away, and read-before-write still stops a double booking.
   - An accidental RTO can't happen: the outbox refuses RTO over an applied re-attempt and hands it to ops. The
     TMS itself doesn't block that (see [docs/tms-api.md](tms-api.md)).
4. **Fix the cause, for everyone.**
   - Between 00:00 and 05:00 IST, treat "kal" or "tomorrow" as ambiguous and ask: *"Aaj Tuesday shaam, ya kal
     Wednesday?"* This costs one turn, only at night.
   - Read back with **day name, date and relative word**: "**kal**, Wed 24 Dec, shaam 4–8". The customer is
     confirming the word they used.
   - Add the 00:20 case as a regression test, and put night-time messages into the eval set.
5. **Size it honestly.**
   *"I've pulled every reschedule booked from a message sent between 00:00 and 05:00 since launch: N of them.
   I'll have the desk call those customers today."* Run that query before the meeting, don't guess the number.
6. **What I won't promise.** No compensation. That's the brand's call, and the agent is built never to promise
   it. Ritu can offer it through the brand.

### Questions she's likely to ask

- **"Why did the bot decide the date and not a person?"** The bot didn't decide. It proposed, the customer
  confirmed, then we wrote. The LLM never picks dates: dates come from deterministic code, and the LLM only
  extracts.
- **"Could it have booked twice?"** No. There's one outbox row per idempotency key, plus the TMS
  `Idempotency-Key`, plus a re-read after any lost response. Tested in
  [tests/test_outbox_chaos.py](../tests/test_outbox_chaos.py).
- **"How do I find these myself?"** In the console, filter by reason or status and open the timeline. The
  night-time check becomes a saved metric (see §3).
- **"Should we turn it off?"** Only if wrong outcomes go over the kill threshold in §3. A known, fixed
  misparse isn't that.

---

## 2. Scoping trade-offs

| Chose | Over | Why | Cost I accept |
|---|---|---|---|
| **A state machine owns the flow; the LLM only extracts slots** | An LLM agent with tools | It can't invent slots, dates or policies, and it can't write to the TMS on its own. It can be audited | Less flexible with odd phrasing. Mitigated by the LLM fallback when the rules are unsure |
| **Rules first, free-tier LLM only when unsure** | An LLM on every turn | ~99% of eval turns need no LLM, the cost is ₹0, and less customer text reaches third parties ([eval/report.md](../eval/report.md)) | Rules overfit templated data. 100% on the labelled set isn't proof (discovery risk 5) |
| **Template replies** | LLM-written replies | The promise guard has nothing generated to slip past. Wording is consistent in 4 languages and scripts | Sounds a bit robotic |
| **Web chat** | WhatsApp, SMS or Twilio | Ships in 5 days with no WABA approval, and the brief allows it | Production needs approved WhatsApp templates and the 24 h window (Q14) |
| **Silence → one reminder → desk** | Auto-RTO on silence | Ritu: "Then it comes to my team." Auto-RTO destroys rescues | Desk load. Shows up in the takeover rate |
| **Address flow writes the address only** | Address + a new slot | The labelled data resolves in one confirmation, and the courier re-attempts on the next run | The customer can't pick a slot. One extra turn if ops want one |
| **Outbox + verify-after-write in our own DB** | Trusting TMS idempotency alone | The test TMS loses responses, and it doesn't block RTO over a re-attempt | More code to read |
| **Opt-out per phone across the tenant** (`OPT_OUT_SCOPE=phone`) | Per shipment | Legal: "must not be messaged again" | On sandbox keys every NDR has the same phone, so one STOP silences later test NDRs. Can be switched |
| **API key kept in memory only** | Storing tenant keys in the DB | No third-party secrets at rest | After a restart, outbox rows for an eval tenant wait until that tenant calls again |
| **Single process, asyncio workers, Postgres** | Celery or Redis | Boring and enough for 30 req/min per key | Scaling out needs a leader for the poller and reminders |
| **Polling as the main ingest; webhook only as a trigger** | Webhook-driven | Webhook payload not observed and the URL isn't secret | Up to `POLL_INTERVAL_S` of delay |
| **Out of scope:** prepaid NDRs, payment collection, extra languages, multi-item | | Focus on the four outcomes the brief scores | None for the graded flows. Voice is built and tested with Twilio mocked; the live call needs an upgraded Twilio account |
| **Brand config: prepaid on/off and support contact only** | Full tone, languages and slot windows | Time went into write-back correctness, which is worth more points | G2 is partial |

**If I had one more day:** night-time "kal" disambiguation (§1), brand YAML with tone and slot windows, and
hand-written hard cases in the eval set.

---

## 3. Week 1 of a real rollout

### Setup

- **Cohort:** 1–2 pilot brands, COD only. Hold out a **random 20% of NDRs** that stay on today's manual calling,
  so we can compare RTO between the two groups instead of against last month.
- **Day 0–1:** the desk watches every conversation live in the console and takes over whenever anything looks
  off. A real shadow mode (ops approve each write before it goes out) isn't built. It would be a flag on the
  outbox worker, and I'd add it before a production rollout.
- **Daily review** with Fatima's desk: 30 random conversations plus every takeover and every complaint.

### What I'd measure

Definitions match [docs/discovery.md](discovery.md) and the console's `/api/console/metrics`.

**Outcome (the reason we're here):**

| Metric | Week-1 read |
|---|---|
| RTO rate, agent cohort vs holdout | The direction matters in week 1. Target is 31% → < 24% |
| Rescued % (re-attempt + address + prepaid ÷ contacted) | Trend by reason and language |
| Re-attempt success (delivered on the scheduled re-attempt) | Needs the TMS delivery status (Q2). A rescue that fails again isn't a rescue |

**Funnel:**

| Metric | Why |
|---|---|
| Time from NDR to first message (goal 30 min) | Rate limit and backlog risk (discovery risk 4) |
| Contacted → responded → resolved, by language | Shows a weak language straight away |
| Median time to resolve | Target < 2 h |
| Turns to resolution | Rising turns means we ask for things we already have |

**Quality and safety (each has a kill threshold):**

| Metric | Threshold |
|---|---|
| **Wrong outcome rate**: daily audit sample where the TMS write ≠ what the customer meant (the §1 case) | > 2% → pause the outbox worker and let ops resolve by takeover |
| Duplicate or conflicting TMS writes | Must be **0**. Any one → pause writes |
| `writeback_failed` and lost-response counts | Watch the TMS. Not a fault of ours, but it delays rescues |
| Promise-guard hits (blocked outgoing text) | Should be ~0, since replies are templates. Any hit means a template bug |
| Raw PII in logs or prompts (a daily log scan, to add; the masker is unit-tested today) | Must be **0** |
| Opt-out rate | Spikes mean the opening message feels like spam |
| Takeover rate and **reason** | Tells us which flow to fix next |
| Complaints from customers and brands | Read each one |

**Cost:**

| Metric | Threshold |
|---|---|
| ₹ LLM cost per rescued shipment | ≤ ₹10 (Ritu's finance line). Currently ₹0 on free tiers |
| Share of turns that needed the LLM, and fallbacks to rules | Shows where the rules are weak |
| Desk hours per rescued shipment vs today | The ops-efficiency story for Ritu |

**End-of-week decision:** expand to more brands if RTO in the agent cohort is below the holdout, the wrong-outcome
rate is ≤ 2%, and duplicate writes and PII leaks are both 0. Otherwise fix the top takeover reason and run
another week.
