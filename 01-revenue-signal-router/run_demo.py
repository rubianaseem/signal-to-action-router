"""End-to-end demo on synthetic data, offline, no API key. Writes outputs/demo/ and outputs/demo_transcript.txt.

Shows: planning, every approval refusal path, a named-human approval with one held item released, execution
against the MOCK CRM with injected 429s and a crash after commit, resume with zero duplicate writes, a dead-lettered
op replayed by event id, and hash-chain verification. Nothing is written to any real CRM.
"""
from __future__ import annotations

import io
import json
import shutil
from contextlib import redirect_stdout
from datetime import timedelta
from pathlib import Path

from rsr.approval import ApprovalError, approve
from rsr.audit import verify
from rsr.crm_mock import Crash, MockCRM
from rsr.executor import execute, replay
from rsr.pipeline import load_config, plan_run
from rsr.util import parse_dt, read_json, sha256_file

HERE = Path(__file__).parent
OUT = HERE / "outputs" / "demo"
AS_OF = parse_dt("2026-11-23T09:00:00Z")


def main():
    buf = io.StringIO()
    with redirect_stdout(buf):
        run()
    text = buf.getvalue()
    (HERE / "outputs" / "demo_transcript.txt").write_text(text)
    print(text, end="")


def run():
    shutil.rmtree(OUT, ignore_errors=True)
    rules, owners, approvers = load_config(HERE / "config")
    res = plan_run(HERE / "sample_events.jsonl", HERE / "sample_accounts.csv", HERE / "config", OUT, AS_OF)
    m = res["manifest"]
    print(f"== plan ({m['rules_version']}, offline template briefs, as of 2026-11-23 09:00 UTC)")
    print(f"events: {m['counts']['accepted']} accepted, {m['counts']['duplicate_id'] + m['counts']['duplicate_content']} duplicates, "
          f"{m['counts']['stale']} stale, {m['counts']['rejected'] + m['counts']['parse_errors']} rejected to dead letter")
    for r in res["rows"]:
        print(f"  {r['decision']:<6} {r['account_name'][:32]:<32} -> {r['owner'] or '-':<14} {r['priority'] or '':<6} "
              f"score {r['score']:<5} {r['reason'][:60]}")
    sha = m["plan_sha256"]
    print(f"plan sha256: {sha}")
    q = read_json(OUT / "approval_queue.json")
    print(f"held items: {[h['item_id'] for h in q['held']]}; review items: {[r['item_id'] for r in q['review']]}")

    valid = {o["id"] for o in owners["owners"] if o.get("active")}
    op_by_group = {}
    for op in res["plan"]["ops"]:
        op_by_group.setdefault(op["group"], []).append(op)
    first_task = next(op for op in res["plan"]["ops"] if op["type"] == "create_task" and not op["requires_approval"])
    first_upsert = next(op for op in res["plan"]["ops"] if op["type"] == "upsert_signal_summary" and not op["requires_approval"])
    last_free = [op for op in res["plan"]["ops"] if not op["requires_approval"]][-1]

    print("\n== approval gates")
    try:
        execute(OUT, MockCRM(OUT / "crm_state.json", valid), AS_OF)
    except ApprovalError as exc:
        print(f"execute before approval: REFUSED ({exc})")
    for who, h, held in (("claude-agent", sha, []), ("rubia", sha[:12], []), ("rubia", "0" * 64, []),
                         ("sdr-manager", sha, ["acct:acc-002"])):
        try:
            approve(OUT, h, who, AS_OF, approvers, held)
        except ApprovalError as exc:
            print(f"approve as {who} (hash {h[:8]}..., held {held or 'none'}): REFUSED ({exc})")
    rec = approve(OUT, sha, "rubia", AS_OF, approvers, ["acct:acc-002"])
    print(f"approve as rubia, held acct:acc-002 released: OK until {rec['expires_at']}")

    print("\n== execute against the MOCK CRM with injected faults")
    faults = {first_upsert["op_id"]: {"rate_limit_times": 2, "retry_after": 2},
              first_task["op_id"]: {"crash_after_commit": True},
              last_free["op_id"]: {"always_429": True, "retry_after": 1}}
    waits = []
    crm = MockCRM(OUT / "crm_state.json", valid, faults)
    try:
        execute(OUT, crm, AS_OF + timedelta(minutes=5), sleep=waits.append)
    except Crash as exc:
        print(f"crash injected on {first_task['op_id']}: {exc}")
    print(f"429 waits honoured (Retry-After seconds): {waits}")
    crm2 = MockCRM(OUT / "crm_state.json", valid, {last_free["op_id"]: {"always_429": True, "retry_after": 1}})
    stats = execute(OUT, crm2, AS_OF + timedelta(minutes=6), sleep=lambda s: None)
    print(f"resume: {stats}")
    print(f"duplicate CRM effects after crash + resume: {crm2.duplicate_effects()}")
    dl = [json.loads(x) for x in (OUT / "dead_letter.jsonl").read_text().splitlines()]
    print(f"dead letter: {[(d['op_id'], d['error']) for d in dl]}")
    ev = dl[0]["source_event_ids"][0]
    crm3 = MockCRM(OUT / "crm_state.json", valid)
    print(f"replay --event-id {ev}: {replay(OUT, crm3, AS_OF + timedelta(minutes=10), ev, sleep=lambda s: None)}")
    again = execute(OUT, crm3, AS_OF + timedelta(minutes=11), sleep=lambda s: None)
    print(f"re-run execute: {again}")
    st = read_json(OUT / "crm_state.json")
    print(f"mock CRM now: {len(st['tasks'])} tasks, {len(st['effects'])} writes, duplicate effects {crm3.duplicate_effects()}")
    held_left = [g for g in ("acct:acc-007", "new:quillstack.example") if any(e["op_key"] == o["op_key"] for o in op_by_group[g] for e in st["effects"])]
    print(f"held items written without approval: {held_left or 'none'}")

    print("\n== tamper checks")
    print(f"audit.log chain: {verify(OUT / 'audit.log')[1]}; approvals.jsonl chain: {verify(OUT / 'approvals.jsonl')[1]}")
    original = (OUT / "crm_upsert_plan.json").read_bytes()
    plan = read_json(OUT / "crm_upsert_plan.json")
    plan["ops"][0]["payload"]["owner_id"] = "rep_dev"
    (OUT / "crm_upsert_plan.json").write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")
    try:
        execute(OUT, crm3, AS_OF + timedelta(minutes=12))
    except ApprovalError as exc:
        print(f"execute after editing the plan: REFUSED ({exc})")
    print(f"plan file hash now {sha256_file(OUT / 'crm_upsert_plan.json')[:12]}... vs approved {sha[:12]}...")
    (OUT / "crm_upsert_plan.json").write_bytes(original)  # restore the approved plan for anyone inspecting outputs/demo
    print("\nAll data is synthetic. The CRM above is a local JSON file (outputs/demo/crm_state.json).")


if __name__ == "__main__":
    main()
