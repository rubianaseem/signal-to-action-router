# Architecture and data contracts

Status: implemented and tested locally on synthetic data. Live connectors are designed only.

```
 events.jsonl  accounts.csv  owners.yaml  rules.yaml  approvers.json
      |             |             |            |             |
      v             |             |            |             |
 [1] ingest.py  validate -> dedupe (event id, content hash) -> stale / future / malformed
      |                         rejected -> ingest_dead_letter.jsonl
      v
 [2] identity.py  crm_id -> domain -> alias -> subdomain ; personal / unknown -> identity_review.csv
      |                                           unknown domain with enough signal -> create_account (HELD)
      v
 [3] classify.py  free text only: screen() -> quarantine | optional model (label + exact quote) | keyword fallback
      |
      v
 [4] scoring.py   weight x 0.5^(age/14d), per-type cap, ICP x lifecycle multipliers, account cap,
      |           >= 2 distinct signal types, threshold (rules.v2)    -> contributions per event
      v
 [5] routing.py   active owner | parent owner (owner change, HELD) | territory rules, first match, capacity (HELD)
      |           inactive owner / parent-child conflict / activity conflict / over capacity -> REVIEW
      v
 [6] brief.py     template (offline) or model JSON claims -> validator (ids must be counted events, no
      |           instruction text) -> low coverage = HELD ; failure = template fallback
      v
 [7] pipeline.py  routed_actions.csv  briefs/*.md  approval_queue.json  crm_upsert_plan.json  manifest.json
      |           audit.log (hash chain, PII hashed)                      plan_sha256 = SHA-256(plan file)
      v
 [8] human        python agent.py approve --sha256 <64 hex> --approver rubia [--held acct:...]
      |           approval.py: named human, not agent/service, exact hash, held items named, 24h TTL
      v
 [9] executor.py  verify_approval() -> ops (non-held + released held) -> MOCK CRM (crm_state.json)
                  Idempotency-Key per op, checkpoint.json after each op, Retry-After on 429,
                  dead_letter.jsonl -> replay --event-id
```

AI is used in steps 3 and 6 only. Scoring, identity, ownership, dedupe and writes are deterministic and replayable from the same inputs and rule versions.

## Data contracts

| Contract | File | Fields |
|---|---|---|
| Event (input) | `events.jsonl`, one JSON object per line | `event_id` (required, unique), `ts` (ISO 8601), `source` (product, web, intent, crm, jobs, form), `type` (a key in `rules.yaml` signals or a free-text type: job_post, crm_note, form_message), at least one of `email`, `domain`, `account_id`; optional `url`, `topic`, `text`, `actor_owner_id` (CRM events) |
| Account (input) | `accounts.csv` | `account_id`, `name`, `domain`, `domain_aliases` (`;` separated), `parent_account_id`, `owner_id`, `region`, `segment`, `icp_tier` (A/B/C), `lifecycle` (prospect, customer, churned), `open_opportunity` |
| Owners (config) | `config/owners.yaml` | `version`, `review_queue`, `owners[]` (`id`, `name`, `active`, `capacity` = max new alerts per run), `territory_rules[]` (`order`, `match` on account fields, `owners` list; last rule is a catch-all) |
| Rules (config) | `config/rules.yaml` | `version`, `stale_after_days`, `future_tolerance_hours`, `half_life_days`, `account_cap`, `min_distinct_signal_types`, `thresholds.route/high`, `icp_multiplier`, `lifecycle_multiplier`, `signals.<type>.weight/cap`, `free_text_types` |
| Routed action | `routed_actions.csv` | `account_id`, `account_name`, `decision` (route, review, none), `owner`, `priority`, `score`, `signal_types`, `reason` (reason code + detail), `requires_approval`, `brief` |
| Plan `plan.v1` | `crm_upsert_plan.json` | `run_id`, `as_of`, `rules_version`, `owners_version`, `inputs_sha256`, `ops[]` |
| Op | inside plan | `op_id`, `group` (`acct:<id>` or `new:<domain>`), `type` (upsert_signal_summary, create_task, update_owner, create_account), `payload`, `source_event_ids`, `requires_approval`, `approval_reasons`, `op_key` = SHA-256 of type + payload + sorted source event ids, `idempotency_key` = first 40 hex of `op_key` |
| Approval queue | `approval_queue.json` | `held[]` (`item_id`, reasons, proposed owner, score, brief) and `review[]` (`item_id`, reason code, detail; no CRM op is planned) |
| Approval | `approvals.jsonl` (hash chain) | `plan_sha256`, `approver`, `approver_name`, `held_items_approved`, `expires_at` |
| Audit record | `audit.log` (hash chain) | `seq`, `ts`, `event`, ids, decision fields, `prev_hash`, `hash`. Emails are stored only as `pii_` hashes; signal text is never stored |
| Checkpoint | `checkpoint.json` | `plan_sha256`, `done{op_id: crm result}` (atomic write) |
| Dead letter | `dead_letter.jsonl`, `ingest_dead_letter.jsonl` | op id, key, error, `source_event_ids`; or rejected event id, line, reason |

## Why the idempotency key is a natural key

The key comes from what the op does and which events justify it, not from the run. Re-planning the same events
tomorrow produces the same keys, so a full re-run against the same CRM deduplicates every write (failure suite
scenario "full re-run"). New evidence (a new event id) produces a new key, which is the point: new evidence may
deserve a new task.
