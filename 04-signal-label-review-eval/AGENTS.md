# AGENTS.md

Instructions for coding agents (Codex CLI, Cursor, Grok and others). Slice 4 of Rubia Naseem's Signal-to-Action Router: a reviewed labelled sample of rep notes and a model-vs-rules
evaluation harness. Synthetic data only.

Rules for any change:
- Never add an auto-approve flag, a default approver or an environment variable that approves. Approvals are by a
  named human quoting the full SHA-256 of the reviewed file.
- Never let `lre/` or `agent.py` read `data/sim_truth.csv`. Only `evals/` may.
- Never edit `data/` files listed in `data/HELDOUT_LOCK.json` or `config/gate.json`; make new versions.
- Never edit vendored files (`jle/`, `sofl/`, `reference/`); `VENDORED.sha256` pins them.
- Never send note text, owner names or the API key to traces, logs or any host other than api.anthropic.com.
- Never present scripted model results as a real model's results.
- No CRM writes, sends, Clay calls or deletes. Outputs are local files.
- No emojis anywhere. README stays under 900 words.

Check after every change:
```bash
python -m unittest discover -s tests -t .
python -m evals.failure_suite
python run_evals.py
```
