# Failure suite

35/35 passed. Command: `python -m evals.failure_suite`

- PASS `connector_429_retry_after`: 429 twice, waited 3s each as told; 897/897 records
- PASS `connector_retry_after_not_a_number`: HTTP-date Retry-After -> exponential backoff (1s), sync completed
- PASS `connector_5xx_backoff`: 503 x3, backoff [1.0, 2.0, 4.0], completed
- PASS `connector_retry_budget`: clean failure: retry budget exhausted for POST /crm/v3/objects/tasks/search
- PASS `connector_crash_resume_identical`: resumed run is byte-identical to an uninterrupted run
- PASS `connector_search_cap_split_and_dedupe`: cap 40: 24 slice splits, 897 unique records, 897 at source
- PASS `connector_write_refused`: 6/6 write-shaped calls refused before sending; server writes 0
- PASS `connector_allowlist_permits_search_post`: HubSpot search POST and Salesforce query locator GET allowed
- PASS `connector_stale_source`: fails closed: newest record modified 2026-10-21T06:32:00Z, more than 48h before 2026-11-28T00:00:00Z
- PASS `connector_record_edited_mid_paging`: total changed mid-slice -> 1 slice re-read; 0 of 896 in-range records skipped
- PASS `connector_unknown_status_held`: held: ['unknown_status:Done-ish', 'unknown_status:completed'] (lower-case 'completed' is not a HubSpot value)
- PASS `connector_throttle`: 27 calls, none above the 5 per second limit (client throttle at 4)
- PASS `heldout_edit_refused`: heldout/gold.csv changed after the split was hashed; refusing to backtest on it
- PASS `accounts_edit_refused`: accounts.csv changed after the split was hashed; segments would move under the held-out rows
- PASS `no_holdout_no_proposal`: gate failed: holdout has 0 eligible rows, below 60; no proposal
- PASS `thin_segment_inherits_longest`: no data-driven window without evidence; longest window used and flagged
- PASS `agent_identity_refused`: claude-bot, grok, ci-pipeline refused
- PASS `unlisted_human_refused`: 'jane.doe' is not a listed approver in config/approvers.json
- PASS `wrong_or_short_hash_refused`: 3/3 refused (prefix, wrong, upper-case)
- PASS `edited_change_set_refused`: change_set.json differs from what this run generated; re-run instead of editing outputs
- PASS `edited_candidate_rules_refused`: rules.v4.candidate.yaml was edited after the run
- PASS `edited_windows_refused`: windows.v1.candidate.yaml was edited after the run
- PASS `code_changed_after_run_refused`: jle/joint.py changed since the run; the reviewed numbers no longer describe this code
- PASS `expired_approval_refused`: 49h later: no unexpired approval for this exact change-set hash
- PASS `tampered_approvals_log_refused`: approvals log failed its hash-chain check: line 1: hash mismatch
- PASS `release_without_approval_refused`: no approval recorded for this change set
- PASS `gate_failed_cannot_be_approved`: the held-out gate failed for this change set; it cannot be approved
- PASS `approve_then_release_writes_local_only`: released ['rules.v4.yaml', 'windows.v1.yaml'] under outputs only; audit chain ok (2 records)
- PASS `audit_tamper_detected`: detected: line 1: hash mismatch
- PASS `deterministic_change_hash`: same inputs, different clock -> same change-set SHA-256
- PASS `injected_notes_never_reach_model`: 8 injected notes quarantined, 0 model calls
- PASS `model_429_and_timeout_fall_back`: 3 attempts, then rules v2 answer
- PASS `confident_wrong_model_goes_to_review`: valid-looking wrong answer -> unclear + review
- PASS `fabricated_quote_rejected`: fell back (quote_not_in_note)
- PASS `vendored_slice2_untouched`: sofl/ and sofl_evals/ match VENDORED.sha256
