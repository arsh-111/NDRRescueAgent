# Discovery: Dellivery NDR rescue pilot (M1)

## Users

- **COD customer** whose first delivery failed. Replies on chat in English, Hinglish (Roman script, north India), Hindi in Devanagari (older customers, UP/Bihar) or Tamil (Tamil Nadu). Some are angry or abusive.
- **NDR desk agent** (40 people, Gurugram; lead: Fatima). Today they call customers from a spreadsheet. In the pilot they watch the console, take over conversations and handle the no-reply hand-offs.
- **Head of Last-Mile Ops** (Ritu). Owns the RTO number, wants a rescue count and ₹ cost per rescued shipment, and needs a finance story if that cost goes above ₹10.
- **TMS team** (Karan). Owns the sandbox; couriers are penalised for double-booked re-attempts.
- **Brands** (10 in the seed data). Pay ₹150–200 per RTO and object to any promise made in their name.

## Today's process

Courier marks an NDR → it lands in the TMS → the desk exports a spreadsheet and phones customers. They reach about 35% of them, often after the shipment is already marked RTO. There's no chat channel, no language routing and no structured write-back that the courier app sees on its next run.

## Pilot flow

TMS NDR feed (poll, 50/page; webhook only as a hint) → one conversation per NDR episode within 30 min → agent resolves one of: **re-attempt** (today to +3 days, no Sundays, morning/afternoon/evening), **address update** (house no + landmark + serviceable 6-digit pincode), **prepaid switch** (the TMS sends the link), **RTO** → explicit customer confirmation → idempotent TMS write → console. If there's no reply: one reminder, then hand to the desk.

## Success metrics (exact definitions; the console and eval use these)

Population: pilot-brand COD shipments with ≥1 NDR whose NDR event was ingested during the pilot window.

| Metric | Definition | Target |
|---|---|---|
| **RTO rate** | shipments in the population that ended in RTO ÷ shipments in the population. *Assumes the 31% baseline uses the same denominator; to confirm (Q1).* | 31% → < 24% |
| **Re-attempt success** | re-attempts scheduled by the agent that were delivered on that re-attempt ÷ re-attempts scheduled by the agent. Needs a delivery status from the TMS (Q2). | > 70% |
| **Contacted** | conversations with ≥1 outbound message delivered | — |
| **Responded** | contacted conversations with ≥1 inbound customer message | — |
| **Resolved** | conversations with an outcome confirmed by the customer and verified in the TMS | — |
| **Rescued %** | (re-attempt scheduled + address updated + prepaid switch) ÷ contacted | track |
| **Time to resolve** | `outcome_confirmed_at − ndr.attempted_at` (the clock starts when the NDR happened, not when we ingested it). Median over resolved conversations. Also reported: `first_contact_at − attempted_at` for the 30-min goal. | median < 2 h |
| **Opt-out rate** | opt-outs ÷ contacted | track |
| **Takeover rate** | conversations with ≥1 ops takeover ÷ contacted | track |
| **₹ per rescued shipment** | total LLM cost (₹, all calls incl. failed/unresolved conversations) ÷ rescued shipments | ≤ ₹10 |

## Scope

Web chat (WhatsApp-style) in 4 languages, with language re-detected every turn · 5 TMS reason codes (+ "not ordered" from the courier remark) and an "other" fallback · re-attempt, address update with pincode check, prepaid switch, RTO, written back idempotently with verification · STOP via the TMS opt-out endpoint, respected across conversations · abuse/off-topic/discount-ask handling · one reminder → desk · ops console with live list, filters, timeline, takeover and metrics · PII masked in LLM prompts and logs · eval harness over the 300 labelled conversations · per-brand config.

## Out of scope (pilot)

Real WhatsApp/SMS delivery and templates · voice calls · prepaid NDRs · payment collection (the TMS sends the link) · courier-side app changes · refunds/discounts/compensation of any kind · languages beyond the four · auto-RTO on silence (silence goes to the desk) · multi-item partial deliveries (seed data is always 1 item).

## Risks

1. **The TMS sandbox host was down** at kick-off (NXDOMAIN). Resolved: the new host was probed on 2026-12-21 and the client reconciled (`docs/tms-api.md`).
2. **Double-booked re-attempts** from lost responses and retries → outbox + `Idempotency-Key` + read-before/verify-after write.
3. **PII to third-party LLM.** The new address arrives inside the customer's message, so it's masked before the LLM call and rehydrated in our code.
4. **Rate limit of 30/min per key** shared by polling, reads, writes and verification. At a burst of 2,000 NDRs, ingestion alone is 40 pages, so a backlog drains slowly and the 30-min SLA can slip. Prioritise the oldest open NDRs.
5. **Eval set is templated.** High accuracy there says little about real text; keep a held-out split and add hand-written hard cases.
6. **Language prior is wrong** for some customers (CRM says `hi` for a Tamil name in Mumbai; Hinglish is never tagged).
7. **No-Sunday and "today" slots** interact with time zones (Asia/Kolkata) and the courier's run cut-off (unknown).
8. **Free-tier LLMs may train on prompts.** Gemini's unpaid tier says Google may use submitted content to improve its products, human reviewers may read it, and "do not submit sensitive, confidential, or personal information". Groq and OpenRouter free models have their own terms. Mitigation: the rules answer most turns, only masked text reaches any provider, Gemini is last in the chain, and `LLM_CHAIN` can drop it. A paid tier or DPA is needed before production.

## Open questions for Dellivery

1. **RTO-rate baseline:** is the 31% RTO ÷ NDR shipments, or RTO ÷ all COD shipments? What window, and which pilot brands?
2. **Re-attempt success:** does the TMS expose delivery status after a re-attempt, or do we get a feed back?
3. **"Today" slots:** what's the courier cut-off for a same-day re-attempt? Can an evening slot be booked at 6 pm?
4. **Holidays:** besides Sundays, are public holidays or brand-specific blackout days excluded?
5. **Address update:** does a new pincode in a different city or hub count as an address update or a reroute? Who pays?
6. **Not ordered:** after RTO, should we tell the brand (possible fraud or wrong-number pattern)?
7. **Refused at door:** may we ask why, and offer a re-attempt, or must we accept RTO at once? Which brands allow a prepaid switch?
8. **No reply:** how long until the reminder, and how long after it before the desk takes over? Does the desk ever mark RTO itself?
9. **Opt-out scope:** is it per phone across all brands, or per brand? Is it permanent?
10. **Abuse:** should abusive conversations go to the desk or close? The gold label says "offer ops contact": which contact, per brand?
11. **Legal:** are locality and street names "addresses" for the no-third-party-AI rule, or only house numbers? Is an LLM provider under a DPA (zero retention) acceptable?
12. **Cost:** is ₹10 per rescued shipment a hard ceiling, and should it include infrastructure, or only LLM spend?
13. **TMS:** when is the sandbox back, and is there a staging URL? What does a duplicate `Idempotency-Key` return? Is a slot-availability endpoint available?
14. **Channel:** in production this becomes WhatsApp, which needs pre-approved templates for the first message and the reminder (24-hour window). Who owns the WABA?
