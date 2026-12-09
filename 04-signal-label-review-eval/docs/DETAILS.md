# Details

## API cost assumptions
Prices read from https://platform.claude.com/docs/en/about-claude/pricing on 9 Dec 2026 (USD per million tokens):
Claude Haiku 4.5 $1 input / $5 output; Claude Sonnet 4.5 $3 / $15 (read 7 Dec 2026). Stored in `config/model.json`.
- Preflight estimate per note: 220 input + 40 output tokens (`est_input_tokens`, `est_output_tokens`).
  Haiku 4.5: about $0.0004 per note, about $0.42 per 1,000 notes. Sonnet 4.5: about $1.26 per 1,000 notes, which
  would fail gate.v1's $1.00 cap at these estimates.
- Scripted runs measured about $0.31 per 1,000 notes at Haiku prices from estimated tokens. Not a live measurement.
- The live test is capped at $0.05 and 40 notes; its preflight for 20 notes is $0.0084 typical, $0.0252 worst case.
- Rate limit 50 requests per minute, 3 attempts, exponential backoff from 1 s, retry-after honoured.

## Stack swap
| Piece here | Swap for | What changes |
|---|---|---|
| CSV packets | Label Studio or Argilla (both Apache-2.0) | export tasks with `item_id` and `packet_sha`; import annotations back into the label CSV shape |
| `AnthropicHTTP` | another provider | implement `complete(system, user, max_tokens) -> ModelResponse`; add its prices; keep the host allowlist |
| Hash-chained JSONL logs | Langfuse, a warehouse table | keep hash-only traces; never ship note text |
| Shadow release file | a feature flag or n8n variable | the reader must check `mode` and `proposal_sha256` |
| CRM task export | HubSpot tasks/notes export, Salesforce Task report | map columns to the export contract |

## Customise for your stack
- Codes and guide: edit `docs/LABELLING_GUIDE.md` (its hash becomes the guideline version, older labels go stale)
  and `lre/common.py` `CODES` together.
- Raters: `config/labelling.json`; two per item, nobody rates their own notes.
- Gate: write a new `config/gate.json` version before you score anything; keep the old one.
- Threshold grid and budgets: `config/model.json`.

## Honest production gaps
- No real raters, no real notes, no live model result. The numbers measure the harness on synthetic data.
- Names inside note text are not redacted (no reliable pattern). Packets hide owner and company, but a note that names
  a person still shows the name to raters and to the model.
- Raters' and adjudicators' identities are strings in CSV files, not authenticated accounts.
- The approvals log is tamper-evident, not tamper-proof: someone with write access can rebuild the chain. Production
  would sign approvals or keep them in a system with its own audit.
- The shadow release is a local file; nothing reads it yet. Wiring it into slice 2 re-weighting is the next step.
- The fixture server mimics documented response shapes; real API behaviour (error bodies, header names, overload
  patterns) may differ.
