# TMS sandbox API: what it actually does

> **Status (2026-12-21): NOT PROBED. The sandbox host does not resolve.**
> `d1koyi9gmfyw6w.cloudfront.net` returns NXDOMAIN (SOA only, no A/AAAA/CNAME) from the local resolver, 8.8.8.8, 1.1.1.1 and an independent web fetcher. Re-checked before every Phase 2 commit; still down.
> The client is built against the **assumed contract** below. Every wire detail lives in [`app/tms/schema.py`](../app/tms/schema.py), so reconciling is a one-file change, plus the body shapes copied in `tests/fake_tms.py`.

FakeTMS (`app/tms/fake.py`) implements exactly this contract; with `FAKE_TMS_ENABLED=true` it is also served at `/fake-tms` and `sk_fake_` keys are routed to it.

Legend: **call** = stated in the kick-off call / pack README (exact spelling unknown) · **data** = matches `data/ndr_events.jsonl` · **guess** = our invention.

## Assumed contract (all UNVERIFIED)

| # | Item | Assumed value | Basis |
|---|---|---|---|
| 1 | Auth header | `X-API-Key: <key>` | guess (could be `Authorization: Bearer`) |
| 2 | Create tenant | `POST /v1/sandbox/tenants` → `{"api_key": "..."}` | path: call; body/response: guess |
| 3 | NDR feed path | `GET /v1/ndr-events` | guess ("an NDR feed") |
| 4 | Pagination | `?page=N&page_size=50`, response `{"data": [...], "page": N, "has_more": bool}` | 50/page: call; style + envelope: guess |
| 5 | NDR event fields | `ndr_id, awb, brand, reason_code, courier_remark, attempt_no, attempted_at, payment_mode, cod_amount, customer{name,phone,preferred_language}, address{line1,city,pincode}, items[{sku,name,qty}]` | data (pack says this is what the sandbox seeds), most likely right |
| 6 | Reason codes | `CUSTOMER_NOT_REACHABLE, ADDRESS_ISSUE, FUTURE_DELIVERY_REQUESTED, CUSTOMER_REFUSED, COD_NOT_READY` | data |
| 7 | Shipment read | `GET /v1/shipments/{awb}` → `{awb, status, payment_mode, reattempt{date,slot}|null, address{line1,city,pincode,landmark}, opted_out}` | guess |
| 8 | Status values | RTO when `status == "RTO_INITIATED"`; prepaid when `payment_mode == "PREPAID"` | guess |
| 9 | Reschedule | `POST /v1/shipments/{awb}/reattempt` `{date: "YYYY-MM-DD", slot: morning\|afternoon\|evening}` | slots: brief; path/body: guess |
| 10 | Address update | `POST /v1/shipments/{awb}/address` `{line1, landmark, pincode}` | fields from call (house no, landmark, pincode); path: guess |
| 11 | RTO | `POST /v1/shipments/{awb}/rto` `{}` | guess |
| 12 | Prepaid switch | `POST /v1/shipments/{awb}/prepaid-switch` `{}`; TMS sends the payment link | existence: call; path: guess |
| 13 | Opt-out | `POST /v1/shipments/{awb}/opt-out` `{}` | existence: call; path + per-shipment scope: guess (may be per phone) |
| 14 | Pincode check | `GET /v1/pincodes/{pincode}` → `{"serviceable": bool}` | existence: call; shape: guess |
| 15 | Unserviceable pincode on address write | 4xx (we assume 422 `PINCODE_NOT_SERVICEABLE`) | rejection: call; status/code: guess |
| 16 | Idempotency | `Idempotency-Key` header on writes; TMS dedupes when sent | call; scope (per tenant? TTL?) and replay response (same 200? 409?) unknown |
| 17 | Rate limit | 30 req/min per key; 429 with `Retry-After` in **seconds** | limit: call; header + unit: guess |
| 18 | Errors | `{"error": {"code": "...", "message": "..."}}` | guess |
| 19 | Random 500s; lost responses to successful writes | yes | call + CLAUDE.md |
| 20 | Webhook | exists, drops events; not used (polling is primary) | call |
| 21 | Slot availability endpoint | assumed **absent**; slots computed locally (today..+3, no Sundays) | guess |
| 22 | Write method | `POST` for all writes | guess |
| 23 | NDR lookup by AWB | `GET /v1/ndr-events?awb=<awb>`; client falls back to a capped scan of the feed if the filter is ignored | guess |
| 24 | Second reschedule | a later `reattempt` write **replaces** the earlier one (no second booking) | guess: matters for change-of-mind |

## Probe checklist (when the host is back)

1. `GET /` docs → fill rows 1–22, then fix `schema.py` + `tests/fake_tms.py`.
2. Create a tenant; list page 1 and 2 of the feed; check ordering and whether new events append at the end (affects the page checkpoint).
3. Read one shipment, reschedule it, read it again → confirm what "applied" looks like (row 7/8).
4. Repeat the same write with the same `Idempotency-Key` → record the response.
5. Send 3 quick requests past the limit → record the 429 body and `Retry-After`.
6. Pincode check with a seed pincode and with `40002`.
7. Run `uv run python scripts/smoke_tms.py` (real mode).
