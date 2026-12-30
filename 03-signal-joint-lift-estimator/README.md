# signal-joint-lift-estimator

**When signals arrive together, measuring each one on its own gives the passenger credit for the driver. This repo measures them together, gives each segment its own attribution window, and still lets a human sign off every change.**

Built by Rubia Naseem, GTM Engineer (12+ yrs CRM/RevOps, HubSpot & Salesforce).

Slice 3 of my Signal-to-Action Router. [Slice 1](https://github.com/rubianaseem/revenue-signal-router) routes signals; [slice 2](https://github.com/rubianaseem/signal-outcome-feedback-loop) re-weights them from rep outcomes, one signal at a time. Slice 2 is vendored here unchanged and hash-checked.

## The problem

Pricing-page visits arrive with demo requests and competitor research, so they inherit their companions' conversion rate. Enterprise opportunities often land after a 14-day window closes and get scored as misses.

> "A single global window will be wrong for every segment simultaneously if your enterprise and SMB cycles differ substantially." ([ORM, attribution window](https://orm-tech.com/glossary/attribution-window/))

> "If you add or drop a single row, the coefficient on a collinear predictor can swing or flip sign." ([DataCamp, logistic regression assumptions](https://www.datacamp.com/tutorial/logistic-regression-assumptions))

## What it does

- Fits one inverse-propensity-weighted ridge logistic model across all signal types (ICP tier and segment as controls), with robust intervals and a variance-inflation check that holds a weight rather than guess.
- Proposes an attribution window per segment from a mature cohort, so open deals are never counted as losses. Segment is parsed from messy employee counts; ambiguous bands stay UNKNOWN.
- Writes `rules.v4` and `windows.v1` as one capped change set, gated on a held-out split hashed before tuning.
- Reads free-text rep notes with notes v2: shorthand expansion, clause order, negation, and a screen for text addressed to an AI.
- Defines a read-only HubSpot and Salesforce connector contract, tested against a local fixture server.

## Where each step runs

1. GitHub stores the code, synthetic data and docs.
2. Your terminal (or Cursor's) runs everything: `python agent.py run`.
3. Optional: with `ANTHROPIC_API_KEY` set, Claude classifies notes, through `jle/notes_v2.py` only. The validator and the disagreement rule decide what counts.
4. In real tools, a human applies the released rules and windows to HubSpot or Salesforce scoring and reporting. This agent does no writes: output is local files under `outputs/`.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate   # nothing to install offline
python run_demo.py                 # segments, notes, run, refused agent approval, human approval, release, connector
python run_evals.py                # every number below (about 90 seconds)
python -m evals.failure_suite      # 35 failure injections
python -m unittest                 # 28 tests
```

## Example output

```
run run-fc3eee7cf36e  gate=PASSED  weights_changed=6  windows={'SMB': 14, 'MID': 28, 'ENT': 49, 'UNKNOWN': 49}  review_items=13
REFUSED: 'grok-bot' looks like an agent or service identity; approval needs a named human
```

Held-out split, scored against the simulator's eventual outcome (synthetic):

| ruleset | AUC | gain vs rules.v2 (95% interval) |
|---|---|---|
| rules.v2 | 0.7839 | |
| slice 2 marginal, 14-day window | 0.7920 | +0.0081 (-0.0067 to +0.0189) |
| joint, 14-day window | 0.8074 | +0.0235 (+0.0155 to +0.0325) |
| joint + per-segment windows (this repo) | 0.8106 | +0.0267 (+0.0167 to +0.0367) |
| raw-conversion re-weight | 0.7362 | -0.0477 |

Across 10 other synthetic worlds it beat slice 2's proposal in 9 and passed its gate in 9. Honest reading: the joint estimator does the work. Per-segment windows cut missed late opportunities in held-out labels from 118 to 42 of 382, but one data-driven 28-day window got 40, and windows added no ranking gain over the joint model alone (4 of 10 worlds). Enterprise-only AUC did not improve. Notes v2 scored 37/40 on a held-out set I wrote before it, but 4/10 and 23/32 on slice 2's older sets: it fits my own phrasing. Details: [docs/EVALUATION.md](docs/EVALUATION.md).

## Guardrails and human in the loop

- Approval is bound to the SHA-256 of `change_set.json`, which pins candidate rules, windows, configs and source. Any edit voids it.
- Named humans only; agent, bot and service identities are refused. 48-hour expiry, hash-chained approvals log, no auto-approve flag.
- A failed held-out gate, or no holdout rows, means nothing can be approved.
- Injected notes are quarantined before any model call. A model answer that disagrees with a confident rule goes to the review queue.
- The connector refuses anything off its read-only allowlist before sending.

## How this runs today (and what production would add)

Status: implemented and tested locally on synthetic, author-written data. The connector is tested against fixtures, not a live portal; the Claude path with a scripted fake model only. Production needs read-only OAuth scopes, a real labelled sample of notes and outcomes, a holdout agreed with sales leadership and PR-based release. See [docs/DETAILS.md](docs/DETAILS.md).

## More links

[revenue-signal-router](https://github.com/rubianaseem/revenue-signal-router) (slice 1) | [signal-outcome-feedback-loop](https://github.com/rubianaseem/signal-outcome-feedback-loop) (slice 2) | [SETUP.md](SETUP.md) | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/DATA_CONTRACTS.md](docs/DATA_CONTRACTS.md) | [docs/SOURCES.md](docs/SOURCES.md) | [VENDORED.md](VENDORED.md)
