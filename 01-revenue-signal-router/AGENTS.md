# AGENTS.md

Instructions for coding agents (Cursor, Claude Code, Codex CLI, Grok and others).

- Read CLAUDE.md first; the same rules apply to every agent.
- Layout: `rsr/` (pipeline modules), `config/` (versioned rules, owners, approvers), `evals/` (gold set, baseline,
  harness, failure suite, scripted model), `tests/` (unittest), `docs/`, `outputs/demo/` (committed demo run).
- Definition of done: the four commands in CLAUDE.md pass; `outputs/eval_report.md` regenerated; README stays under
  900 words; numbers in docs match the latest run.
- Safe extension points: new signal types (rules.yaml + classify labels), new territory rules, new connectors that
  produce `events.jsonl` and `accounts.csv`, a real CRM client that implements `MockCRM.apply()` behind the same executor.
- Not allowed without the repo owner's explicit approval: real CRM writes, sends, Clay usage, weakening approval checks,
  editing gold_v1, committing secrets or `.env`.
