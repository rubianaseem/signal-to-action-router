# DATA CONTRACTS

All shipped data is SYNTHETIC. Slice 2's contracts for `routed_actions.csv` and `crm_activities.csv` apply unchanged (see [slice 2 DATA_CONTRACTS](https://github.com/rubianaseem/signal-outcome-feedback-loop/blob/main/docs/DATA_CONTRACTS.md)): fixed headers, `arm` and `p_worked` mandatory, mixed timestamp formats accepted, every rejected row dead-lettered with a reason.

## accounts.csv (slice 3 adds `employees`)
`account_id, domain, domain_aliases, icp_tier, owner_id, employees`

| employees value | parsed bounds | segment |
|---|---|---|
| `85`, `approx 190` | single value | SMB below 200, MID 200 to 1,999, ENT 2,000 and above |
| `1,250` | separator removed | MID |
| `201-500`, `10001+` | band | segment only if the whole band sits in one segment |
| `1001-5000` | band across the 2,000 boundary | UNKNOWN (never guessed) |
| blank, `n/a`, `unknown`, text | none | UNKNOWN |

UNKNOWN accounts use the longest window and appear in the review queue as a data-fix task.

## windows.v1 (released file)
`version`, then `windows: {SMB, MID, ENT, UNKNOWN}` in days. Rules: weekly steps from `min_days` (14) to `horizon_days` (126); the smallest window that captures `capture_target` (0.85) of what the horizon captures on the mature cohort (routed at least horizon + holiday extension before `as_of`; worked arms; no exclusion; holiday-routed rows left out of the curve). Fewer than `min_opps` (40) opportunities -> no data-driven window, inherits the longest, flagged.

## change_set.json (the approved artifact)
`from, to, rules_diff[], rules_decisions[], windows{}, joint_fit{lambda, lambda_dev_scores, rows, estimates[], controls}, evidence{}, backtest_heldout{}, gate{passed, rule, problems, window_changed}, candidate_rules_sha256, candidate_windows_sha256, base_rules_sha256, config_sha256{}, code_sha256{}, as_of, heldout_sha256{}, limitations[]`. No timestamps or random values: same inputs and code give the same SHA-256.

Decision codes in `rules_decisions`: `reweight`, `unchanged_within_noise`, `unchanged_rounding`, `insufficient_evidence` (fewer than 60 rows with the signal), `collinear_hold` (VIF above 10), `deferred_max_changes`.

## Joint estimate (per signal)
`signal, beta (log-odds per capped unit), se (robust), lo, hi (95%), lo_change, hi_change (change_z 1.28), vif, n_rows_with`. Feature = `min(units, cap / weight)` from rules.v2.

## Notes v2 output
`{code, source, reason, quote, review}`. `source`: `rules_v2`, `quarantine`, `model`, `model_agrees`, `fallback`, `review_disagreement`. `quote` is the clause of the original note that decided the code.

## Connector contract (implemented against fixtures only)
Allowlist:

| method | path | purpose |
|---|---|---|
| POST | `/crm/v3/objects/{tasks,companies}/search` | HubSpot CRM search (a read, but a POST) |
| POST | `/crm/v4/associations/tasks/companies/batch/read` | task to company associations |
| GET | `/services/data/vXX.X/query` and `/query/{locator}` | Salesforce SOQL query and next page |

Documented limits it is built around (HubSpot CRM search guide, read 30 Nov 2026): up to 200 objects per page, five requests per second per account, 10,000 results per query with a 400 beyond it. The connector slices on `hs_lastmodifieddate` with `BETWEEN` (inclusive, so it de-duplicates by id) and halves a slice whose total is over the cap. Salesforce pages follow `nextRecordsUrl` until `done`.

Status mapping (fail closed: anything else is dead-lettered as `unknown_status:<value>`):

| HubSpot `hs_task_status` | Salesforce `Status` | activity status |
|---|---|---|
| COMPLETED | Completed | completed |
| NOT_STARTED | Not Started | not started |
| DEFERRED | Deferred | skipped |
| IN_PROGRESS, WAITING | In Progress, Waiting on someone else | blank (the note goes to notes v2) |

The Salesforce values are the standard picklist defaults; orgs often customise them, which is why unknown values are held, not mapped. Company to account: by domain through slice 2's resolver; unresolved companies are dead-lettered.
