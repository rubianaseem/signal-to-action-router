# Change set run-fc3eee7cf36e

SHA-256 of change_set.json: `fc3eee7cf36ef36e819156dc1958b3a9bbc2adccb73c82f1502bbf1b327ff9fb`

Held-out gate: **PASSED**. Synthetic data; regression numbers, not field accuracy.

## Attribution windows (days)

| segment | slice 2 | proposed | decision | opportunities in mature cohort |
|---|---|---|---|---|
| SMB | 14 | 14 | data_driven | 364 |
| MID | 14 | 28 | data_driven | 243 |
| ENT | 14 | 49 | data_driven | 209 |
| UNKNOWN | 14 | 49 | unknown_segment_uses_longest |  |

## Proposed weight changes (rules.v2 -> rules.v4)

- budget_confirmed: weight 18 -> 24, cap 18 -> 24
- docs_visit: weight 3 -> 2, cap 6 -> 4
- evaluating_alternatives: weight 15 -> 20, cap 15 -> 20
- pricing_page_visit: weight 14 -> 9, cap 28 -> 18
- product_signup: weight 15 -> 10, cap 30 -> 20
- seat_limit_reached: weight 25 -> 28, cap 25 -> 28

## Joint estimates (train, IPW ridge logistic, lambda 3.0)

| signal | beta | 95% interval | VIF | rows with |
|---|---|---|---|---|
| pricing_page_visit | +0.217 | +0.016 to +0.418 | 1.16 | 2586 |
| demo_page_visit | +0.850 | +0.631 to +1.068 | 1.12 | 711 |
| docs_visit | -0.127 | -0.336 to +0.081 | 1.21 | 1283 |
| blog_visit | -0.237 | -0.642 to +0.168 | 1.32 | 449 |
| product_signup | +0.304 | +0.113 to +0.494 | 1.13 | 875 |
| product_usage_spike | +0.937 | +0.730 to +1.144 | 1.11 | 835 |
| seat_limit_reached | +1.763 | +1.412 to +2.114 | 1.04 | 393 |
| intent_topic_surge | +0.643 | +0.401 to +0.884 | 1.2 | 915 |
| webinar_attended | +0.231 | -0.262 to +0.724 | 1.29 | 322 |
| crm_meeting_booked | +1.307 | +0.912 to +1.702 | 1.15 | 425 |
| crm_email_reply | +0.256 | -0.037 to +0.548 | 1.21 | 635 |
| hiring_gtm_ops | +0.425 | -0.333 to +1.182 | 1.19 | 203 |
| evaluating_alternatives | +1.437 | +1.021 to +1.852 | 1.1 | 427 |
| budget_confirmed | +1.720 | +1.328 to +2.112 | 1.13 | 730 |

## Held-out backtest (time split, hashed before tuning; labels from the proposed windows)

| ruleset | AUC | gain vs v2 (95% interval) | capture top 30% | precision at route | recall at route |
|---|---|---|---|---|---|
| rules.v2 | 0.7949 |  | 0.6825 | 0.2126 | 0.8537 |
| rules.v4 (this change set) | 0.8216 | +0.0267 (+0.0196 to +0.0341) | 0.7396 | 0.2375 | 0.812 |
| slice 2 marginal proposal (reference) | 0.7984 | +0.0035 (-0.0155 to +0.0162) | 0.7045 | 0.2237 | 0.8252 |

## Limitations

- synthetic and author-written data, including the world that produces outcomes
- the held-out gate uses this run's own window labels; the evaluation harness also scores against simulator truth
- joint model is linear in capped units: no interactions, recency decay not re-tuned
- longer windows leave more recent rows unobserved (window_open) and can admit coincidental late opportunities
- rep action (acted) inside attribution still uses slice 2's classifier; notes v2 feeds the rep-action report and review queue
