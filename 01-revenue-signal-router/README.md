# Revenue Signal Router

**Turns product, web, intent and CRM signals into routed, explained actions. Each account is resolved deterministically and scored by versioned rules. Its brief cites the exact events behind it, and nothing reaches the (mock) CRM until a named person approves the plan's SHA-256.**

Built by Rubia Naseem, GTM Engineer (12+ yrs CRM/RevOps, HubSpot & Salesforce).

Status: implemented and tested locally on synthetic data (slice 1 of my GTM Engineering flagship). No live CRM connector yet.

## The problem

Product, web, intent and CRM signals land in different tools. Reps get a flood of alerts or none, and nobody can say why an account was routed or a signal ignored. I have built product activation and signal-triggered routing agents in production at Speechmatics and Six & Flow. This version explains every decision, can be replayed and is measured against a baseline.

Ownership is where routing quietly breaks, and the platforms document it:

- Salesforce assignment rules: "When a match is found, Salesforce assigns the item and stops evaluating the rule entries for that item." Users in a rule entry "cannot be marked “inactive”". ([Help](https://help.salesforce.com/s/articleView?id=creating_assignment_rules.htm&language=en_US&type=5))
- HubSpot: "Deactivated users or users who no longer have a paid seat will show in routing rules with a red border and will not be included in assignments." ([KB](https://knowledge.hubspot.com/workflows/assign-and-rotate-record-owners-using-workflows))
- "The alerts were set up. They were wired to someone who had changed roles." ([@kevintpayne on X](https://x.com/kevintpayne/status/2116960969197031639))

## What it does

- **Ingests and dedupes** by event id and content hash. Malformed or future-dated rows go to a dead letter; stale events score zero.
- **Resolves identity without guessing**: CRM id, domain, alias, subdomain, parent/child. Personal emails and unknown domains go to review.
- **Scores with versioned rules** (`config/rules.yaml`): weights, 14-day half-life decay, caps per signal and per account, and at least two distinct signal types.
- **Uses AI for two jobs only**: classifying free-text signals and writing the brief. Every claim must cite real event ids. Without a key, deterministic fallbacks do both.
- **Routes like assignment rules**: active owner, then parent's owner, then ordered territory rules with capacity. Inactive owners and conflicts go to review.
- **Executes an approved plan idempotently** against a mock CRM, with checkpoints, Retry-After, and a dead letter replayable by event id. The audit log is hash-chained with PII hashed.

## Where each step runs

1. **GitHub** stores the code, configs, synthetic samples and the gold set.
2. **Your terminal** (Mac Terminal or the Cursor terminal) runs `agent.py` on exported events and accounts. No API key needed.
3. **Optional Claude** runs through the same code to classify free text and draft briefs. Output that fails validation is replaced by the offline version.
4. **You review** `routed_actions.csv`, `briefs/` and `approval_queue.json`, then approve the plan hash. You then create the tasks or owner changes in HubSpot or Salesforce yourself.
5. **The agent performs no writes to real tools.** "Execute" writes to a local JSON mock CRM. There are no CRM API calls, no sends and no Clay.

## Guardrails and human in the loop

- Nothing executes without a named human in `config/approvers.json` approving the full SHA-256 of `crm_upsert_plan.json`. Agent, model and service identities are refused. Approvals expire after 24 hours, editing the plan voids them, and there is no auto-approve flag.
- Owner changes, new accounts and low-citation briefs are held and run only if an authorised approver names them.
- Signal text is untrusted. Instruction-like text is quarantined, scores zero and never reaches a prompt or a brief.

## Quick start

```bash
git clone https://github.com/rubianaseem/revenue-signal-router.git
cd revenue-signal-router
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run_demo.py
python run_evals.py
python -m evals.failure_suite
python -m unittest discover -s tests -t .
```

The step-by-step CLI (plan, show, approve, execute, replay, verify) is in [SETUP.md](SETUP.md).

## Example output (from outputs/demo_transcript.txt)

```text
  route  Northwind Freight (synthetic)    -> rep_amara      high   score 84.5  existing_owner
  review Brightwell Health (synthetic)    -> revops_review  normal score 29.4  owner_inactive (CRM owner rep_farid is inactive or unknown)
  none   Dunmore Retail (synthetic)       -> -                     score 23.8  score 23.8 below route threshold 25; 1 distinct signal type(
approve as claude-agent (hash 238c0896..., held none): REFUSED ('claude-agent' is an agent, model or service identity and can never approve)
duplicate CRM effects after crash + resume: 0
held items written without approval: none
```

## Results (synthetic gold set, `python run_evals.py`)

327 event lines, 62 accounts. The held-out split was hashed before tuning; rules.v2 changed only the route threshold, using dev. Held-out: precision 14/14 vs 13/16 for the static-threshold baseline, recall 14/14 vs 13/14, wrong owner 0 vs 1. Dev: precision 27/27 vs 25/33, recall 27/27 vs 25/27. Held-out misses: one priority (product emails holding a URL went to identity review) and one obfuscated injection the screen missed, which still scored zero. Failure suite 35/35; 35 unit tests. I wrote both the data and the router, so treat these as regression checks, not field accuracy. Details: [docs/EVALUATION.md](docs/EVALUATION.md).

## More

[SETUP.md](SETUP.md) | [Architecture and data contracts](docs/ARCHITECTURE.md) | [Evaluation](docs/EVALUATION.md) | [Failure recovery](docs/FAILURE_RECOVERY.md) | [Details, costs, stack swaps](docs/DETAILS.md) | [GTM Engineering category guide](docs/CATEGORY_GUIDE.md) | [Sources](docs/SOURCES.md)

Builds on my repos: [account-signal-scoring-agent](https://github.com/rubianaseem/account-signal-scoring-agent) (earlier scoring starter on pre-aggregated signals), [account-hierarchy-agent](https://github.com/rubianaseem/account-hierarchy-agent) (feeds `parent_account_id`), [agent-decision-log](https://github.com/rubianaseem/agent-decision-log) (decision-record idea), [crm-change-control-plane](https://github.com/rubianaseem/crm-change-control-plane) (approval, audit, screen, model wrapper adapted), [gtm-agent-docker-runtime](https://github.com/rubianaseem/gtm-agent-docker-runtime) (idempotency and checkpoint pattern), [gtm-agent-langfuse-tracing](https://github.com/rubianaseem/gtm-agent-langfuse-tracing), [hubspot-mcp-slack-approval-agent](https://github.com/rubianaseem/hubspot-mcp-slack-approval-agent)
