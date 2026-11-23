# Setup

## 1. Install (once)

```bash
git clone https://github.com/rubianaseem/revenue-signal-router.git
cd revenue-signal-router
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt    # standard library only; this installs nothing
```

Python 3.10 or newer. No API key, no network.

## 2. Run the sample, step by step

The sample files are synthetic: `sample_events.jsonl` (43 lines, including a duplicate, a replay with a new id,
stale events, a future date, an unknown type, a broken JSON line, personal emails, an unknown company and a prompt
injection) and `sample_accounts.csv` (10 accounts with aliases, a subsidiary, a parent/child owner conflict, an
inactive owner and an unowned account).

```bash
python agent.py plan --as-of 2026-11-23T09:00:00Z          # writes outputs/run/
python agent.py show                                        # plan hash, held items, review items
python agent.py approve --sha256 <hash from show> --approver rubia --held acct:acc-002 --as-of 2026-11-23T09:05:00Z
python agent.py execute --as-of 2026-11-23T09:06:00Z        # mock CRM only: outputs/run/crm_state.json
python agent.py execute --as-of 2026-11-23T09:07:00Z        # again: every op skipped, nothing written twice
python agent.py verify                                      # hash chains
```

Try the refusals: `--approver claude-agent`, a shortened hash, or `--approver sdr-manager --held acct:acc-002`.
Edit `outputs/run/crm_upsert_plan.json` after approving and `execute` refuses.

`--as-of` fixes "now" so the sample's dates stay fresh; omit it on real data.

## 3. Optional: Claude

```bash
pip install -r requirements-optional.txt
cp .env.example .env      # add ANTHROPIC_API_KEY, then: export $(grep -v '^#' .env | xargs)
python agent.py plan
```

Claude then classifies free-text signals and drafts briefs. Every output is validated; failures fall back to the
offline versions and are logged as `model_fallback`. The live API path has not been tested by me; the evals use a
scripted fake model.

## 4. Real data sources (read-only exports)

1. **Accounts**: export HubSpot companies or a Salesforce Account report with id, name, domain, any alias domains,
   parent id, owner id, region, segment, ICP tier and lifecycle. Rename columns to the contract in docs/ARCHITECTURE.md.
   If parents are missing, run my account-hierarchy-agent first.
2. **Events**: export product events (PostHog, Segment), website visits (your visitor identification tool), intent
   (your provider's CSV), CRM activities (meetings, replies, notes) and job posts, and convert each row to one JSON
   line with a stable `event_id` from the source system.
3. **Owners**: copy your assignment rules into `config/owners.yaml` in the same order; mark people who left as
   `active: false`.
4. Set `RSR_PII_SALT` before running on real emails.
5. Run `plan`, review, approve, then make the changes in your CRM yourself. `execute` only writes to the local mock.

## 5. Extending with coding agents

Cursor, Claude Code, Codex CLI or Grok all work from the repo root; they read CLAUDE.md and AGENTS.md. Useful prompts:

- "Add a signal type `g2_comparison_visit` with weight 12 and cap 24, bump the rules version, add a unit test, run all checks."
- "Write a connector that turns a PostHog events CSV into events.jsonl following docs/ARCHITECTURE.md."
- "Add a v2 gold set for the held-out parse miss described in docs/EVALUATION.md without editing gold_v1."

Ask the agent to run the four commands in CLAUDE.md before it says it is done.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| Every account shows `none` with "below route threshold" | your events are old relative to now; pass `--as-of` or check `stale_after_days` |
| `REFUSED: hash does not match` | you re-ran `plan`; run `show` and approve the new hash |
| `REFUSED: approval expired` | approvals last 24 hours; approve again |
| Many `unknown_domain` rows in identity_review.csv | add alias domains to accounts.csv, or check the domain column |
| `YamlError: tabs are not allowed` | indent config files with spaces |
| Held items not written | name them with `--held acct:<id>` as an approver with `may_approve_held` |
| Dead-lettered op | fix the cause, then `python agent.py replay --event-id <id>` |
