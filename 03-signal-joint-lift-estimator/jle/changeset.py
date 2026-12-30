"""Slice 3 run: windows per segment -> segmented attribution -> joint fit -> rules.v4 + windows.v1 candidates ->
held-out gate -> one change set, a review queue and a report. Deterministic; writes only under outputs/.

Nothing here writes to a CRM. The change set is approved by a named human against its SHA-256 (jle/approval.py).
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from sofl.audit import AuditLog
from sofl.backtest import evaluate
from sofl.ingest import load_accounts
from sofl.lift import eligible, per_signal
from sofl.reweight import propose
from sofl.rules import diff_rules, dump_rules, load_rules, rules_sha
from sofl.util import parse_dt, pii_hash, sha256_file, sha256_text, write_json

from .joint import fit, predict_logloss
from .joint_reweight import propose_joint
from .notes_v2 import classify_v2
from .pipeline import AS_OF, after, attribute_fixed, attribute_segmented, before, load_configs, load_part, segment_map
from .segments import propose_windows, split_by_segment
from .trace import Tracer

ROOT = Path(__file__).resolve().parent.parent
CODE_FILES = ["jle/__init__.py", "jle/segments.py", "jle/joint.py", "jle/joint_reweight.py", "jle/notes_v2.py", "jle/pipeline.py",
              "jle/changeset.py", "jle/approval.py", "jle/connector_contract.py", "VENDORED.sha256"]


class SplitError(Exception):
    pass


def verify_split(data_dir: Path) -> dict:
    split = json.loads((data_dir / "SPLIT.json").read_text())
    for f, h in split["heldout_sha256"].items():
        if sha256_file(data_dir / "heldout" / f) != h:
            raise SplitError(f"heldout/{f} changed after the split was hashed; refusing to backtest on it")
    if split.get("accounts_sha256") and sha256_file(data_dir / "accounts.csv") != split["accounts_sha256"]:
        raise SplitError("accounts.csv changed after the split was hashed; segments would move under the held-out rows")
    return split


def code_hashes(root) -> dict:
    return {f: sha256_file(Path(root) / f) for f in CODE_FILES if (Path(root) / f).exists()}


def windows_text(windows: dict) -> str:
    lines = ["# attribution windows v1 CANDIDATE (days). Not live. Released only after named human approval.",
             "# Synthetic-data run: do not copy these numbers to a real portal.", "version: windows.v1", "windows:"]
    for seg in ("SMB", "MID", "ENT", "UNKNOWN"):
        lines.append(f"  {seg}: {windows[seg]['window_days']}")
    return "\n".join(lines) + "\n"


def choose_lambda(rows, rules, jc):
    cut = parse_dt(jc["joint"]["dev_cut"] + "T00:00:00Z")
    scores = []
    for lam in jc["joint"]["lambda_grid"]:
        f = fit(before(rows, cut), rules, lam=lam, z=jc["joint"]["z"], change_z=jc["joint"]["change_z"])
        scores.append((round(predict_logloss(f, after(rows, cut), rules), 6), lam))
    scores.sort()
    return scores[0][1], [{"lambda": l, "dev_logloss": s} for s, l in sorted(scores, key=lambda x: x[1])]


def run(root, out_dir, now: datetime, client=None, data_dir=None, check_split=True, activity_rows_train=None) -> dict:
    root, out_dir = Path(root), Path(out_dir)
    data_dir = Path(data_dir) if data_dir else root / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in ("audit.jsonl", "approvals.jsonl"):
        (out_dir / f).unlink(missing_ok=True)
    shutil.rmtree(out_dir / "released", ignore_errors=True)
    tr_ = Tracer(out_dir / "trace.jsonl")
    cfg, jc = load_configs(root)
    r2 = load_rules(root / "config/rules.v2.yaml")
    as_of = parse_dt(AS_OF)
    with tr_.step("verify_split") as s:
        split = verify_split(data_dir) if check_split else {}
        s["checked"] = bool(check_split)
    log = AuditLog(out_dir / "audit.jsonl", clock=lambda: now)
    known = set(r2["signals"])
    with tr_.step("ingest") as s:
        accounts = load_accounts(data_dir / "accounts.csv")
        segs = segment_map(accounts)
        tr = load_part(data_dir, "train", known, as_of, accounts, activity_rows=activity_rows_train)
        ho = load_part(data_dir, "heldout", known, as_of, accounts)
        s.update(train_actions=len(tr["actions"]), heldout_actions=len(ho["actions"]), dead_letters=len(tr["dead_letters"]) + len(ho["dead_letters"]))
    with tr_.step("windows") as s:
        a_, c_ = split_by_segment(tr["actions"], tr["activities"], segs)
        windows = propose_windows(a_, c_, cfg, as_of, jc["windows"])
        s["windows"] = {k: v["window_days"] for k, v in windows.items()}
    with tr_.step("attribute") as s:
        tr_rows, tr_stats = attribute_segmented(tr, cfg, as_of, windows, segs)
        ho_rows, _ = attribute_segmented(ho, cfg, as_of, windows, segs)
        s.update(train_rows=len(tr_rows), heldout_rows=len(ho_rows))
    problems = []
    hold = [r for r in eligible(tr_rows) if r["arm"] == "holdout"]
    if len(hold) < cfg["reweight"]["min_holdout_rows"]:
        problems.append(f"holdout has {len(hold)} eligible rows, below {cfg['reweight']['min_holdout_rows']}; no proposal")
    with tr_.step("joint_fit") as s:
        lam, lam_scores = choose_lambda(tr_rows, r2, jc)
        jf = fit(tr_rows, r2, lam=lam, z=jc["joint"]["z"], change_z=jc["joint"]["change_z"])
        s.update(lambda_=lam, rows=jf["n_rows"])
    if problems:
        r4, decisions = dict(r2, version="rules.v4"), [{"decision": "refused_no_holdout"}]
    else:
        r4, decisions = propose_joint(r2, jf, jc["reweight"])
    with tr_.step("slice2_reference"):
        tr14, _ = attribute_fixed(tr, cfg, as_of, cfg["attribution"]["window_days"], segs)
        marg = per_signal(tr14, list(r2["signals"]), z=cfg["reweight"]["z"], min_eff_n=cfg["reweight"]["min_effective_n"])
        r3_marg, _ = propose(r2, marg, cfg)
    with tr_.step("backtest") as s:
        ev_rows = eligible(ho_rows)
        ev = {"rules.v2": evaluate(ev_rows, r2), "rules.v4 (this change set)": evaluate(ev_rows, r4, ref=r2),
              "slice 2 marginal proposal (reference)": evaluate(ev_rows, r3_marg, ref=r2)}
        s["eligible_heldout_rows"] = len(ev_rows)
    g = jc["gate"]
    v4 = ev["rules.v4 (this change set)"]
    window_changed = any(windows[k]["window_days"] != cfg["attribution"]["window_days"] for k in ("SMB", "MID", "ENT", "UNKNOWN"))
    gate_ok = (not problems) and bool(diff_rules(r2, r4)) and v4["auc_gain_vs_ref"] > 0 and v4["auc_gain_ci95"][0] > g["ci_floor"]
    cand = dump_rules(r4, header="rules.v4 CANDIDATE. Not live. Released only by `python agent.py release` after named human approval.\nSynthetic-data run: do not use these weights on a real account.")
    (out_dir / "rules.v4.candidate.yaml").write_text(cand, encoding="utf-8")
    wtxt = windows_text(windows)
    (out_dir / "windows.v1.candidate.yaml").write_text(wtxt, encoding="utf-8")
    with tr_.step("notes_v2") as s:
        notes_report, review_notes = _notes(tr["activities"] + ho["activities"], client, log.append)
        s.update(**{k: v for k, v in notes_report.items() if isinstance(v, int)})
    unknown_seg = sorted(a for a, sg in segs.items() if sg == "UNKNOWN")
    review = [{"kind": "weight_change", **d} for d in diff_rules(r2, r4)]
    review += [{"kind": "window_change", "segment": k, "old_days": cfg["attribution"]["window_days"], "new_days": windows[k]["window_days"],
                "decision": windows[k]["decision"]} for k in ("SMB", "MID", "ENT", "UNKNOWN")]
    review += [{"kind": "evidence_note", **d} for d in decisions if d["decision"] in ("collinear_hold", "insufficient_evidence", "deferred_max_changes")]
    review += [{"kind": "data_fix", "issue": "employee count unparseable or straddles a segment boundary", "accounts": len(unknown_seg),
                "sample_account_ids": unknown_seg[:5]}]
    review += review_notes
    change = {"from": {"rules": r2["version"], "window_days": cfg["attribution"]["window_days"]}, "to": {"rules": r4["version"], "windows": "windows.v1"},
              "rules_diff": diff_rules(r2, r4), "rules_decisions": decisions, "windows": windows,
              "joint_fit": {"lambda": lam, "lambda_dev_scores": lam_scores, "rows": jf["n_rows"], "estimates": jf["estimates"], "controls": jf["controls"]},
              "evidence": {"train_rows": len(tr_rows), "eligible": len(eligible(tr_rows)), "holdout_eligible": len(hold),
                           "excluded": _count(tr_rows, "excluded_reason"), "attribution_by_segment": tr_stats, "unknown_segment_accounts": len(unknown_seg)},
              "backtest_heldout": ev, "gate": {"passed": bool(gate_ok), "rule": g, "problems": problems, "window_changed": window_changed},
              "candidate_rules_sha256": sha256_text(cand), "candidate_windows_sha256": sha256_text(wtxt), "base_rules_sha256": rules_sha(r2),
              "config_sha256": {"feedback.yaml": sha256_file(root / "config/feedback.yaml"), "joint.yaml": sha256_file(root / "config/joint.yaml")},
              "code_sha256": code_hashes(root), "as_of": AS_OF, "heldout_sha256": split.get("heldout_sha256", {}),
              "limitations": ["synthetic and author-written data, including the world that produces outcomes",
                              "the held-out gate uses this run's own window labels; the evaluation harness also scores against simulator truth",
                              "joint model is linear in capped units: no interactions, recency decay not re-tuned",
                              "longer windows leave more recent rows unobserved (window_open) and can admit coincidental late opportunities",
                              "rep action (acted) inside attribution still uses slice 2's classifier; notes v2 feeds the rep-action report and review queue"]}
    write_json(out_dir / "change_set.json", change)
    chash = sha256_file(out_dir / "change_set.json")
    manifest = {"run_id": "run-" + chash[:12], "change_sha256": chash, "model": getattr(client, "name", "none (deterministic rules)"),
                "inputs": {"train_actions": sha256_file(data_dir / "train/actions.csv"), "train_activities": sha256_file(data_dir / "train/activities.csv")}}
    write_json(out_dir / "manifest.json", manifest)
    write_json(out_dir / "review_queue.json", review)
    write_json(out_dir / "notes_report.json", notes_report)
    write_json(out_dir / "dead_letters.json", [_scrub(d) for d in tr["dead_letters"] + ho["dead_letters"]])
    tr_.event("run_complete", change_sha256=chash, gate_passed=bool(gate_ok), weights_changed=len(change["rules_diff"]), writes_to_crm=0)
    tp = out_dir / "trace.jsonl"
    tp.write_text(tp.read_text().replace('"run_id": "pending"', f'"run_id": "{manifest["run_id"]}"'))
    log.append({"event": "run_complete", "run_id": manifest["run_id"], "change_sha256": chash, "gate_passed": bool(gate_ok),
                "weights_changed": len(change["rules_diff"]), "windows": {k: v["window_days"] for k, v in windows.items()},
                "review_items": len(review), "writes_to_crm": 0})
    (out_dir / "change_report.md").write_text(report_md(change, manifest), encoding="utf-8")
    return {"manifest": manifest, "change": change, "train_rows": tr_rows, "heldout_rows": ho_rows, "review": review}


def _notes(activities, client, log):
    rep = {"notes_seen": 0, "by_source": {}, "by_code": {}, "review": 0}
    review = []
    for a in activities:
        if a.get("status") or not a.get("text") or a["type"] not in ("TASK_UPDATED", "TASK_COMPLETED", "TASK_CLOSED"):
            continue
        r = classify_v2(a["text"], client=client, log=log)
        rep["notes_seen"] += 1
        rep["by_source"][r["source"]] = rep["by_source"].get(r["source"], 0) + 1
        rep["by_code"][r["code"]] = rep["by_code"].get(r["code"], 0) + 1
        if r["review"]:
            rep["review"] += 1
            review.append({"kind": "note", "activity_id": a.get("activity_id", ""), "source": r["source"], "reason": r["reason"]})
    rep["by_source"] = dict(sorted(rep["by_source"].items()))
    rep["by_code"] = dict(sorted(rep["by_code"].items()))
    return rep, review


def _count(rows, key):
    out = {}
    for r in rows:
        k = r[key] or "eligible"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def _scrub(d: dict) -> dict:
    row = d["row"]
    if isinstance(row, dict):
        row = {k: (pii_hash(v) if "email" in k else ("[note text withheld]" if k == "text" and v else v)) for k, v in row.items()}
    return {"row": row, "reason": d["reason"]}


def report_md(c: dict, m: dict) -> str:
    L = [f"# Change set {m['run_id']}", "", f"SHA-256 of change_set.json: `{m['change_sha256']}`", "",
         f"Held-out gate: **{'PASSED' if c['gate']['passed'] else 'FAILED'}**. Synthetic data; regression numbers, not field accuracy.", "",
         "## Attribution windows (days)", "", "| segment | slice 2 | proposed | decision | opportunities in mature cohort |", "|---|---|---|---|---|"]
    for k in ("SMB", "MID", "ENT", "UNKNOWN"):
        w = c["windows"][k]
        L.append(f"| {k} | {c['from']['window_days']} | {w['window_days']} | {w['decision']} | {w.get('opps_at_horizon', '')} |")
    L += ["", "## Proposed weight changes (rules.v2 -> rules.v4)", ""]
    L += [f"- {d['signal']}: weight {d['old']['weight']} -> {d['new']['weight']}, cap {d['old']['cap']} -> {d['new']['cap']}" for d in c["rules_diff"]] or ["- none"]
    L += ["", f"## Joint estimates (train, IPW ridge logistic, lambda {c['joint_fit']['lambda']})", "", "| signal | beta | 95% interval | VIF | rows with |", "|---|---|---|---|---|"]
    for e in c["joint_fit"]["estimates"]:
        if e.get("beta") is not None:
            L.append(f"| {e['signal']} | {e['beta']:+.3f} | {e['lo']:+.3f} to {e['hi']:+.3f} | {e['vif']} | {e['n_rows_with']} |")
    L += ["", "## Held-out backtest (time split, hashed before tuning; labels from the proposed windows)", "",
          "| ruleset | AUC | gain vs v2 (95% interval) | capture top 30% | precision at route | recall at route |", "|---|---|---|---|---|---|"]
    for k, v in c["backtest_heldout"].items():
        gain = f"{v['auc_gain_vs_ref']:+.4f} ({v['auc_gain_ci95'][0]:+.4f} to {v['auc_gain_ci95'][1]:+.4f})" if "auc_gain_vs_ref" in v else ""
        L.append(f"| {k} | {v['auc']} | {gain} | {v['capture_top30']} | {v['route_precision']} | {v['route_recall']} |")
    L += ["", "## Limitations", ""] + [f"- {x}" for x in c["limitations"]]
    return "\n".join(L) + "\n"
