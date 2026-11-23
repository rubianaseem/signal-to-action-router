"""revenue-signal-router CLI. Synthetic sample data by default; no API key needed.

  python agent.py plan    --events sample_events.jsonl --accounts sample_accounts.csv --out outputs/run [--as-of ISO]
  python agent.py show    --run-dir outputs/run
  python agent.py approve --run-dir outputs/run --sha256 <64 hex> --approver rubia [--held acct:acc-002 ...]
  python agent.py execute --run-dir outputs/run          (mock CRM only: outputs/run/crm_state.json)
  python agent.py replay  --run-dir outputs/run --event-id evt-1001
  python agent.py verify  --run-dir outputs/run          (audit and approvals hash chains)
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from rsr.approval import ApprovalError, approve
from rsr.audit import AuditLog, verify
from rsr.crm_mock import MockCRM
from rsr.executor import execute, replay
from rsr.llm import get_client
from rsr.pipeline import load_config, plan_run
from rsr.util import parse_dt, read_json, sha256_file

HERE = Path(__file__).parent


def _now(args):
    return parse_dt(args.as_of) if getattr(args, "as_of", None) else datetime.now(timezone.utc)


def _crm(run_dir, config):
    _, owners, _ = load_config(config)
    return MockCRM(Path(run_dir) / "crm_state.json", {o["id"] for o in owners["owners"] if o.get("active")})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--events", default=str(HERE / "sample_events.jsonl"))
    p.add_argument("--accounts", default=str(HERE / "sample_accounts.csv"))
    p.add_argument("--out", default=str(HERE / "outputs" / "run"))
    for name in ("show", "approve", "execute", "replay", "verify"):
        s = sub.add_parser(name)
        s.add_argument("--run-dir", default=str(HERE / "outputs" / "run"))
    for s in sub.choices.values():
        s.add_argument("--config", default=str(HERE / "config"))
        s.add_argument("--as-of", default=None, help="ISO time used as 'now' (default: current UTC time)")
    sub.choices["approve"].add_argument("--sha256", required=True)
    sub.choices["approve"].add_argument("--approver", required=True)
    sub.choices["approve"].add_argument("--held", nargs="*", default=[], help="held item ids to release, e.g. acct:acc-002")
    sub.choices["replay"].add_argument("--event-id", required=True)
    args = ap.parse_args(argv)
    now = _now(args)

    if args.cmd == "plan":
        client = get_client()
        res = plan_run(args.events, args.accounts, args.config, args.out, now, client=client)
        m = res["manifest"]
        print(f"run {m['run_id']}  mode={'claude' if client else 'offline'}  rules={m['rules_version']}")
        print(f"events: {m['counts']}")
        print(f"plan sha256: {m['plan_sha256']}")
        print(f"outputs in {args.out}: routed_actions.csv, briefs/, approval_queue.json, crm_upsert_plan.json, audit.log")
        return 0
    rd = Path(args.run_dir)
    if args.cmd == "show":
        m, q = read_json(rd / "manifest.json"), read_json(rd / "approval_queue.json")
        print(f"plan sha256 (on disk): {sha256_file(rd / 'crm_upsert_plan.json')}")
        print(f"plan sha256 (manifest): {m['plan_sha256']}")
        for h in q["held"]:
            print(f"HELD   {h['item_id']}: {'; '.join(h['reasons'])} -> {h['proposed_owner']}")
        for r in q["review"]:
            print(f"REVIEW {r['item_id']}: {r['reason']} ({r['detail']})")
        return 0
    if args.cmd == "approve":
        _, _, approvers = load_config(args.config)
        try:
            rec = approve(rd, args.sha256, args.approver, now, approvers, args.held)
        except ApprovalError as exc:
            AuditLog(rd / "audit.log", clock=lambda: now).append({"event": "approval_refused", "approver": args.approver, "why": str(exc)})
            print(f"REFUSED: {exc}")
            return 2
        AuditLog(rd / "audit.log", clock=lambda: now).append({"event": "approved", "approver": args.approver,
                                                              "plan_sha256": args.sha256, "held_items": rec["held_items_approved"]})
        print(f"approved by {rec['approver_name']} until {rec['expires_at']}; held items released: {rec['held_items_approved'] or 'none'}")
        return 0
    if args.cmd == "execute":
        try:
            stats = execute(rd, _crm(rd, args.config), now)
        except ApprovalError as exc:
            AuditLog(rd / "audit.log", clock=lambda: now).append({"event": "execute_refused", "why": str(exc)})
            print(f"REFUSED: {exc}")
            return 2
        print(json.dumps(stats))
        return 0
    if args.cmd == "replay":
        try:
            print(json.dumps(replay(rd, _crm(rd, args.config), now, args.event_id)))
        except ApprovalError as exc:
            print(f"REFUSED: {exc}")
            return 2
        return 0
    if args.cmd == "verify":
        ok = True
        for name in ("audit.log", "approvals.jsonl"):
            if (rd / name).exists():
                good, why = verify(rd / name)
                ok &= good
                print(f"{name}: {why}")
        return 0 if ok else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
