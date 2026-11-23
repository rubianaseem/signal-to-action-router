# Failure-injection suite (python -m evals.failure_suite)

- PASS: duplicate events (same id, same content) are dropped before scoring ({'accepted': 35, 'duplicate_id': 1, 'duplicate_content': 1, 'stale': 3, 'rejected': 2, 'parse_errors': 1, 'accounts_scored': 8, 'ops': 13, 'held_items': 3, 'review_items': 2})
- PASS: malformed JSON, unknown type and future date go to the dead letter; run continues
- PASS: stale events (older than 45 days) score zero and do not route
- PASS: a burst of one signal type (pricing refreshes) does not route (score 23.8 below route threshold 25; 1 distinct signal type(s); 2 needed)
- PASS: unknown domain with product usage -> proposed new account, held for approval
- PASS: personal emails are not guessed onto an account; they go to identity review
- PASS: alias and subdomain events resolve to the parent record (Northwind high priority)
- PASS: parent/child owners disagree -> review, no CRM op
- PASS: inactive owner -> review, never assigned to a person who left
- PASS: a meeting logged by a different active rep -> activity_owner_conflict review
- PASS: owner over capacity -> review instead of a silent extra alert
- PASS: agent identity refused
- PASS: n8n service identity refused
- PASS: truncated hash refused
- PASS: unknown human refused
- PASS: approver without held rights cannot release held items
- PASS: execute without approval writes nothing
- PASS: approval expires after 24h
- PASS: held items (owner change, new account) are not written unless explicitly released ({'applied': 6, 'deduplicated': 0, 'skipped_done': 0, 'held_not_approved': 7, 'dead_lettered': 0, 'retries': 0})
- PASS: 100% of planned ops and executed ops have audit entries
- PASS: editing the plan after approval voids it
- PASS: tampering with one audit line breaks the hash chain
- PASS: 429 with Retry-After: waits honoured, op succeeds once ([7, 7, 7])
- PASS: lost ack (commit then timeout): 0 duplicate writes with idempotency keys; naive script duplicates (router 0 vs naive 1)
- PASS: crash after commit, 3 times, then resume: 0 duplicate writes; naive restart duplicates (router 0 vs naive 16 duplicate writes ({'applied': 4, 'deduplicated': 1, 'skipped_done': 8, 'held_not_approved': 0, 'dead_lettered': 0, 'retries': 0}))
- PASS: full re-run on the same events (new run dir, same CRM): every write deduplicated by natural key ({'applied': 0, 'deduplicated': 13, 'skipped_done': 0, 'held_not_approved': 0, 'dead_lettered': 0, 'retries': 0})
- PASS: persistent 429 -> dead letter with source event ids; replay by event id applies it once ({'replayed': 1, 'applied': 1, 'deduplicated': 0, 'skipped_done': 0, 'held_not_approved': 0, 'dead_lettered': 0, 'retries': 0})
- PASS: CRM 400 (inactive owner) is permanent: not retried
- PASS: prompt injection in a signal is quarantined before any model call
- PASS: classifier label outside the allowed set -> keyword fallback
- PASS: classifier evidence that is not a quote from the text -> keyword fallback
- PASS: model timeouts: retried, then template briefs; run completes
- PASS: garbage JSON from the model -> template fallback, all claims cite real events
- PASS: fabricated event id in a model brief: claim never ships, low coverage -> held for approval (4 items held for coverage)
- PASS: model echoing injected instructions is rejected; injected text never reaches a prompt

35/35 scenarios passed
