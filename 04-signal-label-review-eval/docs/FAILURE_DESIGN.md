# Failure design

Run: `python -m evals.failure_suite` (32 cases, report in `outputs/failure_suite_report.md`).

| Failure | What happens | Case |
|---|---|---|
| Export or held-out list edited after the lock | ingest refuses | export_edited_after_lock, heldout_list_edited_after_lock |
| Missing columns | ExportError | export_missing_column |
| PII survives redaction | packet build refuses | redaction_bypassed_pii_reaches_packet_builder |
| Rater given own note | packet build refuses | rater_given_own_note |
| Wrong packet SHA, unknown item, bad code, duplicate row | row rejected and reported | label_rows_from_wrong_packet_or_bad_values |
| Adjudicator was a rater, is a bot, or gives no reason | decision rejected | adjudicator_was_a_rater_or_is_a_bot_or_gives_no_reason |
| Rater agreement below 0.6 | freeze blocked | low_rater_agreement_blocks_freeze |
| Guide changed after packets | labels stale | guide_edited_after_packets_makes_labels_stale |
| Re-freeze a version, tampered gold, candidate edited after review | refused | frozen_version_cannot_be_rewritten, tampered_gold_file_detected, gold_candidate_edited_after_review |
| Agent identity approves | refused | agent_identity_cannot_approve |
| Approve a failed gate, release without approval, edit after approval, tampered log, expired approval | refused or blocked | failed_gate_cannot_be_approved and four more |
| Release twice | no-op | release_is_idempotent |
| Estimated cost over cap, budget runs out mid-run | refused; remaining notes fall back to rules | preflight_over_budget_refused, budget_exhausted_mid_run_falls_back_to_rules |
| Crash mid-run | resume pays only for unfinished notes | crash_then_resume_never_pays_twice |
| Replay with no cache | zero calls | replay_with_empty_cache_makes_no_calls |
| 429 with retry-after, 400, timeouts | wait as told; no retry on 400; fallback after 3 | http_429_honours_retry_after_and_400_is_not_retried, timeout_retried_then_falls_back |
| Key sent to the wrong host | refused before any request | key_only_goes_to_anthropic_host |
| Prose, fabricated quote, unknown code, bad or missing confidence | fallback, reason counted | invalid_model_answers_fall_back |
| Screened injection | never sent to the model | screened_injection_never_reaches_model |
| Burst of calls | rate limiter spaces them | rate_limit_spaces_calls |
| Live test without a key | NOT RUN, no network | live_test_without_key_sends_nothing |
| Live test code path with a key | runs end to end against the fixture, dummy key only, spend under cap | live_test_code_path_runs_against_fixture |
| Eval prompt differs from production | detected by prompt hash | prompt_in_eval_matches_production |

Mocked or designed only: the HTTP failures come from a local fixture server, not the live API; crash is simulated
with an exception; time is simulated for scripted models.
