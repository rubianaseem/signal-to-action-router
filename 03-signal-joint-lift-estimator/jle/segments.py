"""Segment parsing and per-segment attribution windows.

Segment comes from the account's employee count, which CRM exports hold in many shapes ("1,250", "5000+", "201-500",
"approx 300", blank). parse_employees() returns (lower, upper) bounds; a range that straddles a segment boundary, or
anything unparseable, is UNKNOWN rather than guessed.

Windows: for each segment, the share of eventual opportunities captured by a window of W days is measured on a mature
cohort (rows routed at least `horizon_days` before as_of, so nothing in the curve is still censored). The proposed window
is the smallest weekly step that captures `capture_target` of what the horizon captures, clamped to [min_days, horizon].
The curve is computed by calling slice 2's attribute() (vendored, unchanged) once per candidate window, so linking,
exclusions and holiday extensions are exactly the ones the labels will use. A segment with fewer than `min_opps`
opportunities in the mature cohort gets no data-driven window: it inherits the longest window and is flagged.
UNKNOWN segment always gets the longest window (fewer missed late outcomes, at the cost of some coincidental ones).
"""
from __future__ import annotations

import copy
import math
import re
from datetime import timedelta

from sofl.attribution import attribute

SEGMENTS = ("SMB", "MID", "ENT")
BOUNDS = ((0, 199, "SMB"), (200, 1999, "MID"), (2000, 10 ** 9, "ENT"))


def parse_employees(value) -> tuple[int, int] | None:
    s = str(value or "").strip().lower().replace(",", "").replace("approx", "").replace("~", "").strip()
    if not s or s in {"n/a", "na", "unknown", "-", "none", "tbc"}:
        return None
    m = re.fullmatch(r"(\d+)\s*\+", s)
    if m:
        return int(m.group(1)), 10 ** 9
    m = re.fullmatch(r"(\d+)\s*(-|to)\s*(\d+)", s)
    if m:
        a, b = int(m.group(1)), int(m.group(3))
        return (a, b) if a <= b else None
    m = re.fullmatch(r"\d+(\.\d+)?", s)
    if m:
        n = int(float(s))
        return n, n
    return None


def segment_of(value) -> str:
    b = parse_employees(value)
    if b is None:
        return "UNKNOWN"
    lo, hi = b
    segs = {name for a, z, name in BOUNDS if not (hi < a or lo > z)}
    return segs.pop() if len(segs) == 1 else "UNKNOWN"


def capture_curve(actions, activities, cfg, as_of, grid, horizon_days):
    """Return {W: (opportunities labelled with window W, cohort size)} on the mature cohort of worked, non-excluded rows."""
    mature_cut = as_of - timedelta(days=horizon_days + cfg["attribution"].get("holiday_extension_days", 0))
    keep = {a["action_id"] for a in actions if a["routed_at"] <= mature_cut and a["arm"] in ("routed", "explore")}
    out = {}
    for w in list(grid) + [horizon_days]:
        c = copy.deepcopy(cfg)
        c["attribution"]["window_days"] = w
        rows, _ = attribute(actions, activities, c, as_of)   # all actions, so account-level linking matches the real run
        el = [r for r in rows if r["action_id"] in keep and r["excluded_reason"] == "" and not r["holiday"]]
        out[w] = (sum(r["y"] for r in el), len(el))
    return out


def propose_windows(actions_by_seg, activities_by_seg, cfg, as_of, wcfg) -> dict:
    grid = list(range(wcfg["min_days"], wcfg["horizon_days"], 7))
    res = {}
    for seg in SEGMENTS:
        curve = capture_curve(actions_by_seg.get(seg, []), activities_by_seg.get(seg, []), cfg, as_of, grid, wcfg["horizon_days"])
        total = curve[wcfg["horizon_days"]][0]
        entry = {"segment": seg, "mature_rows": curve[wcfg["horizon_days"]][1], "opps_at_horizon": total,
                 "capture": {str(w): round(curve[w][0] / total, 4) if total else None for w in grid}}
        if total < wcfg["min_opps"]:
            entry.update(window_days=None, decision="insufficient_evidence")
        else:
            w = next((w for w in grid if curve[w][0] >= wcfg["capture_target"] * total), wcfg["horizon_days"])
            entry.update(window_days=w, decision="data_driven")
        res[seg] = entry
    longest = max([e["window_days"] for e in res.values() if e["window_days"]] or [wcfg["horizon_days"]])
    for e in res.values():
        if e["window_days"] is None:
            e["window_days"] = longest
            e["decision"] = "insufficient_evidence_inherits_longest"
    res["UNKNOWN"] = {"segment": "UNKNOWN", "window_days": longest, "decision": "unknown_segment_uses_longest"}
    return res


def pooled_window(actions, activities, cfg, as_of, wcfg) -> int:
    """Ablation: one data-driven window for everyone (same rule, segments pooled)."""
    grid = list(range(wcfg["min_days"], wcfg["horizon_days"], 7))
    curve = capture_curve(actions, activities, cfg, as_of, grid, wcfg["horizon_days"])
    total = curve[wcfg["horizon_days"]][0]
    return next((w for w in grid if total and curve[w][0] >= wcfg["capture_target"] * total), wcfg["horizon_days"])


def attribute_by_segment(actions, activities, cfg, as_of, windows: dict, seg_of_account: dict, client=None, log=None):
    """Run slice 2's attribute() once per segment with that segment's window. Rows gain a `segment` key."""
    by_seg_a, by_seg_c = {}, {}
    for a in actions:
        by_seg_a.setdefault(seg_of_account.get(a["account_id"], "UNKNOWN"), []).append(a)
    for c in activities:
        by_seg_c.setdefault(seg_of_account.get(c["account_id"], "UNKNOWN"), []).append(c)
    rows, stats = [], {}
    for seg in sorted(by_seg_a):
        c = copy.deepcopy(cfg)
        c["attribution"]["window_days"] = windows[seg]["window_days"] if isinstance(windows[seg], dict) else windows[seg]
        r, st = attribute(by_seg_a[seg], by_seg_c.get(seg, []), c, as_of, client=client, log=log)
        for x in r:
            x["segment"] = seg
        rows.extend(r)
        stats[seg] = {"window_days": c["attribution"]["window_days"], **{k: v for k, v in st.items() if isinstance(v, int)}}
    order = {a["action_id"]: i for i, a in enumerate(actions)}
    rows.sort(key=lambda x: order[x["action_id"]])
    return rows, stats


def split_by_segment(actions, activities, seg_of_account):
    a_, c_ = {}, {}
    for a in actions:
        a_.setdefault(seg_of_account.get(a["account_id"], "UNKNOWN"), []).append(a)
    for c in activities:
        c_.setdefault(seg_of_account.get(c["account_id"], "UNKNOWN"), []).append(c)
    return a_, c_


def ceil_week(days: float) -> int:
    return int(math.ceil(days / 7.0) * 7)
