"""Connector contract demo against the local fixture server (synthetic records, documented response shapes)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from evals.connector_fixtures import build
from jle.connector_contract import FixtureServer, SimClock, Transport, company_to_account, sync, to_activity_rows
from sofl.identity import Resolver
from sofl.util import parse_dt

SINCE, UNTIL, START = "2026-10-01T00:00:00Z", "2026-11-28T00:00:00Z", "2026-11-30T09:00:00Z"


def demo(root, out, flavour="hubspot", inject_429=2, crash_after_pages=0, cap=10000):
    out = Path(out) / flavour
    if (out / "tasks" / "DONE.json").exists() or not (out / "tasks" / "checkpoint.json").exists():
        shutil.rmtree(out, ignore_errors=True)        # fresh run; an unfinished checkpoint (after a crash) is resumed instead
    tasks, comps = build(flavour)
    clk = SimClock(parse_dt(START))
    events = []
    srv = FixtureServer(tasks, flavour, companies=comps, cap=cap, rate_limit_calls=set(range(2, 2 + inject_429)), clock=clk)
    tp = Transport(srv, clk, log=events.append)
    try:
        r = sync(tp, flavour, parse_dt(SINCE), parse_dt(UNTIL), out / "tasks", cap=cap, crash_after_pages=crash_after_pages, log=events.append)
    except KeyboardInterrupt:
        return f"crashed on purpose after {crash_after_pages} page(s); checkpoint kept in {out / 'tasks'}. Run the same command without --crash-after-pages to resume."
    rc = sync(tp, flavour, parse_dt(SINCE), parse_dt(UNTIL), out / "companies", obj="companies", cap=cap, max_staleness_hours=24 * 60)
    recs = [json.loads(l) for l in (out / "tasks/records.jsonl").read_text().splitlines()]
    crecs = [json.loads(l) for l in (out / "companies/records.jsonl").read_text().splitlines()]
    accs = {f"acc-{i:04d}": {"account_id": f"acc-{i:04d}", "domain": f"synco{i}.example", "aliases": []} for i in range(1, 61)}
    cmap, cdead = company_to_account(crecs, Resolver(accs))
    rows, dead = to_activity_rows(recs, flavour, cmap)
    (out / "activities.jsonl").write_text("".join(json.dumps(x, sort_keys=True) + "\n" for x in rows))
    (out / "dead_letters.json").write_text(json.dumps(dead + cdead, indent=2))
    in_range = sum(1 for t in tasks if parse_dt(SINCE) <= t["lastmodified"] <= parse_dt(UNTIL))
    return (f"{flavour}: {r['records']} tasks ({in_range} in range at source) in {r['pages']} pages, {rc['records']} companies; "
            f"429s honoured={sum(1 for e in events if e['event'] == 'rate_limited')}, slice splits={sum(1 for e in events if e['event'] == 'slice_split')}, "
            f"simulated wait {clk.slept:.1f}s; activity rows={len(rows)}, dead letters={len(dead) + len(cdead)} "
            f"({', '.join(sorted(set(d['reason'] for d in dead + cdead)))}); writes received by server={srv.writes_received}; over-rate calls={srv.over_rate}")
