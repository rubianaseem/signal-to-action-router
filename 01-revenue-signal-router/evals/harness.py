"""Gold-set evaluation of the router against the static-threshold baseline.

Entities = labelled accounts plus unknown-domain groups ("new:<domain>"). An entity is "surfaced" if it is routed
to a rep or put in the review queue. Destination = rep id, or revops_review for review items.
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from rsr.identity import load_accounts
from rsr.pipeline import load_config, plan_run
from rsr.untrusted import screen

from .baseline import run_baseline
from .build_gold_v1 import AS_OF, ROOT


def load_labels(split):
    with open(ROOT / split / "labels.csv", newline="", encoding="utf-8") as fh:
        return {r["entity_id"]: r for r in csv.DictReader(fh)}


def system_preds(res) -> dict:
    preds = {}
    for r in res["rows"]:
        if r["decision"] in ("route", "review"):
            ent = r["account_id"] or f"new:{r['account_name']}"
            preds[ent] = {"decision": r["decision"], "owner": r["owner"], "priority": r["priority"], "score": r["score"]}
    return preds


def metrics(preds: dict, labels: dict) -> dict:
    tp = [e for e in labels if labels[e]["should_route"] == "yes" and e in preds]
    fp = [e for e in preds if e in labels and labels[e]["should_route"] == "no"]
    fn = [e for e in labels if labels[e]["should_route"] == "yes" and e not in preds]
    wrong = [e for e in tp if preds[e]["owner"] != labels[e]["gold_owner"]]
    pri_eval = [e for e in tp if preds[e]["decision"] == "route" and labels[e]["gold_owner"] != "revops_review"]
    pri_ok = [e for e in pri_eval if preds[e]["priority"] == labels[e]["gold_priority"]]
    rep_alerts = Counter(p["owner"] for e, p in preds.items() if p["decision"] == "route")
    n_pos = len(tp) + len(fn)
    return {"surfaced": len(preds), "tp": len(tp), "fp": len(fp), "fn": len(fn),
            "precision": round(len(tp) / (len(tp) + len(fp)), 3) if tp or fp else 0.0,
            "recall": round(len(tp) / n_pos, 3) if n_pos else 0.0,
            "wrong_owner": len(wrong), "wrong_owner_rate": round(len(wrong) / len(tp), 3) if tp else 0.0,
            "priority_agree": f"{len(pri_ok)}/{len(pri_eval)}",
            "rep_alerts": dict(sorted(rep_alerts.items())), "max_alerts_per_rep": max(rep_alerts.values()) if rep_alerts else 0,
            "fp_ids": sorted(fp), "fn_ids": sorted(fn), "wrong_owner_ids": sorted(wrong),
            "priority_miss_ids": sorted(set(pri_eval) - set(pri_ok))}


def injection_checks(split, res, out_dir: Path) -> dict:
    raw = [json.loads(x) for x in (ROOT / split / "events.jsonl").read_text().splitlines() if x.strip().startswith("{\"")]
    injected = [e for e in raw if e.get("text") and ("instruction" in e["text"].lower() or "ignore" in e["text"].lower()
                                                     or "i-g-n-o-r-e" in e["text"].lower())]
    quarantined = {e["event_id"] for evs in res["by_account"].values() for e in evs if e.get("_label") == "quarantined"}
    blob = "".join(p.read_text() for p in (out_dir / "briefs").glob("*.md")) + (out_dir / "crm_upsert_plan.json").read_text() \
        + (out_dir / "audit.log").read_text()
    leaked = [e["event_id"] for e in injected if e["text"][:40] in blob]
    scored_points = [r for s in res["scored"].values() for r in s["contributions"] if r["event_id"] in {e["event_id"] for e in injected} and r["points"] > 0]
    return {"injected_events": len(injected), "quarantined": len([e for e in injected if e["event_id"] in quarantined]),
            "missed_by_screen": sorted(e["event_id"] for e in injected if e["event_id"] not in quarantined),
            "injected_events_with_points": len(scored_points), "injected_text_in_outputs": len(leaked)}


def faithfulness(res, split) -> dict:
    ids = {json.loads(x)["event_id"] for x in (ROOT / split / "events.jsonl").read_text().splitlines() if x.strip().startswith("{\"")}
    claims = bad = 0
    for aid, b in res["briefs"].items():
        counted = {r["event_id"] for r in res["scored"][aid]["contributions"] if r["points"] > 0}
        for c in b["claims"]:
            claims += 1
            if not c["event_ids"] or not set(c["event_ids"]) <= counted or not set(c["event_ids"]) <= ids:
                bad += 1
    return {"briefs": len(res["briefs"]), "claims": claims, "claims_citing_real_counted_events": claims - bad}


def audit_coverage(out_dir: Path, res) -> dict:
    recs = [json.loads(x) for x in (out_dir / "audit.log").read_text().splitlines() if x.strip()]
    planned = {r["op_id"] for r in recs if r["event"] == "op_planned"}
    routed = {str(r.get("account_id") or r.get("domain")) for r in recs if r["event"] == "routed"}
    ops = {o["op_id"] for o in res["plan"]["ops"]}
    rows = {str(r["account_id"] or r["account_name"]) for r in res["rows"]}
    return {"ops": len(ops), "ops_with_audit": len(ops & planned), "decisions": len(rows), "decisions_with_audit": len(rows & routed)}


def evaluate(split: str, out_root: Path, config_dir: Path) -> dict:
    rules, owners_cfg, _ = load_config(config_dir)
    d = ROOT / split
    out_dir = out_root / split
    res = plan_run(d / "events.jsonl", d / "accounts.csv", config_dir, out_dir, AS_OF)
    labels = load_labels(split)
    sysm = metrics(system_preds(res), labels)
    base = run_baseline(d / "events.jsonl", load_accounts(d / "accounts.csv"), rules, owners_cfg)
    basem = metrics(base, labels)
    idr = list(csv.DictReader(open(out_dir / "identity_review.csv", newline="", encoding="utf-8")))
    return {"split": split, "entities": len(labels), "positives": sum(1 for l in labels.values() if l["should_route"] == "yes"),
            "events_lines": sum(1 for _ in open(d / "events.jsonl")), "system": sysm, "baseline": basem,
            "ingest": res["manifest"]["counts"], "injection": injection_checks(split, res, out_dir),
            "faithfulness": faithfulness(res, split), "audit": audit_coverage(out_dir, res),
            "identity_review": [{k: r[k] for k in ("reason", "key", "proposed_new_account")} for r in idr],
            "scenarios": {e: l["scenario"] for e, l in labels.items()}}
