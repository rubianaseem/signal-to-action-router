# Vendored files

Copied unchanged from my slice 3 repo [signal-joint-lift-estimator](https://github.com/rubianaseem/signal-joint-lift-estimator)
at commit `e85398edd402ff847a6e7ae7852bf3686c4b72cc` (MIT, same author):

- `jle/__init__.py`, `jle/notes_v2.py` (slice 3 screen and rules v2)
- `sofl/__init__.py`, `sofl/disposition.py`, `sofl/llm.py`, `sofl/untrusted.py`, `sofl/audit.py`, `sofl/util.py`
  (slice 2 files, themselves vendored into slice 3 from [signal-outcome-feedback-loop](https://github.com/rubianaseem/signal-outcome-feedback-loop))
- `reference/slice3_notes_dev_v2.jsonl`, `reference/slice3_notes_heldout_v2.jsonl` (slice 3 note sets, for reference)

`VENDORED.sha256` pins each file; a unit test fails if any changes. Fixes belong upstream.
