# Decisions (ADR log)

Short entries: decision, alternatives, why.

## 2026-12-21: Build the TMS client against a transcript-derived schema while the sandbox is down
- **Decision:** all wire details (paths, fields, headers, pagination, "is this write applied?" checks) live in `app/tms/schema.py`, each marked UNVERIFIED. The client, outbox and FakeTMS only use that module, so reconciling with the real API is a one-file change.
- **Alternatives:** wait for the sandbox (blocks M2); spread guesses through the client (expensive to undo).
- **Why:** the sandbox host is NXDOMAIN; the user chose to proceed.

## 2026-12-21: Call tools via `python -m`
- **Decision:** the Makefile runs `uv run python -m pytest|ruff|alembic|uvicorn|mypy`.
- **Why:** on the dev machine, Windows Application Control blocks the venv `.exe` shims and mypyc-compiled DLLs. `python -m` works everywhere; mypy is pinned `<1.18` and built from source (no `librt` dependency).

## 2026-12-21: STOP calls the TMS opt-out endpoint
- **Decision:** on STOP, enqueue an `opt_out` outbox write; never any delivery outcome.
- **Alternatives:** CLAUDE.md's original "write nothing to the TMS".
- **Why:** the kick-off call (Karan): "If someone says STOP, we call the opt-out endpoint." Legal wants it recorded system-wide.

## 2026-12-21: Silence after the reminder → hand to ops, not RTO
- **Why:** Ritu: "One reminder. Then it comes to my team." Gold label: "one reminder, then hand to ops".

## 2026-12-21: FakeTMS is an `httpx.MockTransport`, not a socket server
- **Why:** in-process, deterministic fault injection with no ports or threads; it exercises the real client code down to the transport.

## 2026-12-21: Outbox keeps the API key in memory, not in the DB
- **Decision:** outbox rows hold `tenant_fp` only; the worker looks up the key in an in-memory registry filled when a tenant is first seen (env key at startup, eval key on each request).
- **Trade-off:** after a restart, rows for an eval tenant wait until that tenant calls again. Avoids storing third-party secrets at rest.

## 2026-12-21: Small, cheap model for NLU, rules as the floor
- **Decision:** rule-based NLU always runs and owns safety flags; optional Claude Haiku 5.5 (`claude-haiku-5-5`, $0.10/$0.50 per MTok, effort `low`) overlays slots on the PII-masked text.
- **Why:** CLAUDE.md asks for a small, cheap model; the eval must run without a key; rules hit 232/233 on the labelled first turns.

## 2026-12-21: `sk_fake_` keys route to an in-process FakeTMS when `FAKE_TMS_ENABLED`
- **Why:** one deployment serves graders (real TMS URL, their keys) and our remote conversation tests (fake keys) at the same time.

## 2026-12-21: Sunday request → propose Monday in the confirmation
- **Why:** keeps turn count (no extra question) and the customer still confirms explicitly. Too-far dates (>3 days) are re-asked.

## 2026-12-21: Change of mind after a write = new idempotency episode (`<ndr_id>#r<n>`)
- **Why:** the outbox key must differ for a genuinely new instruction; read-before-write still skips it if the TMS already shows it. RTO over an applied reschedule is blocked and handed to ops.
- **Risk (UNVERIFIED #24):** assumes a second reschedule replaces the first in the TMS rather than adding a booking.

## 2026-12-21: Address flow writes the address only (no slot question)
- **Why:** labelled data resolves address issues in one confirmation; the courier re-attempts on the next run.

## 2026-12-21: Opt-out stored as `sha256(tenant|phone)`
- **Why:** blocks every shipment to that number without storing the number in another table.

## 2026-12-21 (session 3b, after probing the real sandbox)

- **Verify-after-write uses a tag in the TMS timeline.** We put `ndr-agent:<12 hex of the idempotency key>` in the reattempt `note` and the RTO `reason`; the TMS echoes them into the shipment timeline, so after a lost response we can tell OUR write landed even if someone else changed the state. State comparison stays as the fallback (address, prepaid and opt-out carry no free-text field). *Alternative:* timestamps (clock skew), or state only (can't tell our write from another).
- **Our outbox is the only RTO-over-reattempt guard.** The sandbox accepts RTO over a scheduled reattempt and a reattempt after RTO. Conflicts are keyed on `status`, not `next_attempt` (which survives an RTO).
- **Address writes always send `city`**: the TMS silently keeps the old city otherwise. The city comes from the pincode prefix when we know it, else from the NDR.
- **Address flow writes the address only**, as before. Probing showed the NDR stays `open` after an address write and no reattempt is scheduled; the courier's next run picks it up. If ops want a slot too, it's one more turn (open question for Dellivery).
- **Poller walks the feed backwards from the last page**, because the default feed is open-only and pages shift as NDRs close. Dedupe is on `ndr_id`, shared by poller, webhook and eval hooks. No stored checkpoint.
- **Webhook = trigger only.** We take the AWB and re-read the NDR with our own key; the payload is unobserved and the URL is not secret.
- **Flows for every reason code:** COD → prepaid switch or later slot; refused → re-attempt, prepaid (brand permitting) or RTO; "not ordered" (courier remark) → light check, RTO if they insist, reattempt if a family member ordered. Unknown codes still hand off.
- **`no_promise` reply = decline + offer a re-attempt or a return**, and nothing else that turn (the reply is itself the question). **Abuse close offers the ops contact** (`OPS_CONTACT`, overridable per brand).
- **STOP also matches explicit "stop messaging me" phrases** in all four languages (gold CONV242 "stop bhejna band karo"). Bare "stop …" is still not an opt-out ("stop wasting my time" is abuse).
- **Reminder:** one reminder after `REMINDER_AFTER_MINUTES` of silence; if the customer is still silent one window after our last message, `needs_human`. Never a second reminder, never an outcome write.
- **Risk to decide:** `POST /v1/sandbox/ndr` gives every created NDR the same phone number. Our opt-out is per phone per tenant (as asked), so after one STOP every later sandbox NDR on that key starts silent (`[]` greeting). If graders reuse one key across tests, a STOP test would silence later tests.
