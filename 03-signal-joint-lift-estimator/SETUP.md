# SETUP

## 1. Environment (no API key needed)
```bash
git clone https://github.com/rubianaseem/signal-joint-lift-estimator.git
cd signal-joint-lift-estimator
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt   # empty on purpose: standard library only
```
Python 3.10 or newer.

## 2. Sample run
```bash
python run_demo.py                 # full offline walkthrough, writes outputs/demo_transcript.txt
python agent.py run                # change set in outputs/run/
python agent.py show               # report + the exact approve command
python agent.py approve --approver demo.reviewer --sha256 <hash from show>
python agent.py release            # outputs/run/released/rules.v4.yaml and windows.v1.yaml
python agent.py verify-audit
python agent.py notes --file sample_rep_notes.csv
python agent.py segments --file sample_accounts.csv
python agent.py sync --flavour hubspot --cap 60          # connector contract against the fixture server
python agent.py sync --flavour hubspot --crash-after-pages 3 && python agent.py sync --flavour hubspot   # crash, then resume
python run_evals.py && python -m evals.failure_suite && python -m unittest
```
`demo.reviewer` is a synthetic approver for the sample. Add yourself to `config/approvers.json` for real use; identities containing bot, agent, model, ci and similar tokens are always refused.

## 3. Optional model path
```bash
pip install -r requirements-optional.txt
cp .env.example .env   # then set ANTHROPIC_API_KEY in your shell, not in a committed file
export ANTHROPIC_API_KEY=...
python agent.py notes --file sample_rep_notes.csv
```
The model only classifies notes. Its answer must quote the note verbatim and is sent to review when it disagrees with a confident rule. The evals never use a live model; the reported model numbers come from a scripted fake.

## 4. Real data sources
- Exports: put `accounts.csv` (with `employees`), routed actions and task activity in the column layouts in `docs/DATA_CONTRACTS.md`, then build your own split and lock it (copy `evals/build_fixtures_v3.py` as a pattern: hash the held-out files before running anything that tunes).
- HubSpot: a private app with read scopes for tasks and companies. The connector contract expects CRM search on tasks and companies and batch association reads; wire your HTTP client into `Transport` in place of the fixture server. Keep the allowlist.
- Salesforce: a connected app with a read-only integration user; SOQL on Task and Account; page with `nextRecordsUrl`.
None of this live wiring is implemented here; only the contract is tested.

## 5. Extending with Cursor, Claude Code, Codex CLI or Grok
Open the repo and point the assistant at `AGENTS.md` (Claude Code also reads `CLAUDE.md`). Good first tasks: add your segment boundaries, add a status mapping, add held-out notes. Ask it to run `python -m unittest` and `python -m evals.failure_suite` before proposing a change. It must not edit `sofl/` (vendored) or the locked held-out files, and must not add an auto-approve path.

## 6. Troubleshooting
| symptom | cause | fix |
|---|---|---|
| `REFUSED: heldout/... changed after the split was hashed` | a held-out file or `accounts.csv` was edited | restore it from git, or build and lock a new split |
| `REFUSED: ... looks like an agent or service identity` | approver id contains bot, agent, ci... | approve as a named human listed in `config/approvers.json` |
| `REFUSED: ... changed since the run` | code or config edited after `run` | re-run, review again, approve the new hash |
| `test_vendored_files_unchanged` fails | something edited `sofl/` | revert; fix upstream in slice 2 |
| `StaleSource` from sync | newest record older than 48 hours | check the source sync, or pass a wider window knowingly |
| no model output with a key set | `anthropic` not installed or call failed | install optional requirements; failures fall back to rules by design |
