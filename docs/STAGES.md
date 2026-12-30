# Pipeline stages and vendoring notes

This repository brings five stages of the signal-to-action system into one tree.

## How the stages connect

1. `01-revenue-signal-router`: ingests raw product, web, intent, and CRM events; deduplicates and resolves accounts deterministically; scores with versioned decay rules; drafts cited briefs; requires a named human to approve the plan SHA-256; executes idempotently against a mock CRM with crash recovery and hash-chained audit logs.
2. `02-signal-outcome-feedback-loop`: joins routed actions with downstream CRM outcomes, measures lift with holdout and explore arms, and proposes capped rule updates that cannot be approved if a held-out backtest fails.
3. `03-signal-joint-lift-estimator`: estimates joint lift when multiple signals co-occur, fits per-segment attribution windows, and defines a read-only HubSpot and Salesforce connector contract tested against local HTTP fixtures.
4. `04-signal-label-review-eval`: builds blind rep-note labelling packets, computes agreement scores and adjudication records, and evaluates a model lane against deterministic rules with cost, latency, calibration, and prompt-injection gates.
5. `05-signal-assignment-ledger`: turns scored signals into day-by-day rep assignments handling named accounts, parent-child hierarchy conflicts, out-of-office backups, per-rep alert budgets, open-task merges, and deterministic replay.

## Vendoring

Stages 03, 04, and 05 include vendored copies of earlier stage modules (documented in each folder's `VENDORED.md` and `VENDORED.sha256`) so every folder runs standalone without cross-directory Python path setup.
