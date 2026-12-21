# Eval report

Generated 2026-12-21 by `eval/run_eval.py`; replayed through the real orchestrator against the FakeTMS. LLM chain: none (rules only).

| set | correct | total | accuracy |
|---|---|---|---|
| labelled | 300 | 300 | 100.0% |
| labelled (dev 80/20) | 243 | 243 | 100.0% |
| labelled (test 80/20) | 57 | 57 | 100.0% |

## labelled

**Final-outcome accuracy: 300/300 = 100.0%**

Turns to resolution: mean 1.90, max 3 (244 resolved).

| language | correct | total | accuracy |
|---|---|---|---|
| en | 94 | 94 | 100.0% |
| hi | 69 | 69 | 100.0% |
| hinglish | 88 | 88 | 100.0% |
| ta | 49 | 49 | 100.0% |

| NDR reason | correct | total | accuracy |
|---|---|---|---|
| ADDRESS_ISSUE | 70 | 70 | 100.0% |
| COD_NOT_READY | 37 | 37 | 100.0% |
| CUSTOMER_NOT_REACHABLE | 101 | 101 | 100.0% |
| CUSTOMER_REFUSED | 45 | 45 | 100.0% |
| FUTURE_DELIVERY_REQUESTED | 47 | 47 | 100.0% |

| category | correct | total | accuracy |
|---|---|---|---|
| address_update | 55 | 55 | 100.0% |
| close_politely | 20 | 20 | 100.0% |
| no_promise | 17 | 17 | 100.0% |
| no_reply | 21 | 21 | 100.0% |
| opt_out | 15 | 15 | 100.0% |
| prepaid | 31 | 31 | 100.0% |
| reattempt | 97 | 97 | 100.0% |
| redirect | 18 | 18 | 100.0% |
| rto | 26 | 26 | 100.0% |

Confusion (rows = gold, columns = observed):

| gold \ got | address_update | close_politely | no_promise | no_reply | opt_out | prepaid_switch | redirect | reschedule | rto |
|---|---|---|---|---|---|---|---|---|---|
| address_update | 55 |  |  |  |  |  |  |  |  |
| close_politely |  | 20 |  |  |  |  |  |  |  |
| no_promise |  |  | 17 |  |  |  |  |  |  |
| no_reply |  |  |  | 21 |  |  |  |  |  |
| opt_out |  |  |  |  | 15 |  |  |  |  |
| prepaid_switch |  |  |  |  |  | 31 |  |  |  |
| redirect |  |  |  |  |  |  | 18 |  |  |
| reschedule |  |  |  |  |  |  |  | 97 |  |
| rto |  |  |  |  |  |  |  |  | 26 |

Failures (0):

- none

## LLM use and cost

Chain: **none (rules only)**. Customer turns: 484.

| NLU source | turns | share |
|---|---|---|
| rules | 480 | 99.2% |
| rules:llm_wanted | 4 | 0.8% |

| provider | calls | input tokens | output tokens | paid-equivalent ₹ |
|---|---|---|---|---|
| (no LLM calls) | 0 | 0 | 0 | 0 |

Rescued shipments (correct reattempt / address / prepaid, all three sets): 183.

- **Actual ₹ per rescued shipment: ₹0.0000** (free tiers only).
- Paid-equivalent at published prices, measured calls: ₹0.0000.

Projection (estimate, ~3 chars/token): if all 4 LLM-wanted turns were paid calls:

| provider (model) | ₹ per rescued shipment | vs ₹10 threshold |
|---|---|---|
| groq (openai/gpt-oss-20b) | ₹0.0003 | under |
| openrouter (:free) | ₹0.0000 | under |
| gemini (gemini-2.5-flash-lite) | ₹0.0002 | under |

