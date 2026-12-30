# SOURCES

Read on 30 Nov 2026 (Europe/London) during a time-boxed scan. Patterns borrowed, no code or text reused. Quotes are verbatim from the pages as fetched.

| source | what I took | used where |
|---|---|---|
| ORM Tech, [Attribution Window glossary](https://orm-tech.com/glossary/attribution-window/) | "Set windows by segment rather than blending them. A single global window will be wrong for every segment simultaneously if your enterprise and SMB cycles differ substantially." and the suggestion to start from a percentile of measured cycle length per segment | per-segment windows from a capture curve (I use 85 percent capture on a mature cohort, not a fixed percentile of all deals) |
| Trellus, [Right-censored sales-cycle data](https://www.trellus.ai/learning-center/right-censored-sales-cycle-data) | "Don't put 28 into the completed-days column, and don't replace the missing event time with zero." | windows measured only on a mature cohort; open rows stay `window_open` (unobserved), never negative |
| DataCamp, [Logistic regression assumptions](https://www.datacamp.com/tutorial/logistic-regression-assumptions) | collinear coefficients are unstable; check VIF; ridge stabilises | ridge penalty, VIF next to every estimate, `collinear_hold` above 10 |
| HubSpot, [CRM search guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/search-the-crm) (search extract) | search is a POST; up to 200 per page; five requests per second per account; 10,000 results per query, 400 beyond | allowlist that permits search POST only; throttle; time-slice halving with id de-duplication |
| Provesmith, [Lead scoring](https://provesmith.com/ai/lead-scoring/) (search extract) | correlated features make naive models overconfident; AUC only sees order | report AUC and also weight share on near-useless signals; do not claim calibration |
| X, public posts (search, 25 Oct to 30 Nov 2026) | mostly GTM-engineer roadmaps naming intent signals and attribution; no implementation detail | motivation only |
| GitHub, `gh search repos "uplift modeling marketing"` (descriptions and licence metadata only) | uplift repos are B2C campaign models (T/S-learners, Qini); none route B2B CRM signals with approval | none reused |

Slice 2 sources (Intempt, Makin AI on selection bias, holdout and explore arms) still apply; see [slice 2 SOURCES](https://github.com/rubianaseem/signal-outcome-feedback-loop/blob/main/SOURCES.md). LinkedIn was not searched for this slice.
