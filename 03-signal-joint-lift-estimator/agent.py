#!/usr/bin/env python3
"""signal-joint-lift-estimator CLI. Everything runs locally; nothing writes to a CRM.

  python agent.py run                      windows per segment, joint fit, rules.v4 + windows.v1 change set, held-out gate
  python agent.py show                     print the change report and the approval command
  python agent.py approve --approver ID --sha256 HASH
  python agent.py release                  write released files under outputs/run/released/ after a verified approval
  python agent.py verify-audit
  python agent.py notes --file sample_rep_notes.csv
  python agent.py segments --file sample_accounts.csv
  python agent.py sync --flavour hubspot|salesforce [--inject-429 N] [--crash-after-pages N] [--cap N]
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from jle import approval
from jle.changeset import SplitError, run as run_change
from jle.notes_v2 import classify_v2
from jle.segments import parse_employees, segment_of
from sofl.audit import verify
from sofl.llm import get_client
from sofl.util import parse_dt, read_json

ROOT = Path(__file__).resolve().parent


def _now(a):
    return parse_dt(a.now) if getattr(a, "now", None) else datetime.now(timezone.utc)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run")
    r.add_argument("--out", default="outputs/run")
    r.add_argument("--now")
    for name in ("show", "verify-audit"):
        sp.add_parser(name).add_argument("--out", default="outputs/run")
    a = sp.add_parser("approve")
    a.add_argument("--out", default="outputs/run")
    a.add_argument("--approver", required=True)
    a.add_argument("--sha256", required=True)
    a.add_argument("--now")
    rel = sp.add_parser("release")
    rel.add_argument("--out", default="outputs/run")
    rel.add_argument("--now")
    n = sp.add_parser("notes")
    n.add_argument("--file", default="sample_rep_notes.csv")
    s = sp.add_parser("segments")
    s.add_argument("--file", default="sample_accounts.csv")
    sy = sp.add_parser("sync")
    sy.add_argument("--flavour", choices=["hubspot", "salesforce"], default="hubspot")
    sy.add_argument("--out", default="outputs/sync")
    sy.add_argument("--inject-429", type=int, default=2)
    sy.add_argument("--crash-after-pages", type=int, default=0)
    sy.add_argument("--cap", type=int, default=10000, help="search result cap; lower it to watch slice splitting")
    args = ap.parse_args(argv)
    out = ROOT / getattr(args, "out", "outputs/run")
    try:
        if args.cmd == "run":
            client = get_client()
            res = run_change(ROOT, out, _now(args), client=client)
            m, c = res["manifest"], res["change"]
            print(f"run {m['run_id']}  gate={'PASSED' if c['gate']['passed'] else 'FAILED'}  weights_changed={len(c['rules_diff'])}  "
                  f"windows={ {k: v['window_days'] for k, v in c['windows'].items()} }  review_items={len(res['review'])}")
            print(f"model: {m['model']}")
            print(f"change set: {(out / 'change_set.json').relative_to(ROOT)}  sha256={m['change_sha256']}")
            print("next: python agent.py show")
        elif args.cmd == "show":
            m = read_json(out / "manifest.json")
            print((out / "change_report.md").read_text())
            print(f"To approve (named human only): python agent.py approve --approver <your id> --sha256 {m['change_sha256']}")
        elif args.cmd == "approve":
            cfg = json.loads((ROOT / "config/approvers.json").read_text())
            rec = approval.approve(out, args.sha256, args.approver, _now(args), cfg)
            print(f"approved by {rec['approver_name']} until {rec['expires_at']}")
        elif args.cmd == "release":
            for p in approval.release(out, _now(args)):
                print(f"released {p.relative_to(ROOT)} (local file; nothing was written to any CRM)")
        elif args.cmd == "verify-audit":
            for f in ("audit.jsonl", "approvals.jsonl"):
                if (out / f).exists():
                    print(f, *verify(out / f))
        elif args.cmd == "notes":
            client = get_client()
            with open(ROOT / args.file, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    res = classify_v2(row["note"], client=client)
                    q = f'  quote="{res["quote"]}"' if res["quote"] else ""
                    print(f"{row['note_id']:5s} {res['code']:19s} source={res['source']:10s}{'  REVIEW' if res['review'] else ''}{q}")
        elif args.cmd == "segments":
            with open(ROOT / args.file, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    print(f"{row['account_id']:10s} employees={row['employees']!r:14s} -> {segment_of(row['employees']):7s} bounds={parse_employees(row['employees'])}")
        elif args.cmd == "sync":
            from evals.connector_demo import demo
            print(demo(ROOT, out, args.flavour, args.inject_429, args.crash_after_pages, args.cap))
    except (approval.ApprovalError, SplitError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
