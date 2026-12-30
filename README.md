> This project now lives in https://github.com/rubianaseem/gtm-engineering

# Signal-to-Action Router

[![CI](https://github.com/rubianaseem/signal-to-action-router/actions/workflows/ci.yml/badge.svg)](https://github.com/rubianaseem/signal-to-action-router/actions/workflows/ci.yml)

An end-to-end GTM signal routing system covering event ingestion, decay scoring, hash-bound human approval, outcome feedback, joint lift estimation, rep-note evaluation, and day-by-day rep assignment. Every stage runs offline on Python 3.10+ using the standard library only; no API key is required.

This repository consolidates five related repositories into one pipeline while preserving each component's full commit history.

## Quick start

```bash
git clone https://github.com/rubianaseem/signal-to-action-router.git
cd signal-to-action-router
python3 -m venv .venv && source .venv/bin/activate

# Run stage 1: core signal ingestion, scoring, approval gate, and fault-injected mock CRM execution
cd 01-revenue-signal-router && python run_demo.py

# Run stage 5: day-by-day assignment ledger with out-of-office cover and alert budgets
cd ../05-signal-assignment-ledger && python run_demo.py

# Run all 146 unit tests across all five stages
cd .. && python scripts/run_tests.py
```

## Demo

![Terminal demo of signal routing, approval gates, and fault recovery](docs/demo.gif)

## Architecture

Signals enter through ingestion and deterministic scoring, flow to day-by-day assignment under human approval, and feed rep outcomes and notes back into reviewed rule updates.

```mermaid
flowchart LR
    S[Raw Signals] --> R1[01 Signal Router]
    R1 --> R5[05 Assignment Ledger]
    R5 --> CRM[Mock CRM and Tasks]
    CRM --> OUT[Rep Outcomes and Notes]
    OUT --> R2[02 Outcome Feedback Loop]
    OUT --> R3[03 Joint Lift Estimator]
    OUT --> R4[04 Label Review and Eval]
    R2 --> RULES[Approved Rule Updates]
    R3 --> RULES
    R4 --> RULES
    RULES --> R1
```

## Repository layout

Start with `01-revenue-signal-router` to see the core routing and approval loop, then explore stages 02 through 05. Later stages vendor the earlier modules they depend on so each directory remains runnable on its own.

| Folder | Role in pipeline | Demo | Evals | Tests |
|---|---|---|---|---|
| `01-revenue-signal-router` | Identity resolution, decay scoring, cited briefs, SHA-256 approval, idempotent mock CRM writes | `python run_demo.py` | `python run_evals.py` | 35 |
| `02-signal-outcome-feedback-loop` | Outcome attribution, holdout and explore arms, backtest-gated rule diffs | `python run_demo.py` | `python run_evals.py` | 37 |
| `03-signal-joint-lift-estimator` | Joint signal lift, per-segment attribution windows, read-only CRM connector contract | `python run_demo.py` | `python run_evals.py` | 28 |
| `04-signal-label-review-eval` | Blind labelling packets, inter-rater agreement, adjudication, model-vs-rules eval harness | `python run_demo.py` | `python run_evals.py` | 27 |
| `05-signal-assignment-ledger` | Named accounts, hierarchy conflicts, out-of-office backups, alert budgets, replayable ledger | `python run_demo.py` | `python run_evals.py` | 19 |

See [docs/STAGES.md](docs/STAGES.md) for data contracts, approval rules, and per-stage evaluation notes.

## Measured results (synthetic data)

All numbers below are measured on synthetic, author-labelled datasets with no live CRM or model calls:

- Stage 1 (`cd 01-revenue-signal-router && python run_evals.py`, dev split, 46 entities): precision 1.00 (27/27) and recall 1.00 (27/27) vs static-threshold baseline precision 0.758 (25/33) and recall 0.926 (25/27); wrong owner 0% vs 16.0%; brief citation faithfulness 125/125 claims.
- Stage 5 (`cd 05-signal-assignment-ledger && python run_evals.py`, held-out split, 260 labelled decisions): exact action and assignee 260/260 vs 88/260 for baseline; alerts to inactive or out-of-office reps 0 vs 59; duplicate CRM effects under injected crashes and 429 retries 0 vs 32; snapshot replay 226/226 identical.

## Running tests

```bash
python scripts/run_tests.py
```

Runs each stage's unit test suite (146 tests total, offline, no API key).

## Limitations

- All accounts, events, rep notes, and outcomes are synthetic.
- CRM execution targets a local mock store and fixture servers, not a live HubSpot or Salesforce portal.
- Optional Claude API paths are tested with scripted fake models unless `ANTHROPIC_API_KEY` is set and optional dependencies are installed.
- Held-out evaluation results verify policy compliance on synthetic scenarios, not production conversion lift.

## License

MIT. See [LICENSE](LICENSE).
