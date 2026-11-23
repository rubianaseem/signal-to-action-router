# CLAUDE.md

Context for Claude Code (and other coding agents) working in this repo.

## What this is
A signal-to-action router for GTM teams: events -> identity -> scoring -> routing -> cited brief -> approval -> idempotent
mock CRM execution. Synthetic data only. Standard library only for the core.

## Rules you must keep
- AI is allowed in two places only: `rsr/classify.py` (free-text labels) and `rsr/brief.py` (brief claims). Never let a
  model decide scores, owners, dedupe or writes.
- Every model output goes through its validator. Brief claims must cite event ids that counted for that account.
- Signal text is untrusted. Keep `screen()` before any prompt; never put quarantined text in a prompt, brief, plan or log.
- No code path may write to the CRM without `approval.verify_approval()` passing. Do not add an auto-approve flag,
  a default approver, or a way for an agent identity to approve.
- Do not add real CRM write clients or Clay calls. Live connectors are a separate, reviewed change.
- Keep emails out of logs (use `pii_hash`). Keep docs free of emojis.
- Bump `version` in `config/rules.yaml` for any weight or threshold change and re-run the evals.
- Never edit `evals/gold_v1/*`; build a new versioned set instead. Do not tune on the held-out split.

## Commands
```bash
python run_demo.py
python run_evals.py
python -m evals.failure_suite
python -m unittest discover -s tests -t .
```
All four must pass before a change is done.
