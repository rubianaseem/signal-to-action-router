# GTM Engineering category guide

GTM Engineering turns data about accounts and buyers into reliable actions for revenue teams. This is how I split
it into layers, and which of my repos cover each one. Status labels are each repo's own.

| Layer | What it covers | Repo(s) |
|---|---|---|
| 1. Capture and intake | forms, events, product and web signals, spam | [hubspot-form-spam-triage-agent](https://github.com/rubianaseem/hubspot-form-spam-triage-agent), [event-lead-import-agent](https://github.com/rubianaseem/event-lead-import-agent) |
| 2. Identity and account model | domains, aliases, parent/child, duplicates | [account-hierarchy-agent](https://github.com/rubianaseem/account-hierarchy-agent), **revenue-signal-router** (identity step) |
| 3. Scoring and signals | fit, intent, recency, free-text signals | **revenue-signal-router**, [account-signal-scoring-agent](https://github.com/rubianaseem/account-signal-scoring-agent), [lead-qualification-agent](https://github.com/rubianaseem/lead-qualification-agent) |
| 4. Routing and ownership | territories, capacity, conflicts, handoffs | **revenue-signal-router**, [inbound-lead-router-n8n-to-python](https://github.com/rubianaseem/inbound-lead-router-n8n-to-python), [sdr-ae-handoff-brief-agent](https://github.com/rubianaseem/sdr-ae-handoff-brief-agent), [book-of-business-transfer-agent](https://github.com/rubianaseem/book-of-business-transfer-agent) |
| 5. Action and approval | gated CRM writes, enrolment, approvals | [hubspot-mcp-slack-approval-agent](https://github.com/rubianaseem/hubspot-mcp-slack-approval-agent), [sales-engagement-enrolment-gong-agent](https://github.com/rubianaseem/sales-engagement-enrolment-gong-agent), **revenue-signal-router** (plan, approval, mock execution) |
| 6. Orchestration and runtime | retries, idempotency, containers, workflows as code | [n8n-error-handling-orchestration](https://github.com/rubianaseem/n8n-error-handling-orchestration), [n8n-workflows-as-code](https://github.com/rubianaseem/n8n-workflows-as-code), [gtm-agent-docker-runtime](https://github.com/rubianaseem/gtm-agent-docker-runtime) |
| 7. Evaluation, tracing and audit | gold sets, traces, decision logs | [gtm-agent-eval-harness](https://github.com/rubianaseem/gtm-agent-eval-harness), [gtm-agent-langfuse-tracing](https://github.com/rubianaseem/gtm-agent-langfuse-tracing), [agent-decision-log](https://github.com/rubianaseem/agent-decision-log) |

## How this repo relates to the others

- **account-signal-scoring-agent** is my earlier starter: it scores pre-aggregated account signals. This repo starts
  from raw events and adds dedupe, identity, ownership rules, citation-checked briefs, approval and safe execution.
- **account-hierarchy-agent** produces the parent/child links this router uses for ownership and conflicts.
- **inbound-lead-router-n8n-to-python** routes individual inbound leads; this repo routes accounts on combined signals.
- **gtm-agent-docker-runtime** shows how to run a worker like this as a container; the idempotency and checkpoint
  rules here follow the lesson recorded there (resend in-flight ops with the same key, never re-plan your own write).
- **agent-decision-log** and **gtm-agent-langfuse-tracing** are where the audit records and traces would go in production.
- **crm-change-control-plane**: approval, audit, injection screen and model wrapper code were adapted from it.

## Build order I would follow

Layer 2 before 3 (scores on the wrong account are worse than none), then 4, then 5, with 6 and 7 alongside.

## Limitations

These repos run on synthetic data and exported files. None of them writes to a live CRM. Live connectors are designed, not built.
