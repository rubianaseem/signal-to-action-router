"""Static-threshold, rules-only baseline: what many teams run today.

Fixed points per event (same weights as rules.yaml), no dedupe, no recency decay, no caps, no ICP or lifecycle
multiplier, no injection screen. Identity = exact domain (lowercase, leading www. removed) or CRM account id; no
aliases, subdomains or hierarchy. Owner = CRM owner field as-is, else first territory owner. Unknown domains dropped.
"""
from __future__ import annotations

from rsr.classify import keyword_label
from rsr.ingest import read_events
from rsr.routing import Router


def run_baseline(events_path, accounts: dict, rules: dict, owners_cfg: dict) -> dict:
    raw, _ = read_events(events_path)
    by_dom = {a["domain"].lower(): aid for aid, a in accounts.items()}
    pts = {}
    for ev in raw:
        aid = ev.get("account_id") if ev.get("account_id") in accounts else None
        if not aid:
            d = (ev.get("domain") or str(ev.get("email") or "").split("@")[-1]).strip().lower()
            d = d[4:] if d.startswith("www.") else d
            aid = by_dom.get(d)
        if not aid:
            continue
        typ = ev.get("type")
        if typ in rules.get("free_text_types", []):
            typ = keyword_label(str(ev.get("text") or ""), typ)[0]
        pts[aid] = pts.get(aid, 0) + rules["signals"].get(typ, {"weight": 0})["weight"]
    router = Router(owners_cfg, accounts)
    out = {}
    for aid, p in pts.items():
        if p < rules["thresholds"]["route"]:
            continue
        owner = accounts[aid].get("owner_id")
        if not owner:
            cands, _ = router.territory(accounts[aid])
            owner = cands[0]
        out[aid] = {"decision": "route" if owner != owners_cfg["review_queue"] else "review", "owner": owner,
                    "priority": "high" if p >= rules["thresholds"]["high"] else "normal", "score": p}
    return out
