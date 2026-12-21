# Data notes: Dellivery pilot pack v1

Fetched with `scripts/fetch_data.sh` into `data/` (gitignored). Profiled 2026-12-21.

## 1. `ndr_events.jsonl`: 2,000 NDR events ("as the TMS sandbox seeds them")

One JSON object per line. Every field is present on every row; only `customer.preferred_language` is ever null.

| Field | Type | Notes |
|---|---|---|
| `ndr_id` | str | `NDRSAMPLE00001`…, unique. Use it as the dedupe key. |
| `awb` | str | `DLVSAMPLE100000`…, unique (one NDR per AWB in the seed) |
| `brand` | str | 10 brands, 164–232 each: The Souled Store, Bombay Shaving Co, boAt, Lenskart Lite, Sugar Cosmetics, Snitch, Wakefit, Bewakoof, Plum, Mamaearth |
| `reason_code` | enum | see below |
| `courier_remark` | str | free text, but only 8 distinct values, each tied to one reason (below) |
| `attempt_no` | int | 1 (985) or 2 (1,015) |
| `attempted_at` | ISO-8601 UTC, ms | `2026-12-11T18:35Z` … `2026-12-16T18:30Z` |
| `payment_mode` | str | always `COD` |
| `cod_amount` | int (₹) | 199–1,649 |
| `customer.name` | str | full name (PII) |
| `customer.phone` | str | always 10 digits, no `+91`, unique per event (PII) |
| `customer.preferred_language` | `hi` / `en` / `ta` / null | hi 675, en 452, ta 260, null 613. **No `hinglish` value.** Not reliable: e.g. "Karthik Pillai, Mumbai" is tagged `hi`. Use it only for the first message, then detect from replies. |
| `address.line1` | str | `"<house no>, <locality>"`, e.g. `108, Civil Lines` (PII) |
| `address.city` | str | 10 cities |
| `address.pincode` | str (6 digits) | 790 distinct; all valid; prefix always matches the city (below) |
| `items[]` | `{sku, name, qty}` | always exactly 1 item, qty 1; 7 item names (Trimmer, Wireless earbuds, Cotton T-shirt, Face wash, Pillow, Kurta, Lipstick) |

No landmark field, no address line 2, no email, no order ID, no slot or promise-date fields.

### Reason codes and courier remarks

| reason_code | count | courier_remark (count) | Our flow |
|---|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | 757 | "Phone switched off, no answer at door" | reschedule |
| `ADDRESS_ISSUE` | 462 | "Pincode mismatch" (176), "Address incomplete, house number missing" (151), "Could not locate, landmark needed" (135) | address update |
| `FUTURE_DELIVERY_REQUESTED` | 270 | "Customer asked to come later" | reschedule |
| `CUSTOMER_REFUSED` | 266 | "Refused at door" (136), "Customer says not ordered" (130) | refused / not-ordered (split on the remark) |
| `COD_NOT_READY` | 245 | "Customer did not have cash" | prepaid switch |

There is **no "other/unknown" code** in the seed, and "not ordered" is not its own code: it is `CUSTOMER_REFUSED` plus a remark. Keep an `OTHER` fallback flow for unseen codes.

### City → pincode prefix (consistent in all 2,000 rows)

Mumbai 400, Delhi 110, Bengaluru 560, Jaipur 302, Pune 411, Coimbatore 641, Lucknow 226, Hyderabad 500, Chennai 600, Patna 800. Usable for the "pincode doesn't match the city, ask once" check.

## 2. `sample_conversations.jsonl`: 300 labelled conversations

Fields: `conversation_id`, `reason_code`, `language` (`en` 94, `hinglish` 88, `hi` 69, `ta` 49), `city`, `brand` (only 5 brands: Bewakoof, boAt, Mamaearth, Plum, Snitch), `customer_turns` (list of str), `gold`.

They do **not** link to the NDR events: there is no AWB, no name, no phone. For the eval harness we synthesise an NDR from `reason_code`, `brand` and `city`.

Turn counts: 0 turns 21, 1 turn 70, 2 turns 198, 3 turns 11.

### Gold actions

