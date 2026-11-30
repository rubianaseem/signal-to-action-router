# DETAILS

## API cost assumptions
The default path makes no model calls and costs nothing beyond compute. With `ANTHROPIC_API_KEY` set, one call is made per rep note whose task status is blank and which passes the screen (585 such notes across the synthetic train and held-out exports). Each call sends a short fixed system prompt plus one note and asks for a small JSON answer, so input and output are a few hundred tokens per note. Multiply your monthly blank-status note count by your provider's current per-token price; I have no access to any billing account and do not quote a figure. Retries are capped at three per note, and a failed call falls back to rules at no extra cost. Nothing else in the pipeline calls a model.

## Stack swap
| this repo | swap for | notes |
|---|---|---|
| CSV exports / fixture connector | HubSpot private app (read scopes for tasks and companies), Salesforce connected app (read-only profile), or a warehouse table | keep the allowlist; add your auth outside the code, never in config files |
| pure-Python ridge logistic | statsmodels, scikit-learn, or a warehouse model | keep IPW weights, robust intervals and the VIF hold; keep the held-out hash lock |
| local released YAML | a pull request to your scoring config repo, or a HubSpot score property change ticket | approval stays bound to the change-set hash |
| rules v2 note classifier | Claude through `jle/notes_v2.py` | the validator and disagreement rule stay; do not let the model overrule a confident rule |
| n8n / cron | schedule `python agent.py run` monthly | runs are deterministic, so a re-run with the same inputs yields the same hash |

## Customise for your stack
1. Map your signal types to `config/rules.v2.yaml` (or your current scoring) and keep `arm` and `p_worked` in your routing log; without a holdout and explore arm the estimates are conditioned on the old rules.
2. Set segment boundaries in `jle/segments.py` (`BOUNDS`) to match how your company splits SMB, mid-market and enterprise. If segment lives in a picklist, replace `segment_of` with a lookup and keep unknown values as UNKNOWN.
3. Set `config/joint.yaml`: `horizon_days` at least your longest typical signal-to-opportunity lag; `capture_target` lower means shorter windows and more missed late outcomes.
4. Add your task status values to the mapping in `jle/connector_contract.py` after checking your org's picklist; anything unmapped is held.
5. Write 40 or more of your own reps' notes into a new held-out file and lock it before changing any rule.

## Production gaps (what would be needed before real use)
- Real labelled outcomes and notes from your CRM, with a holdout agreed with sales leadership; the synthetic world is not evidence.
- OAuth, secret storage, field-level security and the real HubSpot association and Salesforce query calls (only the contract is tested).
- Closed-won windows (this measures opportunity creation only) and a drift monitor between releases.
- Interactions between signals and recency decay re-tuning.
- A PR-based release path and change ticket instead of local files.
- A live test of the Claude path on real notes with a blind label set.
