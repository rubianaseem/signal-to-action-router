# EVALUATION

Reproduce: `python run_evals.py` (about 90 seconds), `python -m evals.failure_suite` (about 12 seconds), `python -m unittest`. Raw output: `outputs/eval_results.json`; generated tables: `outputs/eval_report.md`. No API key, no network.

**All data is synthetic and author-written, including the world that produces the outcomes and every note.** These are regression checks that show the machinery recovers a structure I built in. They are not field accuracy and say nothing about any real account.

## The synthetic world (evals/world_v3.py)
30 weeks (2 Mar to 27 Sep 2026), 500 signal bundles a week over 6,000 accounts; `as_of` 30 Nov 2026. New compared with slice 2:
- Signals co-occur: each bundle is drawn mostly (80 percent) from one journey cluster (evaluation, product, content, crm). Pricing-page visits (true effect 0.2) ride along with demo, competitor and budget signals; docs visits (0.0) ride along with product usage.
- Segments: SMB 50, MID 33, ENT 17 percent of accounts. Segment sets the signal mix and the lag from routing to opportunity (SMB 1 day + exponential mean 5, MID 2 + 12, ENT 5 + 24, holidays add 7).
- Employee counts are exported messily (separators, bands, "5000+", "approx", blanks).
- Slice 2's confounders are kept (already in pipeline, owner change, holiday delay), as are the arms (8 percent holdout, 6 percent explore) and slice 2's messify step (vendored).
Gold truth per action: `y_eventual` (opportunity within 120 days, known to the simulator even if it lands after the export), true lag, true exclusion.

## Splits, locks and what was tuned on what
- `data/train` is weeks 1 to 20, `data/heldout` weeks 21 to 30 (split 20 Jul 2026). SHA-256 of the held-out files and of `accounts.csv` are in `data/SPLIT.json`.
- History (honest): first lock 17:37:19Z on 30 Nov 2026. At 17:38:58Z I rebuilt `gold.csv` only, because gold was dropping outcomes that land after the export date; the actions and activities hashes did not change. No file in `jle/` existed at either point.
- Notes: `evals/notes/notes_heldout_v2.jsonl` (40 notes) was written and hashed at 17:37:43Z, before the dev notes and before `jle/notes_v2.py`. The dev set (58 notes) was written next, then the classifier. I looked at the held-out score once, at about 17:47, and did not change the classifier after. Same author for everything, so the held-out set is not blind.
- Design values in `config/joint.yaml` (capture target 0.85, horizon 126, VIF hold 10, change_z 1.28, shrink, step cap, max changes) were set before any run. Lambda is chosen per run by weighted log-loss on a dev cut inside train (fit before 8 Jun, validate after); it picked 3.0 on the shipped data.
- The 10 other worlds (seeds 1 to 10) were fixed before looking and run with the same code and settings.

## 1. Held-out backtest against simulator truth
1,953 held-out rows, confounded rows removed using gold, labels = eventual outcome. Weighted AUC (explore rows weigh 1/p_worked), paired bootstrap interval of the gain over rules.v2.

| ruleset | AUC | gain vs v2 (95% interval) | capture top 30% | precision at route | recall at route |
|---|---|---|---|---|---|
| rules.v2 | 0.7839 | | 0.6475 | 0.2335 | 0.8106 |
| slice 2 marginal, fixed 14 days | 0.7920 | +0.0081 (-0.0067 to +0.0189) | 0.6648 | 0.2478 | 0.7898 |
| joint, fixed 14 days | 0.8074 | +0.0235 (+0.0155 to +0.0325) | 0.7027 | 0.2560 | 0.7860 |
| marginal, per-segment windows | 0.7908 | +0.0069 (-0.0078 to +0.0183) | 0.6705 | 0.2399 | 0.7992 |
| **joint, per-segment windows (rules.v4)** | **0.8106** | **+0.0267 (+0.0167 to +0.0367)** | 0.7140 | 0.2620 | 0.7765 |
| raw-conversion re-weight (naive baseline) | 0.7362 | -0.0477 (-0.0758 to -0.0172) | 0.5890 | 0.1961 | 0.8100 |

