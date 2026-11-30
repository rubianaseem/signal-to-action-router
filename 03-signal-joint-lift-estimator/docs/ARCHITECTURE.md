# ARCHITECTURE

Status labels used in this repo: proposed / implemented / tested locally / integrated / production-proven. Everything below is **implemented and tested locally on synthetic data** unless marked otherwise. Nothing is integrated with a live CRM.

## Operator workflow

A RevOps or GTM engineering owner runs this once a month (or after a pricing or packaging change):

1. Pull last quarter's routed actions and CRM task activity (export, or the read-only connector).
2. `python agent.py run` proposes per-segment attribution windows and a new weight set from one joint model, and backtests it on a held-out time split.
3. `python agent.py show` prints the change report; the review queue lists every weight and window change, each held weight and why, and data-fix tasks (accounts with unusable employee counts, quarantined notes).
4. A named human approves the exact SHA-256 of `change_set.json`. `python agent.py release` writes `rules.v4.yaml` and `windows.v1.yaml` locally.
5. The human applies them in HubSpot or Salesforce (scoring properties, report filters) through their normal change process. This repo never writes to a CRM.

## Pipeline

```
 HubSpot / Salesforce (read-only contract, fixtures today)        exports (CSV)
        | allowlist, throttle, 429 Retry-After, slice + dedupe        |
        v                                                             v
 jle/connector_contract.py --> activity rows ----------> sofl/ingest.py (slice 2, vendored)
                                                              | dead letters (bad ids, unknown domains, future dates)
 accounts.csv (messy employee counts) --> jle/segments.py segment_of()  SMB / MID / ENT / UNKNOWN
                                                              v
                     jle/segments.py propose_windows()  <-- mature cohort, capture curve per segment
                         (calls sofl/attribution.py once per candidate window)
                                                              v
                     jle/segments.py attribute_by_segment()  (sofl/attribution.py per segment)
                                                              v
         +--------------------------------+------------------------------------+
         | jle/joint.py  IPW ridge logistic, robust SE, VIF | sofl/lift.py marginal (reference only)
         +--------------------------------+------------------------------------+
                                                              v
                     jle/joint_reweight.py  rules.v4 candidate (capped, held on VIF / thin evidence)
                                                              v
                     sofl/backtest.py on data/heldout (hash-locked)  -> gate
                                                              v
                     jle/changeset.py  change_set.json + review_queue.json + trace.jsonl + audit.jsonl
                                                              v
                     jle/approval.py  named human, exact SHA-256, TTL  ->  release (local files only)

 rep notes (blank task status) --> jle/notes_v2.py: screen -> rules v2 -> [optional model -> sofl validator -> disagreement rule]
                                                  -> notes_report.json + review queue
```

## AI versus deterministic

| step | how | why |
|---|---|---|
| segment parse, windows, attribution, joint fit, re-weighting, gate, approval, release | deterministic Python | these change routing and reported pipeline; they must be reproducible and auditable |
| rep-note classification | rules v2 by default; optional Claude behind a verbatim-quote validator and a disagreement rule | messy text is where a model helps; its answer can only fill an "unclear", never overrule a confident rule |
| connector | deterministic | read-only by allowlist |

## Hard controls (enforced in code, each tested)

- Held-out files and `accounts.csv` are hashed in `data/SPLIT.json`; the run refuses if they change.
- The change set pins candidate rules, windows, configs, slice 3 source and `VENDORED.sha256`; approval re-checks all of them.
- Approver must be a listed human; identities containing agent, bot, model, ci and similar tokens are refused.
- Gate failed or no holdout rows -> cannot approve. Approvals expire after 48 hours. No auto-approve flag exists.
- Notes with instruction-like or AI-addressed text are quarantined before any model call.
- The connector raises `ReadOnlyViolation` for any (method, path) not on its allowlist; the fixture server counts writes (always 0 in tests).

## Failure handling

Retries with exponential backoff (5xx), Retry-After honoured and capped (429), a retry budget, checkpoint after every page with byte-identical resume, slice re-read when a search total changes while paging, slice halving above the 10,000-result search cap, de-duplication across inclusive time slices, fail-closed staleness check, dead letters with reasons, deterministic change-set hash for replay. Model calls: retry then fall back to rules. See `outputs/failure_suite_report.md`.

## Observability

`outputs/run/trace.jsonl` (one JSON line per step: duration, counts, status), `audit.jsonl` and `approvals.jsonl` (hash-chained; emails hashed, note text never logged), `dead_letters.json` (note text withheld).
