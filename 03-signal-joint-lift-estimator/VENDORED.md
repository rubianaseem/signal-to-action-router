# Vendored slice 2

`sofl/` is copied unchanged from my slice 2 repo [signal-outcome-feedback-loop](https://github.com/rubianaseem/signal-outcome-feedback-loop)
at commit `6774d2fc005b041f90bc79dc4d2f19191f764c0c` (MIT, same author). `sofl_evals/messify.py` and `sofl_evals/notes_heldout_v1.py`
are copied unchanged from that repo's `evals/` folder (`sofl_evals/__init__.py` is new and empty).

They are vendored, not re-published. Slice 3 (`jle/`) calls slice 2's ingest, identity resolution, attribution, marginal lift,
re-weighting, backtest, audit chain, model wrapper and validator, and adds a joint estimator, per-segment windows, notes v2 and a
read-only connector contract around them. `VENDORED.sha256` pins every vendored file; the unit tests and the failure suite fail
if any of them changes. Fixes to slice 2 belong upstream.
