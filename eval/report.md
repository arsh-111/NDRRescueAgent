# Eval report

Generated 2026-12-21 by `eval/run_eval.py`. NLU: **rules only**. 300 conversations, replayed through the real orchestrator against the FakeTMS.

**Final-outcome accuracy: 300/300 = 100.0%**

- dev split: 243/243 = 100.0%
- test split: 57/57 = 100.0%

Turns to resolution (customer messages until resolved): mean 1.90, max 3, over 244 resolved conversations.

## By language

| language | correct | total | accuracy |
|---|---|---|---|
| en | 94 | 94 | 100.0% |
| hi | 69 | 69 | 100.0% |
| hinglish | 88 | 88 | 100.0% |
| ta | 49 | 49 | 100.0% |

## By NDR reason

| NDR reason | correct | total | accuracy |
|---|---|---|---|
| ADDRESS_ISSUE | 70 | 70 | 100.0% |
| COD_NOT_READY | 37 | 37 | 100.0% |
| CUSTOMER_NOT_REACHABLE | 101 | 101 | 100.0% |
| CUSTOMER_REFUSED | 45 | 45 | 100.0% |
| FUTURE_DELIVERY_REQUESTED | 47 | 47 | 100.0% |

## By gold action

| gold action | correct | total | accuracy |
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

## Confusion matrix (rows = gold, columns = observed)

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

## Cost

- LLM cost: ₹0.0000 total; rescued shipments (correct reattempt/address/prepaid): 183; **₹ per rescued shipment: ₹0.0000** (client threshold ₹10).

## Failures

