# Data contracts

All files are UTF-8. All shipped data is synthetic.

## Input: rep feedback export (`data/feedback_export.csv`, `sample_rep_feedback.csv`)
Required columns: `Record ID, Associated Company, Activity Date, Activity Owner, Outcome, Notes`. A BOM is accepted.
- `Activity Date`: `YYYY-MM-DD`, `DD/MM/YYYY` or `Mon D YYYY`; anything else is kept as null and counted.
- `Outcome`: the rep's picklist value, mapped through `config/labelling.json` `picklist_map`; blank or "Other" maps to none.
- `Notes`: free text. HTML entities and `<br>` are cleaned; email, phone and URL are replaced by `[EMAIL]`, `[PHONE]`, `[URL]`.
- Same `Record ID` twice with the same note: one copy kept. With different notes: status `conflicting_duplicate`, not labelled.

## Record (`work/records.jsonl`, internal)
`item_id` (opaque, from Record ID), `record_id`, `company`, `owner`, `activity_date`, `rep_picklist`, `note` (redacted),
`note_hash`, `status` (ok, no_text, conflicting_duplicate), `split` (dev, heldout), `to_label`.
The owner is kept only to stop raters labelling their own notes; it never appears in packets, prompts or traces.

## Packet (`work/packets/packet_<rater>.csv`) and returned labels (`work/labels/labels_<rater>.csv`)
Packet columns: `item_id, note, packet_sha, code, injection_seen, comment`. Label files must keep `item_id` and
`packet_sha` and fill `code` with one of the codes in docs/LABELLING_GUIDE.md (`ambiguous` allowed).

## Adjudications (`work/adjudications.csv`)
`item_id, decision, reason, adjudicator`. The adjudicator must be a named human who did not label that item.

## Gold version (`work/gold/labels_vN.jsonl` + `labels_vN.manifest.json`)
Per item: `item_id, split, note, note_hash, rep_picklist, gold, how (agreed|adjudicated), guideline_version,
labels[{rater, code, packet_sha, injection_seen}], adjudication{decision, reason, adjudicator}`.
Manifest: `sha256, items, guideline_version, approved_by, approval_hash, agreement, diff_vs_previous`.

## Model answer (lane input from the model)
JSON only: `{"code": <one of 7 codes>, "quote": <verbatim substring of the note>, "confidence": <0..1>}`.
Anything else falls back to rules_v2 and is counted.

## Proposal (`work/proposal_<candidate>.json`) and release (`work/release/notes_lane.json`)
Proposal: `kind, mode=shadow, candidate, threshold, prompt_sha, gold_sha256, eval_report_sha256, gate_verdict,
failed_checks, budgets`. Release adds `proposal_sha256, approved_by, approval_hash`.

## Traces (`work/traces_<candidate>.jsonl`)
One line per attempt: `model, prompt_sha (16), note_hash (16), attempt, status, error, input_tokens, output_tokens,
latency_ms, cost_usd, simulated_latency`. No note text, no key.
