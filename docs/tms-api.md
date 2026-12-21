# Dellivery TMS sandbox API: what it ACTUALLY does

**Status: VERIFIED** by probing `https://d2fx6o52qv8n2b.cloudfront.net` with a real sandbox key on 2026-12-21
(about 100 paced calls; raw log kept out of the repo). The old host `d1koyi9gmfyw6w.cloudfront.net` is dead.
The wire format lives only in [app/tms/schema.py](../app/tms/schema.py), and [app/tms/fake.py](../app/tms/fake.py) mirrors it.
Phone numbers below are masked; all data is synthetic sandbox data.

## Summary

| Topic | Behaviour |
|---|---|
| Auth | `Authorization: Bearer <key>`. Missing or bad key → `401 {"error":{"code":"UNAUTHORIZED","message":"Missing or invalid API key"}}` |
| Tenants | `POST /v1/sandbox/tenants {"name"}` → `201 {"tenant_id","api_key","ndr_events":2000}`. Each key gets its own copy of the 2,000 seeded events, with its own AWB/NDR-id prefix (`DLV6B25…`, `NDR6B25…`) and fresh attempt times |
| Rate limit | 30 requests/min per key. Over it → `429 {"error":{"code":"RATE_LIMITED"}}` with `Retry-After: 7` (integer seconds) |
| Flakiness | Random `500 {"error":{"code":"INTERNAL","message":"Upstream timeout"}}` on reads and writes, about 1 call in 15. Retry reads; writes go through the outbox |
| Error shape | Always `{"error":{"code","message"}}` |
| Pagination | `GET /v1/ndr?page=N&per_page=50` → `{"data":[…],"page","per_page","total","next_page"}`. `next_page` is `null` on the last page; past the end you get `data: []`. `per_page` is capped at 50 |
| Feed scope | With no `status`, the feed lists **open** NDRs only (same as `status=open`). An NDR becomes `closed` when its shipment is `REATTEMPT_SCHEDULED` or `RTO_CONFIRMED`; address, payment-mode and opt-out writes leave it open. Closed NDRs drop out of the feed, so **page offsets shift**; new NDRs are appended at the end |
| `?awb=` | `GET /v1/ndr?awb=X` returns that AWB's NDRs, open or closed, and each item carries `"status":"open"\|"closed"` (feed items don't) |
| Idempotency-Key | Honoured on writes. Same key again → `200` with the **original** response and no new timeline event, **even if the body differs**. There is no replay header. Without a key, an identical write is applied again (duplicate timeline event) |
| Re-attempt twice (#24) | A second reattempt with a different key **replaces** `next_attempt`; the timeline keeps both events |
| Reattempt validation | `date` in today..today+3 (IST), else `422 BAD_DATE "date must be between 2026-12-21 and 2026-12-24"`. Bad slot → `422 BAD_SLOT`. Sunday inside the window not yet observed (none fell inside today's window); the docs say "not Sunday" |
| Guards the TMS does NOT enforce | RTO on a `REATTEMPT_SCHEDULED` shipment → 200, status becomes `RTO_CONFIRMED`. A reattempt on an `RTO_CONFIRMED` shipment → 200, status goes back to `REATTEMPT_SCHEDULED`. **Our outbox `conflict()` is the only protection** |
| Address | `city` is optional on the wire, but **if omitted the old city is kept** (we saw a Chennai pincode saved with city Mumbai), so we always send it. 5-digit pincode → `422 BAD_PINCODE`; `999999` → `422 NOT_SERVICEABLE`. The status stays `NDR`; no reattempt is scheduled |
| Payment mode | Only `{"mode":"prepaid"}` (else `422 BAD_MODE`). Sets `payment_mode: "PREPAID_PENDING"`, `payment_link`, and a timeline `PAYMENT_LINK_SENT` event. Status stays `NDR` |
| Opt-out | `{}` → `opted_out: true`, timeline `CUSTOMER_OPTED_OUT`. Repeating it without a key adds another event (still 200). Afterwards **any other write → `409 OPTED_OUT`** |
| Pincodes | `GET /v1/pincodes/{p}` → `{"pincode","valid","serviceable"}`. `400013` → valid, serviceable; `999999` → valid, not serviceable; `12345` → not valid, not serviceable; `abcdef` → `404 NOT_FOUND "No such route"` |
| Unknown AWB | `404 NOT_FOUND "No such shipment"` |
| Bad JSON | `400 BAD_JSON` |
| Sandbox NDR | `POST /v1/sandbox/ndr {"reason_code","language","customer_name"}` → `201` + NDR event (AWB `DLVS…`, `attempt_no: 2`, `attempted_at` = now). **Quirks:** `reason_code` is not validated (`BOGUS` accepted); `courier_remark` is always "Phone switched off, no answer at door" whatever the reason; address is always `108, Civil Lines, Mumbai 400013`; **the phone is always the same number** (that of seeded NDR #1); extra fields (`phone`, `courier_remark`, `city`) are ignored |
| Webhooks | `POST /v1/webhooks {"url"}` → `200 {"url"}`. The URL is not validated (`"not-a-url"` accepted). There is no `GET /v1/webhooks` (404). **Payload of `ndr.created` not observed**: we have no public URL yet. Our handler treats any delivery only as a trigger and re-reads the NDR by AWB |

## Shipment and timeline

`GET /v1/shipments/{awb}`:

```json
{"awb": "DLVS574D8EB6", "brand": "Wakefit", "status": "RTO_CONFIRMED", "payment_mode": "COD", "cod_amount": 399,
 "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
 "next_attempt": {"date": "2026-12-23", "slot": "afternoon"}, "opted_out": false,
 "timeline": [
   {"at": "2026-12-21T09:45:56.163Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"},
   {"at": "2026-12-21T09:46:03.616Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-22 morning: probe"},
   {"at": "2026-12-21T09:46:13.619Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-23 afternoon"},
   {"at": "2026-12-21T09:46:38.628Z", "event": "RTO_CONFIRMED", "detail": "probe"}]}
```

- `status`: `NDR` → `REATTEMPT_SCHEDULED` | `RTO_CONFIRMED`. `next_attempt` stays set after an RTO, so "is a reattempt scheduled" means `status == REATTEMPT_SCHEDULED`.
- `address.landmark` appears only after an address write. `payment_link` appears only after a payment-mode write.
- Timeline events per write: `REATTEMPT_SCHEDULED` (detail `"<date> <slot>: <note>"`), `ADDRESS_UPDATED` (`"<line1>, <pincode>"`), `RTO_CONFIRMED` (`"<reason>"`), `PAYMENT_LINK_SENT` (`"<link>"`), `CUSTOMER_OPTED_OUT` (`""`).

**Verify-after-write.** We put a tag `ndr-agent:<first 12 hex of our idempotency key>` in the reattempt `note` and the RTO `reason`. After a lost response, the outbox re-reads the shipment and treats the write as landed if our tagged event is in the timeline, or if the state already matches (`next_attempt`+status, the address fields, `PREPAID*`, `opted_out`).

## Writes: request → response

All writes are `POST`, return `200` plus a shipment summary `{"awb","status","next_attempt","address","payment_mode","payment_link","opted_out"}` (no timeline).

| Action | Path | Body we send |
|---|---|---|
| reschedule | `/v1/shipments/{awb}/reattempt` | `{"date":"2026-12-22","slot":"morning","note":"ndr-agent:…"}` |
| address | `/v1/shipments/{awb}/address` | `{"line1","landmark","city","pincode"}` |
| prepaid | `/v1/shipments/{awb}/payment-mode` | `{"mode":"prepaid"}` |
| RTO | `/v1/shipments/{awb}/rto` | `{"reason":"customer_confirmed ndr-agent:…"}` |
| opt-out | `/v1/shipments/{awb}/opt-out` | `{}` |

Idempotency replay, as observed:

```
POST /reattempt  Idempotency-Key: k1  {"date":"2026-12-22","slot":"morning"}  -> 200 next_attempt 22 morning
POST /reattempt  Idempotency-Key: k1  (same body)                              -> 200 same body, no new event
POST /reattempt  Idempotency-Key: k1  {"slot":"evening"}                       -> 200 still 22 MORNING (replay)
POST /reattempt  Idempotency-Key: k2  {"date":"2026-12-23","slot":"afternoon"} -> 200 next_attempt replaced
```

## NDR event

Feed items have exactly the shape of `data/ndr_events.jsonl`:

```json
{"ndr_id": "NDR6B2500001", "awb": "DLV6B25100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE",
 "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T02:10:37.902Z",
 "payment_mode": "COD", "cod_amount": 399,
 "customer": {"name": "Kavya Sharma", "phone": "91XXXXXXXX", "preferred_language": null},
 "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
 "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

## How we use it

- **Conversation start (eval hook):** `GET /v1/ndr?awb=` with the caller's key. One call. We scan the feed only as a last resort, if the filter is ignored (other AWBs come back).
- **Poller (our tenant):** reads page 1 for `total`, then walks **backwards from the last page** until a page holds only NDRs we already have. No page checkpoint is stored, because pages shift as NDRs close; dedupe is on `ndr_id`.
- **Webhook:** registered at startup when we know our public URL. A delivery is only a trigger: we take the AWB from it and re-read the NDR with our own key, so a forged payload can't start a conversation with made-up data. Dedupe with the poller is on `ndr_id`.

## Former UNVERIFIED items (1–24): closed

| # | Item | Result |
|---|---|---|
| 1 | Auth header | `Authorization: Bearer` (we had guessed `X-API-Key`) |
| 2 | Idempotency-Key | Honoured; replays the original response, even with a different body |
| 3 | Retry-After | Integer seconds |
| 4–5 | Create tenant | Body `{"name"}`; response field `api_key` |
| 6 | NDR feed path | `/v1/ndr` (we had guessed `/v1/ndr-events`) |
| 7 | Page size | 50, max 50 |
| 8 | Pagination style | `page`/`per_page` + `next_page` (we had guessed `page_size`/`has_more`) |
| 9 | List envelope | `data` |
| 10 | NDR fields | Identical to the dataset |
| 11 | Shipment path | `/v1/shipments/{awb}` |
| 12 | Shipment fields | `next_attempt`, `status` enum, `timeline` (we had guessed `reattempt`, `RTO_INITIATED`) |
| 13–16 | Write paths | reattempt/address/rto/opt-out as guessed; prepaid is `/payment-mode {"mode":"prepaid"}` (we had guessed `/prepaid-switch`) |
| 17 | Write method | POST |
| 18 | Write bodies | Address needs `city`; reattempt takes an optional `note`; RTO takes `reason` |
| 19 | Pincode endpoint | `/v1/pincodes/{p}` + `valid` field |
| 20 | Error shape | As guessed |
| 21 | Opt-out scope | Per shipment; blocks later writes with 409 |
| 22 | Webhook | Exists; registration verified, payload still unobserved (see below) |
| 23 | AWB filter | `?awb=` works, closed NDRs included |
| 24 | Second reschedule | Replaces `next_attempt` |

## Still open

- **Webhook payload shape** for `ndr.created`, and any signature. It needs a public URL to receive one; check it once the Render service is up. The handler is tolerant (it takes `awb` from the top level, `data`, or `ndr`) and re-reads by AWB anyway.
- **Sunday inside the 0..+3 window**: we reject Sundays ourselves before writing, so the TMS error code for it doesn't matter to us.
- **Does a 500 on a write ever follow an applied write ("lost response")?** Not observed in about 25 writes. The outbox handles it either way: re-read, look for our tag, and resend with the same Idempotency-Key, which the TMS replays.
