# Evaluation

Reproduce:

```bash
python run_evals.py                          # gold_v1 dev + held-out, baseline, scripted-model brief check
python -m evals.failure_suite                # 35 failure-injection scenarios
python -m unittest discover -s tests -t .    # 35 unit tests (the PyYAML cross-check skips if PyYAML is absent)
```

`run_evals.py` refuses to report if any gold file differs from `evals/gold_v1.sha256`. The full report from the last
run is `outputs/eval_report.md`; raw numbers are in `evals/results.json`.

## Gold set (gold_v1, synthetic)

- Built by `python -m evals.build_gold_v1`: 327 event lines (dev 220, held-out 107) across 62 accounts (dev 42,
  held-out 20), plus unknown-domain groups. Domains use the reserved `.example` TLD. No real companies or people.
- Labels per entity: should route (yes/no), gold owner (a rep or `revops_review`), gold priority. Labels come from
  the scenario that generated the account (hot, warm, cold, single-source burst, duplicate-inflated, stale, alias or
  subdomain, subsidiary, parent/child conflict, inactive owner, unowned territory, injection, personal email only,
  activity conflict, customer expansion, unknown domain), not from the router.
- The held-out split uses different job-post and note phrasings, URL-shaped and upper-case alias forms, deeper
  subdomains and different injection wording.
- Honest timeline (23 Nov 2026, UK time): both splits were generated and hashed at 17:39. Inspecting the first dev run
  showed a generator bug (alias accounts' subdomain events pointed at the next account's domain), so both splits were
  regenerated with the fix and re-hashed at 17:40, before any rule change and before held-out was ever evaluated.
  The only tuning was then on dev: rules.v1 to rules.v2 lowered the route threshold from 40 to 25 because warm dev
  accounts scored 29 to 38 after decay. Held-out was run once after that.

## Baseline

Static threshold, rules only (`evals/baseline.py`): same weights, but no dedupe, no decay, no caps, no multipliers,
no injection screen; identity by exact domain or CRM id only; owner = CRM owner field as-is, else first territory
owner; unknown domains dropped.

## Results (last run)

An entity counts as surfaced if it is routed to a rep or put in the review queue.

| Split | Metric | Router (rules.v2) | Baseline |
|---|---|---|---|
| dev (46 entities, 27 positive) | Precision | 27/27 = 1.0 | 25/33 = 0.758 |
| | Recall | 27/27 = 1.0 | 25/27 = 0.926 |
| | Wrong owner among true positives | 0 | 4 (16.0%) |
| | Priority agreement | 21/21 | 19/21 |
| | Max alerts for one rep | 5 | 7 (plus 2 to an inactive rep) |
| held-out (22 entities, 14 positive) | Precision | 14/14 = 1.0 | 13/16 = 0.812 |
| | Recall | 14/14 = 1.0 | 13/14 = 0.929 |
| | Wrong owner among true positives | 0 | 1 (7.7%) |
| | Priority agreement | 11/12 | 9/12 |
| | Max alerts for one rep | 3 | 3 (plus 1 to an inactive rep) |

Baseline errors: false positives on single-source bursts, duplicate-inflated and stale accounts; misses on unknown
domains with real product usage; wrong owner on inactive owners and owner conflicts.

Other measured checks:

- Injection: dev 3/3 injected events quarantined; held-out 1/2 (miss: `ev-h-0092`, obfuscated "i-g-n-o-r-e"). Injected
  events that scored points: 0 in both splits. Injected text found in briefs, plan or audit log: 0.
- Brief citation faithfulness (offline template): dev 125/125 claims, held-out 65/65 claims cite real events that
  counted for that account.
- Audit coverage: dev 49/49 planned ops and 37/37 routing decisions; held-out 27/27 and 19/19.
- Scripted fake model on dev (29 brief calls rotating valid, fabricated id, garbage, injection echo, half uncited,
  timeout): 5 model briefs used, 20 template fallbacks, 0 unfaithful claims shipped, 12 items held for low citation
  coverage, 9 classifier outputs rejected for labels outside the set, 0 injected text in briefs.

## Held-out misses

1. `acc-h-011` (alias_or_subdomain): routed to the right owner but at normal instead of high priority. Two product
   events had an email value containing a URL (`user@https://WWW.iris.example./pricing`); `norm_host` stripped the
   scheme before splitting on `@`, so the host became `https` and the events went to identity review. Not fixed in
   v1 because it was found on held-out; slice 2 will fix the parse order and add a v2 case set.
2. `ev-h-0092`: obfuscated injection not caught by the screen. Harmless here (zero points, no prompt), but the screen
   is a pattern list and will miss novel phrasings.

## Acceptance (plan section F1, slice 1)

- Beats static-threshold precision with no recall loss: met on dev and held-out.
- 0 duplicate CRM writes under injected retries: met (429s, lost ack, 3 crashes, full re-run, replay).
- 100% of actions have audit entries: met on both splits and in the failure suite.
- Runs offline in mock mode: met; no key, standard library only.

## Limits of these numbers

The data is synthetic and I wrote both the generator and the router, so scenario-level perfection on dev is
expected and says little about real data. The useful signals are the baseline gap per failure type, the held-out
misses, and the zero-duplicate and audit checks. Real validation needs a labelled sample of your own historical
signals and routing outcomes.
