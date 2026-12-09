# Setup

## 1. Virtual environment and sample run (no API key)
```bash
git clone https://github.com/rubianaseem/signal-label-review-eval.git
cd signal-label-review-eval
python3 -m venv .venv && source .venv/bin/activate      # Python 3.10+; nothing to pip install
python run_demo.py                                       # writes outputs/work/ and outputs/demo_transcript.txt
python run_evals.py                                      # writes outputs/eval_report.md and outputs/eval_results.json
python -m evals.failure_suite                            # writes outputs/failure_suite_report.md
python -m unittest discover -s tests -t .
```

## 2. Step by step with the CLI
```bash
python agent.py ingest                   # export -> redacted records; checks the held-out lock
python agent.py packets                  # outputs/work/packets/packet_<rater>.csv
# raters fill outputs/work/labels/labels_<rater>.csv (the demo uses: python -m evals.sim_humans labels)
python agent.py agree                    # kappa and outputs/work/disagreements.csv
# adjudicator fills outputs/work/adjudications.csv (demo: python -m evals.sim_humans adjudicate)
python agent.py adjudicate               # prints the gold candidate's SHA-256
python agent.py freeze --version v1 --approver "First Last" --sha <sha from adjudicate>
python agent.py eval --candidate rules_v2
python agent.py eval --candidate sim:calibrated       # scripted model; prints the proposal SHA-256
python agent.py approve --proposal outputs/work/proposal_sim_calibrated.json --approver "First Last" --sha <sha>
python agent.py release --proposal outputs/work/proposal_sim_calibrated.json
```

## 3. Optional: live model test
```bash
cp .env.example .env          # then put your key in .env, or export it in the shell
export ANTHROPIC_API_KEY=...  # never commit it
python agent.py live-test --n 20 --max-usd 0.05
```
It runs the lane on up to 40 held-out synthetic notes with Claude Haiku 4.5 (change `default_model` in
`config/model.json`), refuses to start if the preflight estimate exceeds the cap, stops calling when spend reaches it,
and writes `outputs/live/live_report.json` and traces. Without a key it writes `outputs/live/NOT_RUN.md`.

## 4. Real data source setup
1. Export tasks or call notes from HubSpot (Activities export) or Salesforce (Task report) with the columns in
   docs/DATA_CONTRACTS.md. Remove anything your data policy does not allow raters to see.
2. Make a new data folder, write its held-out company list, and lock it before you look at results:
   compute SHA-256 of the export and the list into `HELDOUT_LOCK.json` (see `evals/world_v4.py` for the shape), commit.
3. Write a new gate version in `config/gate.json` before scoring. Then run steps in section 2 with
   `python agent.py --data <folder> ingest --export <folder>/feedback_export.csv`.
4. Real raters fill the packet CSVs. Use people who did not write the rules.

## 5. Extending with Cursor, Claude Code, Codex CLI or Grok
Open the repo and point the assistant at CLAUDE.md or AGENTS.md first. Good first tasks: a new candidate in
`lre/evaluate.py`, a Label Studio export of packets, or reading the shadow release from slice 2. Ask it to run the
unit tests and the failure suite after every change, and never to add an auto-approve path.

## 6. Troubleshooting
- `does not match HELDOUT_LOCK.json`: the export or held-out list changed after the lock. Restore it or make a new lock.
- `BLOCKED: rater agreement kappa ... below 0.6`: revise docs/LABELLING_GUIDE.md and re-label (packets rebuild).
- `STALE`: the guide changed after packets were built; rebuild packets and re-label.
- `REFUSED: ... changed after review`: the file changed after you copied its SHA-256; review it again.
- `REFUSED: the gate failed`: read `outputs/work/eval_<candidate>.json` gate checks.
- `live-test: NOT RUN`: `ANTHROPIC_API_KEY` is not set in this shell.
