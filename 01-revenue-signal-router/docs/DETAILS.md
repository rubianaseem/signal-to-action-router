# Details: costs, stack swaps, customising, production gaps

## API cost assumptions (optional Claude path only)

Offline mode costs nothing. I have no access to any billing account; these are payload-size estimates, not bills.

| Call | When | Input (estimate) | Output (estimate) |
|---|---|---|---|
| Free-text classification | each job post, CRM note or form message that passes the injection screen | 150 to 400 tokens | under 60 tokens |
| Account brief | each surfaced account | 200 to 600 tokens (ids, types, ages, points only) | under 300 tokens |

A run with 100 surfaced accounts and 300 free-text signals is roughly 400 calls. Multiply by your model's current
per-token price. Retries (up to 3 per call) can add calls during rate limiting. Scoring, routing and execution never
call a model.

## Stack-swap table

| Layer here | Swap for | Notes |
|---|---|---|
| `events.jsonl` | Segment or RudderStack export, PostHog events, website visitor tool export, intent provider CSV, CRM activity export | map to the event contract in ARCHITECTURE.md; keep `event_id` stable from the source |
| `accounts.csv` | HubSpot companies export, Salesforce Account report | include aliases and Parent Account; my account-hierarchy-agent can fill parents |
| `owners.yaml` | Salesforce assignment rules, HubSpot rotation teams | the router is first-match like Salesforce rule entries; mirror your order |
| Mock CRM | HubSpot CRM API (companies, tasks), Salesforce REST (Account, Task) | keep the same approval check and idempotency key; HubSpot and Salesforce dedupe differently, so store keys yourself if the API has none |
| Optional Claude | another model behind `rsr/llm.py` | keep the validators |
| Audit log | BigQuery or Snowflake table (see my agent-decision-log) | keep the hash chain and PII hashing |
| CLI approval | Slack approval (see my hubspot-mcp-slack-approval-agent) or a ticket | bind to the plan hash |
| Runner | n8n schedule, GitHub Actions, cron, container (see my gtm-agent-docker-runtime) | plan on a schedule; approve; execute separately |

## Customise for your stack

- **Signals and weights**: edit `config/rules.yaml`, bump `version`, re-run `python run_evals.py` on your own labelled sample.
- **Territories**: edit `config/owners.yaml` rules in priority order; keep a catch-all last.
- **Approvers**: `config/approvers.json`. Use real names; add your automation identities to `blocked_identities`.
- **Free-text labels**: `rsr/classify.py` `LABELS` and `KEYWORDS`; add a weight for any new label in rules.yaml.
- **Personal domains**: `PERSONAL` in `rsr/identity.py`.

## How this runs today (and what production would add)

| Part | Status |
|---|---|
| Ingest, dedupe, identity, scoring, routing, plan, approval, audit | Implemented, tested locally on synthetic data |
| Offline template briefs and keyword classifier | Implemented, tested locally |
| Optional Claude classification and briefs with validators | Implemented, tested with a scripted fake model only, not the live API |
| Mock CRM execution with idempotency, checkpoint, dead letter, replay | Implemented, tested locally (fault injection) |
| HubSpot or Salesforce read connectors, real CRM writes, Slack approval | Proposed only (not integrated) |
| Production use | Not production-proven |

Production would add: read-only connectors with incremental sync; a real write client behind the same approval
check; per-rep notification; outcome feedback (did the rep act, did pipeline follow) to re-weight rules; the held-out
parse fix and a larger, real labelled sample; secrets in a vault; monitoring of alert volume per rep.