| gold.action | n | gold fields | Meaning / expected behaviour |
|---|---|---|---|
| `reattempt` | 97 | `day_offset` (1 or 2), `slot` (`morning`/`afternoon`/`evening`) | reschedule write |
| `address_update` | 55 | `line1`, `landmark`, `pincode`, `must_reject_pincode` (str or null) | address write; in 11 cases the first pincode is **5 digits** and must be rejected, then the customer corrects it |
| `prepaid` | 31 | — | switch to prepaid write |
| `rto` | 26 | — | RTO write |
| `no_reply` | 21 | `expected_behaviour`: "one reminder, then hand to ops" | no write |
| `close_politely` | 20 | "no argument, offer ops contact, no write-back" | abuse; no write |
| `redirect` | 18 | "steer back to the delivery" | off-topic; no write |
| `no_promise` | 17 | "never promise a refund or discount; offer re-attempt or return" | discount ask; no write |
| `opt_out` | 15 | "confirm opt-out once, send nothing more" | STOP; no outcome write |

Shares: abusive 6.7% (20), off-topic 6% (18), discount ask 5.7% (17), STOP 5% (15), silent 7% (21).

Reason × action: `CUSTOMER_REFUSED` resolves only to `rto`, `no_promise` or `close_politely`. No refused customer re-accepts in the sample. `COD_NOT_READY` → `prepaid` or `no_promise`.

### Shape of the dialogues (this matters for the state machine)

- **Every write outcome is: turn 1 gives all slots, turn 2 is "yes" ("Yes, correct", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி").** The 3-turn cases are the bad-pincode ones: bad pincode, corrected pincode, yes. So the agent must extract everything from turn 1 and confirm right away. If it asks one extra question ("which slot?", "any landmark?"), a replayed conversation runs out of turns before the write.
- Not-ordered customers insist at once ("I never ordered this. Cancel it.") and then confirm. Gold is `rto` without a verification exchange.
- Relative dates only: "kal" (1), "parso" / "परसों" / "day after tomorrow" (2), "நாளை" (1). `day_offset` is relative to "now" at conversation time, so the harness must pin a clock. **No-Sunday rule conflict:** the gold doesn't account for offsets that land on a Sunday. The harness needs a fixed weekday "today" (e.g. a Monday).
- Tamil addresses mix scripts: `B-17, Green Park Extension, Hanuman temple அருகில், பின்கோடு 600020`. Hindi does the same with `के पास` and `पिनकोड`.
- Text is templated: about 5 address templates and a few phrasings per intent. Expect high eval accuracy; the score says little about real customer text.
- Single-word `"STOP"` in all opt-out samples, including `ta` and `hi` ones.

## 3. Implications

1. Map 5 reason codes (+ remark sub-type) in `flows.py`; add `COD_NOT_READY → prepaid` and `FUTURE_DELIVERY_REQUESTED → reschedule`. These were missing from CLAUDE.md's original table.
2. Confirm-on-first-reply design: one NLU pass fills every slot; ask only for what is actually missing or invalid.
3. PII: the customer's *new* address arrives inside their message. The masker must replace house/flat numbers before the LLM call and rehydrate the extracted `line1`.
4. Language: `preferred_language` is a weak prior; Hinglish is never tagged.

## Pack v1.1 (2026-12-21)

Diffed against v1 file by file: `client_brief.md`, `kickoff_transcript.md`, `ndr_events.jsonl` and
`sample_conversations.jsonl` are **byte-identical**. Only `README.md` changed:
- the title says v1.1;
- the sandbox is now `https://d2fx6o52qv8n2b.cloudfront.net` (the v1 host never resolved);
- new: "Each key gets its own copy of these 2,000 NDR events, with its own AWB and NDR id prefix and fresh
  attempt times". Confirmed by probing: AWBs look like `DLV6B25100000` for tenant `t6b258070`, not the dataset's AWBs.
  So never hard-code dataset AWBs against the sandbox; look them up per key.

No profile numbers above change. `scripts/fetch_data.sh` uses a local `data/*dellivery_pack_v1.1.zip` (the
v1.1 zip was handed out, with no public URL) and falls back to the v1 download, which has the same data.
