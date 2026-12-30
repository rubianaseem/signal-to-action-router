"""Load exports through slice 2's ingest (vendored), attach segments, and attribute with a chosen window policy."""
from __future__ import annotations

import copy
from datetime import datetime
from pathlib import Path

from sofl.attribution import attribute
from sofl.identity import Resolver
from sofl.ingest import ingest_actions, ingest_activities, load_accounts, read_csv
from sofl.miniyaml import load_file
from sofl.util import parse_dt

from .segments import attribute_by_segment, segment_of

AS_OF = "2026-11-30T23:59:00Z"


def load_configs(root) -> tuple[dict, dict]:
    root = Path(root)
    return load_file(root / "config/feedback.yaml"), load_file(root / "config/joint.yaml")


def load_part(data_dir, part, known, as_of, accounts=None, activity_rows=None):
    data_dir = Path(data_dir)
    accounts = accounts or load_accounts(data_dir / "accounts.csv")
    res = Resolver(accounts)
    actions, dead_a, st_a = ingest_actions(read_csv(data_dir / part / "actions.csv"), accounts, known)
    rows = activity_rows if activity_rows is not None else read_csv(data_dir / part / "activities.csv")
    acts, dead_b, st_b = ingest_activities(rows, res, as_of=as_of)
    return {"actions": actions, "activities": acts, "dead_letters": dead_a + dead_b, "stats": {"actions": st_a, "activities": st_b}}


def segment_map(accounts: dict) -> dict:
    return {aid: segment_of(a.get("employees", "")) for aid, a in accounts.items()}


def attribute_fixed(part, cfg, as_of, window_days, seg_map, client=None, log=None):
    c = copy.deepcopy(cfg)
    c["attribution"]["window_days"] = window_days
    rows, st = attribute(part["actions"], part["activities"], c, as_of, client=client, log=log)
    for r in rows:
        r["segment"] = seg_map.get(r["account_id"], "UNKNOWN")
    return rows, st


def attribute_segmented(part, cfg, as_of, windows, seg_map, client=None, log=None):
    return attribute_by_segment(part["actions"], part["activities"], cfg, as_of, windows, seg_map, client=client, log=log)


def before(rows, cut: datetime):
    return [r for r in rows if r["routed_at"] < cut]


def after(rows, cut: datetime):
    return [r for r in rows if r["routed_at"] >= cut]


def as_of_dt():
    return parse_dt(AS_OF)
