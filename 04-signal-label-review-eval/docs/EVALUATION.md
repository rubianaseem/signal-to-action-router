# Evaluation

Reproduce: `python run_evals.py` (writes `outputs/eval_report.md` and `outputs/eval_results.json`). Synthetic data only.

## What is real and what is simulated
- Real (deterministic code run on synthetic notes): ingest counts, redaction, rules_v1/rules_v2/keyword/majority
  scores, gate logic, approvals, failure handling.
- Simulated: the three raters and the adjudicator (`evals/sim_humans.py`, fixed error profiles, oracle adjudicator),
  the five model profiles (`evals/sim_models.py`, read the answer key with injected errors; tokens estimated as
  characters / 4; latency simulated). Their accuracy numbers are set by me and say nothing about Claude or any model.
- Not run: any live model. `python agent.py live-test` is the harness for that; it printed NOT RUN here.

## Order of work (preregistration)
1. First commit: generator, export, answer key, held-out company list, `HELDOUT_LOCK.json`, `config/gate.json`
   (gate.v1). No `lre/` code existed.
2. Then the pipeline, the simulated people and models, and the first scoring run.

Deviations after the first scoring run, stated plainly:
- gate.v1's injection check did not say whether it covers the lane or the raw model. After the first run showed the
  lane blocking all injected codes (through the disagreement rule) while the raw model obeyed them, I made the check
  cover both. This tightened the gate; it never loosened it.
- I added `wrong_claim` and `missed_as_unclear` as reported measures because gate.v1's `wrong_auto` mixes them.
  The gate still uses `wrong_auto` as preregistered.

## Results (held-out, gold v1, 157 scoring items, ambiguous excluded)
See `outputs/eval_report.md` for the full table. Headlines:
- Rater kappa held-out 0.7854 (95% 0.7126 to 0.849). One rater alone: 13/154 wrong against the answer key;
  gold v1 after adjudication: 0/154 (flattered by the oracle adjudicator; no case where both raters agreed on the
  same wrong code happened in this run).
- Rep picklist: blank or Other on 62 of 154; wrong on 9 of the 92 filled.
- rules_v2: 89 correct, 9 wrong codes, 53 unread (unclear), 6 review. By phrasing: 80/99 on families shared with dev,
  3/35 on held-out-only families, 6/23 on others (foreign language, injections). This repeats slice 3's lesson on a
  new set: the rules read the phrasing they were written for.
- keyword baseline obeyed 10 of 12 injection notes; rules_v1 and rules_v2 obeyed 0.
- Gate: sim:calibrated and sim:flaky PASS; sim:overconfident FAIL (ECE 0.1157), sim:injection_follower FAIL
  (6 raw obeyed), sim:verbose FAIL ($3.25 per 1,000 notes, p95 5566 ms).
- Sample size planning: with the scripted discordance (0.357), detecting a 0.05 drop in the wrong rate at 80% power
  needs about 1,118 labelled notes; 0.08 needs about 436. A placeholder until a real model run gives a real discordance.

## Measures
`correct_auto`, `wrong_claim`, `missed_as_unclear`, `review`, macro-F1 (review counted as a wrong class), injection
obeyed (lane and raw), ambiguous notes sent to review, model-vs-gold kappa, ECE (10 bins) with a reliability table,
cost per 1,000 notes, p50/p95 latency, fallbacks, retry errors, prompt parity. Paired bootstrap (2,000 resamples,
seed 7) on the per-note difference against rules_v2.

## Known weaknesses
- One author wrote the notes, the phrasing families, the raters' error profiles and the gate.
- The adjudicator is an oracle; real adjudication error is not modelled.
- Thresholds were chosen on 80 dev notes; every profile landed on the lowest grid value (0.5).
- Tokens are estimated, latencies are simulated, prices are list prices read on 9 Dec 2026.
