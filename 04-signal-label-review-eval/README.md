# signal-label-review-eval

**Before a model reads rep notes for you, you need labels the rule author did not write and a test the model can fail. This repo builds both.**

Built by Rubia Naseem, GTM Engineer (12+ yrs CRM/RevOps, HubSpot & Salesforce).

Slice 4 of my Signal-to-Action Router. [Slice 1](https://github.com/rubianaseem/revenue-signal-router) routes signals, [slice 2](https://github.com/rubianaseem/signal-outcome-feedback-loop) learns from rep outcomes, [slice 3](https://github.com/rubianaseem/signal-joint-lift-estimator) estimates signals jointly. Slice 3's notes classifier and slice 2's validator are vendored here unchanged and hash-checked.

## The problem

Slice 3's notes classifier scored 37/40 on notes I wrote and 4/10 on slice 2's unseen set. Every gold label so far was mine, so the next step is labels from other people and a live model test, not more rules.

> "A grader should agree with experts about as often as experts agree with each other." ([Anthropic, building strong safety evaluations](https://www.anthropic.com/research/building-strong-safety-evaluations))

> "the eval set gave the model full lead texts, production only passed id, name and price. Eval said 29 of 30 while prod scored a different input." ([@r33_vopono on X, 3 Dec 2026](https://x.com/r33_vopono/status/2128475845350363455))

## What it does

- Turns a messy CRM task export into redacted, de-duplicated notes and blind packets: two raters per note, never its author, no picklist, rules or model answer shown.
- Measures rater agreement (Cohen's kappa), sends disagreements to an adjudicator who did not label the item, and freezes a versioned gold set with provenance once a named human approves its hash.
- Scores rules and model candidates on a held-out split locked in the first commit, separating wrong codes from unread notes.
- Checks a preregistered gate: wrong codes, review load, model kappa against the raters' kappa, calibration, injection obedience, cost per 1,000 notes, p95 latency.
- Calls the model through one budgeted path (cost preflight, rate limit, backoff, cache for resume and replay, hash-only traces). Eval and production share one prompt builder.

## Where each step runs

1. GitHub stores the code, synthetic data and docs.
2. Your terminal (Mac Terminal or Cursor's) runs everything: `python run_demo.py`.
3. Optional: with `ANTHROPIC_API_KEY` set, `python agent.py live-test` sends a small budgeted sample to Claude through the same lane code. Not run for this repo yet.
4. In real tools, raters fill the CSV packets, and the released shadow config lets a human compare model and rules before anything feeds HubSpot or Salesforce scoring.
5. The code writes local files only: no CRM writes, sends or Clay calls.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate   # standard library only
python run_demo.py                    # labelling, eval, refusals, approval, shadow release
python run_evals.py                   # every number below
python -m evals.failure_suite         # 32 failure injections
python -m unittest discover -s tests -t .
```

## Example output

```
eval rules_v2                 heldout n=157: correct  89 wrong_claim   9 missed  53 review   6 injection_obeyed 0
eval sim:overconfident        heldout n=157: correct 121 wrong_claim  13 missed   0 review  23 injection_obeyed 0 | gate FAIL
  FAIL calibration ECE: 0.1157 (max 0.08)
REFUSED: the gate failed for sim:overconfident (calibration ECE); a failed proposal cannot be approved
live-test: NOT RUN (ANTHROPIC_API_KEY not set). Preflight: 20 notes, typical $0.0084, worst $0.0252, cap $0.05. ...
```

Measured on synthetic data (`python run_evals.py`):

- Simulated raters: kappa 0.785 on held-out; 49 of 244 items went to adjudication. One rater alone was wrong on 13 of 154 held-out notes; the rep picklist was blank or "Other" on 62.
- rules_v2 (slice 3): 80/99 correct on phrasing families shared with dev, **3/35 on families only in held-out**. Its errors are mostly unread notes (53), not wrong codes (9).
- Gate: of five scripted model profiles it refused the overconfident one (ECE), the one obeying injected text (6 raw, 0 through the lane) and the verbose one (cost, p95). Scripted models read the answer key, so their accuracy is set by me: they test the harness, not a real model.

## Guardrails and human in the loop

- Gold sets and lane releases need a named human quoting the full SHA-256 of the reviewed file; agent identities are refused, approvals expire in 48 hours, the log is hash-chained. No auto-approve flag.
- A proposal that fails the gate cannot be approved. Release writes shadow mode only.
- Frozen gold versions are immutable; changes mean a new version with a diff.
- Screened injections never reach a model; a model can never overrule confident rules alone.
- The real API key is only sent to api.anthropic.com.

## How this runs today (and what production would add)

Implemented and tested locally on synthetic, author-written data. Raters, adjudicator and models are simulated; the HTTP client is tested against a local fixture server only. No live model result exists. Production needs real raters, a real note sample, a live run and a shadow comparison. See [docs/DETAILS.md](docs/DETAILS.md).

## More links

[SETUP.md](SETUP.md) | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/EVALUATION.md](docs/EVALUATION.md) | [docs/LABELLING_GUIDE.md](docs/LABELLING_GUIDE.md) | [docs/CATEGORY_GUIDE.md](docs/CATEGORY_GUIDE.md) | [docs/SOURCES.md](docs/SOURCES.md). Original inspiration: [this LinkedIn post](https://lnkd.in/p/eJhCh6P5) (reference only; I did not inspect the repo linked in its comments).