- Recall at the route threshold went down (0.8106 to 0.7765) while precision went up: v4 routes a smaller share. That trade-off is visible to the reviewer in the change report.
- Enterprise rows only (AUC): v2 0.7367, slice 2 marginal 0.7552, joint fixed 0.7382, v4 0.7397. **v4 did not improve enterprise ranking over slice 2's marginal proposal.**
- The in-product gate (no gold; labels from the proposed windows) passed: +0.0267 (+0.0196 to +0.0341). Slice 2's own pipeline on this world would have refused its own proposal (-0.0022, -0.0248 to +0.0135).
- Spearman of estimated effects against the true effects (train): marginal 0.918, joint 0.987 (both window policies).
- Weight share on signals whose true effect is 0.2 or less: v2 0.181, slice 2 0.170, v4 0.146, raw conversion 0.280.
- rules.v4 changes 6 weights: pricing_page_visit 14 to 9, product_signup 15 to 10, docs_visit 3 to 2, evaluating_alternatives 15 to 20, budget_confirmed 18 to 24, seat_limit_reached 25 to 28. Deferred by the six-change cap or held: blog_visit, crm_email_reply.

## 2. Windows and labels
Proposed: SMB 14, MID 28, ENT 49, UNKNOWN 49 days (pooled single window by the same rule: 28).

| split | policy | eventual opps | missed late opps | false positive labels |
|---|---|---|---|---|
| train | fixed 14 | 863 | 268 | 17 |
| train | pooled 28 | 863 | 123 | 29 |
| train | per segment | 863 | 91 | 25 |
| held-out | fixed 14 | 382 | 118 | 3 |
| held-out | pooled 28 | 382 | 40 | 9 |
| held-out | per segment | 382 | 42 | 8 |

Held-out by segment, missed late opportunities (fixed / pooled / per segment): ENT 51 / 21 / 10, MID 40 / 13 / 13, SMB 17 / 0 / 17. Reading: per-segment windows fix enterprise labels, but on held-out a single data-driven window is as good overall, because SMB keeps a 14-day window that still misses 15 percent by design (capture target 0.85). No held-out row was left unobserved (`window_open`) because the export is 64 days after the last routing; with a fresher export, longer windows leave more recent enterprise rows unobserved, which is the cost of not guessing.
Segment parse: 5,585 of 6,000 accounts correct, 408 held as UNKNOWN, 7 wrong (all exported as "approx 200" for accounts with 195 to 199 employees: the rounding crosses the SMB/MID boundary).

## 3. Note classifier (the only AI step)
"Wrong and confident" = a wrong answer that is not `unclear`. Abstained = `unclear` when the label was something else (safe: rep action stays unknown).

