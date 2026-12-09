# Architecture

Status: implemented and tested locally on synthetic data. Raters, adjudicator and models are simulated.

```
 data/feedback_export.csv  (CRM task export, messy)        data/HELDOUT_LOCK.json (first commit)
            |                                                       |
            v                                                       v
 [1 ingest]  clean HTML, redact email/phone/URL, dedupe,  --> [2 split]  verify lock, held-out by company,
             conflicting ids held, blank notes set aside              dev sample of 80
            |
            v
 [3 packets] two raters per note, never the author, blind (no owner, picklist, rules or model answer),
             packet SHA-256 on every row, guideline version recorded
            |
            v            (people fill CSVs; simulated here)
 [4 agree]   validate rows (packet SHA, item in packet, code in guide, no duplicates), Cohen's kappa + CI,
             disagreement queue
            |
            v            (adjudicator who did not label the item; simulated here)
 [5 adjudicate] validate decisions (named human, not a rater, reason given) -> gold candidate + SHA-256
            |
            v   HUMAN APPROVAL bound to the candidate's SHA-256 (approvals.jsonl, hash-chained, 48 h)
 [6 freeze]  immutable gold/labels_vN.jsonl + manifest (hash, kappa, approver, diff vs previous)
            |
            v
 [7 eval]    candidates: majority, keyword, rules_v1, rules_v2, lane+model
             lane = screen -> rules_v2 -> model (prompt.build, runner: budget, rate limit, retry, cache)
                    -> validator -> abstain below dev threshold -> disagreement with confident rules -> review
             score on held-out gold, paired bootstrap vs rules_v2, calibration, cost, latency, prompt parity
             -> eval_<candidate>.json, traces_<candidate>.jsonl, proposal_<candidate>.json (gate verdict)
            |
            v   HUMAN APPROVAL bound to the proposal's SHA-256; refused when the gate failed
 [8 release] release/notes_lane.json in SHADOW mode only (local file), idempotent
```

Where AI is used: only step 7, and only to read free-text notes. Everything that decides what counts (screen, rules,
validator, thresholds, gate, approvals, release) is deterministic code.

Modules: `lre/ingest.py`, `lre/redact.py`, `lre/split.py`, `lre/packets.py`, `lre/labels.py`, `lre/agreement.py`,
`lre/approval.py`, `lre/prompt.py`, `lre/client.py`, `lre/runner.py`, `lre/lane.py`, `lre/evaluate.py`, `lre/power.py`;
CLI `agent.py`. Vendored (unchanged): `jle/notes_v2.py` (slice 3), `sofl/{disposition,llm,untrusted,audit,util}.py` (slice 2).

Planning versus execution: `eval` only writes a proposal. `release` is a separate command that re-checks the approval,
the approvals log chain and the proposal hash before it writes anything.
