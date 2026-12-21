# TMS sandbox API: what it actually does

> **Status (2026-12-21): NOT PROBED. The sandbox host does not resolve.**
> `d1koyi9gmfyw6w.cloudfront.net` returns NXDOMAIN (SOA only, no A/AAAA/CNAME) from the local resolver, 8.8.8.8 and 1.1.1.1, and also from an independent web fetcher. The CloudFront distribution looks deleted or disabled. Everything below comes from the kick-off transcript and the dataset. **Nothing here is verified. Do not write client code against invented paths.** Replace this section with real probe results once the host is back.

## What we know (unverified, from the kick-off call and pack README)

| Topic | Claim | Source |
|---|---|---|
| Base URL | `https://d1koyi9gmfyw6w.cloudfront.net`, docs at `/` | README, brief |
| Tenant key | `POST /v1/sandbox/tenants` creates a key | README |
| Auth header | unknown | — |
| NDR feed | exists; poll it; paginated, **50 per page**; pagination style (cursor/page/offset) unknown | Karan |
| Webhook | exists but **drops events**, so polling is primary | Karan |
| Rate limit | **30 req/min per key** | Karan |
| Errors | random **500s**; retry them | Karan |
| Idempotency | **`Idempotency-Key` header** on writes; TMS dedupes when it's sent, not otherwise | Karan |
| Pincode | a **pincode/serviceability endpoint**; the TMS **rejects unserviceable pincodes** on address writes | Karan, Fatima |
| Prepaid switch | a write that makes the TMS **send the payment link** to the customer | Ritu |
| Opt-out | an **opt-out endpoint** that must be called on STOP | Karan |
| Seed data | 2,000 NDR events with the shape in `docs/data-notes.md` (`ndr_id`, `awb`, `reason_code`, …) | README |
| Lost responses | the test TMS sometimes loses the response to a write that succeeded | CLAUDE.md §2 |

## Unknown, to probe

Exact paths for: NDR list, shipment read (current state after a write), reschedule, address update, RTO, prepaid switch, opt-out, pincode check, available slots, webhook registration. Request/response schemas and enums, error body shape, `Retry-After` on 429, whether the idempotency key is scoped per tenant or per endpoint, what a duplicate key returns (replayed 200? 409?), and whether the sandbox lets us reset or seed tenant data.
