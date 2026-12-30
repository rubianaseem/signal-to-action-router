# AGENTS.md

Repo: slice 3 of the Signal-to-Action Router. Python 3.10+, standard library only.

## Layout
- `sofl/` slice 2, vendored unchanged (pinned by `VENDORED.sha256`). Do not edit.
- `jle/` slice 3: `segments.py` (segment parse, windows), `joint.py` (IPW ridge logistic), `joint_reweight.py`, `notes_v2.py` (only AI-touching step), `connector_contract.py` (read-only, fixtures), `changeset.py`, `approval.py`, `trace.py`.
- `evals/` synthetic world, fixtures, harness, failure suite, scripted fake model, locked note sets.
- `config/` policies; editing them changes the change-set hash on the next run.

## Commands
`python run_demo.py` | `python agent.py run|show|approve|release|verify-audit|notes|segments|sync` | `python run_evals.py` | `python -m evals.failure_suite` | `python -m unittest`

## Rules for agents working here
1. Deterministic code decides weights, windows, gates, approval and release. A model may only classify a note behind `sofl/disposition.validate` and the disagreement rule.
2. Never edit locked or vendored files (see CLAUDE.md). New evaluation data gets a new file and its own lock written before the code that uses it.
3. No CRM writes, no network calls in tests, no secrets in the repo. Connector changes must keep the allowlist and the write-refusal tests.
4. Report only numbers produced by the commands above. If a change does not beat the baseline, say so.
5. No emojis in docs. README stays under 900 words.
