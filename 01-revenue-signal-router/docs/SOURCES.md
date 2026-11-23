# Sources and inspiration

Read on 23 Nov 2026. Patterns only; no third-party code or text was copied. Quotes used in the README were checked
against the live pages on that date.

| Source | What I took (pattern) | My change | Licence |
|---|---|---|---|
| Salesforce Help, Set Up Assignment Rules: https://help.salesforce.com/s/articleView?id=creating_assignment_rules.htm&language=en_US&type=5 | ordered rule entries, first match wins, inactive users not allowed in entries, catch-all last | the same first-match shape in `owners.yaml`, plus capacity and conflict-to-review | documentation, quoted |
| HubSpot KB, Assign and rotate record owners using workflows: https://knowledge.hubspot.com/workflows/assign-and-rotate-record-owners-using-workflows (last updated 26 Oct 2026) | deactivated users are excluded from rotation; no eligible user means no owner | inactive owner becomes an explicit review item with a reason, not a silent skip | documentation, quoted |
| X, @kevintpayne, 1 Nov 2026: https://x.com/kevintpayne/status/2116960969197031639 | alerts wired to someone who changed roles; route to a role | owner validity check before any alert; review queue as the role | post, quoted |
| X, @michenotes, 22 Oct 2026: https://x.com/michenotes/status/2113256408049205332 | signals across tools surfaced with context and held for a rep to approve | approval bound to a plan hash; brief claims must cite event ids | post, not quoted |
| X, @kalashpandeyy, 8 Oct 2026: https://x.com/kalashpandeyy/status/2108294404809400802 | speed-to-lead is a routing problem, not a rep problem | measured wrong-owner rate against a baseline | post, not quoted |
| GitHub, getbeton/inspector: https://github.com/getbeton/inspector (README only) | buying signals from product analytics scored and routed to a CRM | explainable per-event contributions, approval, replay, baseline eval | AGPL-3.0; no code used |
| GitHub, RynoJor/n8n-speed-to-lead: https://github.com/RynoJor/n8n-speed-to-lead (README only) | publishing measured routing timings with synthetic data | publishing precision, recall and wrong-owner against a baseline | MIT; no code used |

My own repos reused or adapted (MIT): crm-change-control-plane (approval, audit, injection screen, model wrapper),
gtm-agent-docker-runtime (idempotency and checkpoint rules), account-hierarchy-agent (parent/child contract),
agent-decision-log (decision-record idea).

LinkedIn was not searched (no LinkedIn connector available to this build).
