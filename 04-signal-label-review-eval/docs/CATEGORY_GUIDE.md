# GTM Engineering category guide

GTM Engineering turns data about accounts and buyers into reliable actions for revenue teams. These are the layers and
which of my repos cover each one. Status labels are each repo's own.

| Layer | What it covers | Repo(s) |
|---|---|---|
| 1. Capture and intake | forms, events, product and web signals | [hubspot-form-spam-triage-agent](https://github.com/rubianaseem/hubspot-form-spam-triage-agent), [event-lead-import-agent](https://github.com/rubianaseem/event-lead-import-agent) |
| 2. Identity and account model | domains, aliases, parent/child | [account-hierarchy-agent](https://github.com/rubianaseem/account-hierarchy-agent), [revenue-signal-router](https://github.com/rubianaseem/revenue-signal-router) |
| 3. Scoring and signals | fit, intent, outcome feedback, joint lift | [revenue-signal-router](https://github.com/rubianaseem/revenue-signal-router), [signal-outcome-feedback-loop](https://github.com/rubianaseem/signal-outcome-feedback-loop), [signal-joint-lift-estimator](https://github.com/rubianaseem/signal-joint-lift-estimator) |
| 4. Routing and ownership | territories, capacity, handoffs | [revenue-signal-router](https://github.com/rubianaseem/revenue-signal-router), [inbound-lead-router-n8n-to-python](https://github.com/rubianaseem/inbound-lead-router-n8n-to-python) |
| 5. Action and approval | gated CRM writes, approvals | [hubspot-mcp-slack-approval-agent](https://github.com/rubianaseem/hubspot-mcp-slack-approval-agent), [revenue-signal-router](https://github.com/rubianaseem/revenue-signal-router) |
| 6. Orchestration and runtime | retries, idempotency, containers | [n8n-error-handling-orchestration](https://github.com/rubianaseem/n8n-error-handling-orchestration), [gtm-agent-docker-runtime](https://github.com/rubianaseem/gtm-agent-docker-runtime) |
| 7. Evaluation, labels and audit | gold sets, human labels, model gates, traces | **signal-label-review-eval** (this repo), [gtm-agent-eval-harness](https://github.com/rubianaseem/gtm-agent-eval-harness), [gtm-agent-langfuse-tracing](https://github.com/rubianaseem/gtm-agent-langfuse-tracing), [agent-decision-log](https://github.com/rubianaseem/agent-decision-log) |

## How this repo relates to the others
- **gtm-agent-eval-harness** grades a lead triage agent against a case set I wrote. This repo builds the labelled
  set itself from other people's labels (blind packets, kappa, adjudication, versions) and gates a model lane on cost,
  latency, calibration and injection as well as accuracy.
- **signal-joint-lift-estimator** (slice 3) owns the notes classifier; this repo vendors it unchanged and measures it.
- **signal-outcome-feedback-loop** (slice 2) is where reviewed note codes would feed re-weighting, after a shadow run.

## Build order I would follow
Real labelled sample, then a live shadow run of the lane, then let reviewed codes feed slice 2 re-weighting.

## Limitations
These repos run on synthetic data and exported files. None writes to a live CRM.