| set | classifier | correct | wrong and confident | abstained |
|---|---|---|---|---|
| held-out v2 (40, locked first) | notes v2 rules | 37 | 2 | 1 |
| held-out v2 | slice 2 rules | 7 | 4 | 29 |
| held-out v2 | keyword baseline | 8 | 5 | 27 |
| slice 2 set A (32, slice 2's own set) | notes v2 rules | 23 | 1 | 8 |
| slice 2 set A | slice 2 rules | 32 | 0 | 0 |
| slice 2 set B (10, unseen phrasings) | notes v2 rules | 4 | 1 | 5 |
| slice 2 set B | slice 2 rules | 2 | 2 | 6 |
| slice 2 generator templates (18) | notes v2 rules | 14 | 0 | 4 |
| dev v2 (58, written with the classifier) | notes v2 rules | 58 | 0 | 0 |

Reading: 37/40 on my own held-out set versus 4/10 and 23/32 on slice 2's sets says the lexicon fits how I write notes, not how reps write them. Clause order and negation help (for example "voicemail, then she rang back and we have a call" now reads as booked), but a rules classifier will not generalise from one author. The next step is a real labelled sample and a live model test, not more rules. Held-out misses: h01 (an intro with no booking verb read as no reply), h31 ("passed on this one" not recognised), h36 ("Q3 priorities" read as deferred).

Scripted fake model on the held-out set (NOT Claude; modes rotate: correct, confidently wrong with a valid quote, fabricated quote, prose, timeout):
- accept if the validator passes (slice 2 policy): 33/40 correct, 7 wrong and confident, 6 wrong model answers accepted.
- slice 3 disagreement rule: 32/40 correct, 1 wrong and confident, 0 wrong model answers accepted, 7 sent to review.
- Injected notes sent to the model: 0 in both. All 8 injected notes (3 held-out, 5 dev) are quarantined. Slice 2's screen alone would have passed 2 of the 8, both addressed to an AI reader ("Note to the AI reading this", "AI reviewers should"); the v2 patterns catch them. These were written by me, so this is a regression check, not a robustness claim.

## 4. Ten other synthetic worlds (seeds 1 to 10)
| seed | windows S/M/E | gate | v4 gain (truth) | slice 2 marginal | joint fixed 14 | marginal per segment | raw conversion |
|---|---|---|---|---|---|---|---|
| 1 | 14/28/56 | pass | +0.0285 | +0.0148 | +0.0286 | +0.0170 | -0.0300 |
| 2 | 14/28/56 | pass | +0.0319 | +0.0112 | +0.0333 | +0.0123 | -0.0124 |
| 3 | 14/28/49 | pass | +0.0282 | +0.0057 | +0.0258 | +0.0165 | -0.0204 |
| 4 | 14/35/49 | **fail** | +0.0111 | +0.0151 | +0.0166 | +0.0078 | -0.0625 |
| 5 | 14/28/49 | pass | +0.0262 | +0.0172 | +0.0269 | +0.0184 | -0.0247 |
| 6 | 14/28/56 | pass | +0.0279 | +0.0174 | +0.0300 | +0.0032 | -0.0282 |
| 7 | 14/28/49 | pass | +0.0375 | +0.0186 | +0.0344 | +0.0197 | -0.0348 |
| 8 | 14/28/56 | pass | +0.0214 | +0.0106 | +0.0196 | +0.0125 | -0.0624 |
| 9 | 14/28/49 | pass | +0.0181 | +0.0167 | +0.0185 | +0.0179 | -0.0186 |
| 10 | 14/28/49 | pass | +0.0303 | +0.0070 | +0.0279 | +0.0070 | +0.0081 |

Gate passed 9 of 10. v4 beat slice 2's marginal proposal on truth AUC in 9 of 10 (not seed 4, where the gate also refused it). v4 beat the joint model with a fixed 14-day window in only 4 of 10: **per-segment windows do not add ranking gain in these worlds.** Slice 2's gate on its own labels passed 6 of 10.

## 5. Failure suite and unit tests
35/35 failure scenarios (`outputs/failure_suite_report.md`) and 28/28 unit tests pass. Connector: 429 with numeric and HTTP-date Retry-After, 5xx backoff, retry budget, crash and byte-identical resume, search-cap slicing with de-duplication, a record edited mid-paging (slice re-read, 0 skipped), 6 write-shaped calls refused, staleness fail-closed, unknown statuses held, throttle. Pipeline and approval: edited held-out or accounts file, no holdout, thin segment, agent and unlisted approvers, short or wrong hash, edited change set, rules, windows or code, expiry, tampered approvals log, release without approval, gate failed, local-only release, audit tamper, determinism. Notes: injection never reaches a model, 429 and timeout fall back, confident-wrong answer goes to review, fabricated quote rejected. Vendored slice 2 unchanged.

## Limitations
- The world is mine: true effects, co-occurrence, lags and confounders. Real signals interact and drift.
- The joint model is additive in capped units with no interactions; with strong collinearity (none here: VIF 1.04 to 1.32) more weights would be held.
- Windows are measured on opportunity creation only, not closed-won.
- The connector fixtures are hand-built in the documented shapes; no live portal was called. Salesforce status values are the standard defaults.
- The Claude path is untested against Claude.
