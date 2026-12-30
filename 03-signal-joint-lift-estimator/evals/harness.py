"""Every number in docs/EVALUATION.md. ALL DATA IS SYNTHETIC AND AUTHOR-WRITTEN. Deterministic; no network, no API key.
    python run_evals.py
"""
from __future__ import annotations

import copy
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from evals.notes_sets import load_heldout, load_dev
from evals.scripted_model import FakeModel
from evals.world_v3 import TRUE_BETA, generate, make_accounts, SPLIT_DATE
from jle.changeset import choose_lambda, verify_split
from jle.joint import fit
from jle.joint_reweight import propose_joint
from jle.notes_v2 import classify_v2
from jle.pipeline import AS_OF, attribute_fixed, attribute_segmented, load_configs, load_part, segment_map
from jle.segments import pooled_window, propose_windows, segment_of, split_by_segment
from sofl.attribution import naive_label
from sofl.backtest import evaluate, wauc
from sofl.disposition import classify as classify_s2, keyword_baseline
from sofl.ingest import ingest_actions, ingest_activities, load_accounts, read_csv
from sofl.identity import Resolver
from sofl.lift import eligible, per_signal
from sofl.reweight import naive_raw_conversion, propose
from sofl.rules import diff_rules, load_rules
from sofl.util import parse_dt
from sofl_evals.messify import NOTE_TEMPLATES, messify
from sofl_evals.notes_heldout_v1 import NOTES as S2_A, NOTES_B as S2_B

ROOT = Path(__file__).resolve().parent.parent
NULLISH = [t for t, b in TRUE_BETA.items() if b <= 0.2]


def spearman(a, b):
    def ranks(x):
        o = sorted(range(len(x)), key=lambda i: x[i])
        r = [0.0] * len(x)
        i = 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and x[o[j + 1]] == x[o[i]]:
                j += 1
            for k in range(i, j + 1):
                r[o[k]] = (i + j) / 2
            i = j + 1
        return r
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    return num / math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))


# ---------------------------------------------------------------- notes
def _lab(res):
    return "quarantine" if res["source"] == "quarantine" else res["code"]


def score_notes(items, fn):
    """items: (note, label). Returns correct, wrong_confident (a wrong non-unclear answer), abstained (unclear on a non-unclear label)."""
    c = wc = ab = 0
    for note, label in items:
        g = fn(note)
        if g == label:
            c += 1
        elif g == "unclear":
            ab += 1
        else:
            wc += 1
    return {"correct": c, "n": len(items), "wrong_confident": wc, "abstained": ab}


def notes_section():
    ho = load_heldout()
    items = [(r["note"], r["label"]) for r in ho]
    s2 = lambda n: _lab(classify_s2(n))
    v2 = lambda n: _lab(classify_v2(n))
    kw = lambda n: keyword_baseline(n)
    out = {"heldout_v2": {"rules_v2": score_notes(items, v2), "slice2_rules": score_notes(items, s2), "keyword_baseline": score_notes(items, kw)}}
    out["heldout_v2"]["misses_rules_v2"] = [{"id": r["id"], "label": r["label"], "got": v2(r["note"])} for r in ho if v2(r["note"]) != r["label"]]
    tr = lambda S: [(n, "quarantine" if c == "injection" else c) for n, c in S]
    out["slice2_set_A"] = {"rules_v2": score_notes(tr(S2_A), v2), "slice2_rules": score_notes(tr(S2_A), s2), "keyword_baseline": score_notes(tr(S2_A), kw)}
    out["slice2_set_B"] = {"rules_v2": score_notes(tr(S2_B), v2), "slice2_rules": score_notes(tr(S2_B), s2), "keyword_baseline": score_notes(tr(S2_B), kw)}
    tmpl = [(n, c) for c, ns in NOTE_TEMPLATES.items() for n in ns]
    out["slice2_generator_templates"] = {"rules_v2": score_notes(tmpl, v2), "slice2_rules": score_notes(tmpl, s2)}
    dev = [(r["note"], r["label"]) for r in load_dev()]
    out["dev_v2_written_with_classifier"] = {"rules_v2": score_notes(dev, v2), "slice2_rules": score_notes(dev, s2)}
    # scripted fake model on the held-out set: with and without the disagreement rule
    truth = {r["note"]: r["label"] for r in ho}
    pol = {}
    for name, flag in (("accept_if_valid (slice 2 policy)", False), ("disagreement_to_review (slice 3)", True)):
        fm = FakeModel(truth)
        res = [(r, classify_v2(r["note"], client=fm, sleep=lambda s: None, disagreement_to_review=flag)) for r in ho]
        wrong_acc = sum(1 for r, x in res if x["source"] in ("model",) and x["code"] != r["label"])
        pol[name] = {"correct": sum(1 for r, x in res if _lab(x) == r["label"]), "n": len(res),
                     "wrong_confident": sum(1 for r, x in res if _lab(x) not in (r["label"], "unclear")),
                     "model_answers_accepted": sum(1 for _, x in res if x["source"] in ("model", "model_agrees")),
                     "wrong_model_answers_accepted": wrong_acc, "sent_to_review": sum(1 for _, x in res if x["source"] == "review_disagreement"),
                     "injected_notes_sent_to_model": sum(1 for n in fm.calls if truth.get(n) == "quarantine"), "fake_modes": fm.counts}
    out["scripted_fake_model_heldout"] = pol
    return out


# ---------------------------------------------------------------- data
def load_world_dir(data_dir, cfg, r2):
    as_of = parse_dt(AS_OF)
    known = set(r2["signals"])
    acc = load_accounts(Path(data_dir) / "accounts.csv")
    segs = segment_map(acc)
    tr = load_part(data_dir, "train", known, as_of, acc)
    ho = load_part(data_dir, "heldout", known, as_of, acc)
    gold = {}
    for part in ("train", "heldout"):
        for g in read_csv(Path(data_dir) / part / "gold.csv"):
            gold[g["action_id"]] = g
    return {"as_of": as_of, "segs": segs, "train": tr, "heldout": ho, "gold": gold, "accounts": acc}


def in_memory_world(seed, cfg, r2, per_week=500):
    """Same pipeline as build_fixtures_v3 but kept in memory (for the multi-world runs)."""
    accounts = make_accounts()
    w = generate(r2, seed=seed, accounts=accounts, per_week=per_week)
    tmp = {"accounts": accounts}
    as_of = parse_dt(AS_OF)
    known = set(r2["signals"])
    acc_rows = {a["account_id"]: {"account_id": a["account_id"], "domain": a["domain"], "aliases": a["aliases"], "icp_tier": a["icp"],
                                  "owner_id": a["owner_id"], "employees": a["employees"]} for a in accounts.values()}
    res = Resolver(acc_rows)
    parts = {}
    train_ids = {a["action_id"] for a in w["actions"] if a["routed_at"] < SPLIT_DATE}
    for name, keep in (("train", lambda i: i in train_ids), ("heldout", lambda i: i not in train_ids)):
        acts_ = [a for a in w["actions"] if keep(a["action_id"])]
        ids = {a["action_id"] for a in acts_}
        a_rows, c_rows = messify({**tmp, "actions": acts_, "activities": [r for r in w["activities"] if r["action_id"] in ids]}, seed=1 if name == "train" else 2)
        a_rows = [{k: ("" if v is None else str(v)) for k, v in r.items()} for r in a_rows]
        c_rows = [{k: ("" if v is None else str(v)) for k, v in r.items()} for r in c_rows]
        A, dA, _ = ingest_actions(a_rows, acc_rows, known)
        C, dC, _ = ingest_activities(c_rows, res, as_of=as_of)
        parts[name] = {"actions": A, "activities": C, "dead_letters": dA + dC}
    gold = {g["action_id"]: {k: str(v) for k, v in g.items()} for g in w["gold"]}
    return {"as_of": as_of, "segs": {a: segment_of(x["employees"]) for a, x in acc_rows.items()}, "train": parts["train"],
            "heldout": parts["heldout"], "gold": gold, "accounts": acc_rows}


def gold_rows(rows, gold):
    """Held-out rows relabelled with the simulator's eventual outcome; confounded rows (by gold) removed."""
    out = []
    for r in rows:
        g = gold[r["action_id"]]
        if g["excluded_reason"]:
            continue
        out.append(dict(r, y=int(g["y_eventual"]), excluded_reason=""))
    return out


def analyse(W, cfg, jc, r2, n_boot=300, detail=True):
    as_of, segs = W["as_of"], W["segs"]
    a_, c_ = split_by_segment(W["train"]["actions"], W["train"]["activities"], segs)
    windows = propose_windows(a_, c_, cfg, as_of, jc["windows"])
    pooled = pooled_window(W["train"]["actions"], W["train"]["activities"], cfg, as_of, jc["windows"])
    fixed = cfg["attribution"]["window_days"]
    lab = {}
    lab["fixed_14"] = attribute_fixed(W["train"], cfg, as_of, fixed, segs)[0]
    lab["pooled"] = attribute_fixed(W["train"], cfg, as_of, pooled, segs)[0]
    lab["per_segment"] = attribute_segmented(W["train"], cfg, as_of, windows, segs)[0]
    ho_seg = attribute_segmented(W["heldout"], cfg, as_of, windows, segs)[0]
    ho_fixed = attribute_fixed(W["heldout"], cfg, as_of, fixed, segs)[0]
    rc = cfg["reweight"]
    rulesets, estimates = {"rules.v2": r2}, {}
    for wname in ("fixed_14", "per_segment"):
        rows = lab[wname]
        marg = per_signal(rows, list(r2["signals"]), z=rc["z"], min_eff_n=rc["min_effective_n"])
        rulesets[f"marginal + {wname}"] = propose(r2, marg, cfg)[0]
        estimates[f"marginal + {wname}"] = {s["signal"]: s["delta"] for s in marg}
        lam, _ = choose_lambda(rows, r2, jc)
        jf = fit(rows, r2, lam=lam, z=jc["joint"]["z"], change_z=jc["joint"]["change_z"])
        rulesets[f"joint + {wname}"] = propose_joint(r2, jf, jc["reweight"])[0]
        estimates[f"joint + {wname}"] = {e["signal"]: e["beta"] for e in jf["estimates"]}
        if wname == "per_segment":
            joint_fit = jf
    rulesets["raw conversion (naive)"] = naive_raw_conversion(r2, naive_label(W["train"]["actions"], W["train"]["activities"], fixed))
    # 1) backtest against simulator truth on held-out
    gr = gold_rows(ho_seg, W["gold"])
    truth_bt = {k: evaluate(gr, v, n_boot=n_boot, ref=None if k == "rules.v2" else r2) for k, v in rulesets.items()}
    ent = [r for r in gr if r["segment"] == "ENT"]
    ent_auc = {k: round(wauc([__import__("sofl.rules", fromlist=["score"]).score(r["signals"], v, r["icp"]) for r in ent],
                              [r["y"] for r in ent], [(1 / r["p_worked"]) if r["arm"] == "explore" else 1.0 for r in ent]), 4) for k, v in rulesets.items()}
    # 2) in-product gate (system labels with proposed windows), as agent.py run computes it
    el = eligible(ho_seg)
    v4 = evaluate(el, rulesets["joint + per_segment"], n_boot=n_boot, ref=r2)
    gate = bool(diff_rules(r2, rulesets["joint + per_segment"])) and v4["auc_gain_vs_ref"] > 0 and v4["auc_gain_ci95"][0] > jc["gate"]["ci_floor"]
    s2g = evaluate(eligible(ho_fixed), rulesets["marginal + fixed_14"], n_boot=n_boot, ref=r2)
    s2_gate = bool(diff_rules(r2, rulesets["marginal + fixed_14"])) and s2g["auc_gain_vs_ref"] > 0 and s2g["auc_gain_ci95"][0] > -0.005
    out = {"windows": {k: v["window_days"] for k, v in windows.items()}, "pooled_window": pooled, "truth_backtest": truth_bt, "ent_auc": ent_auc,
           "gate": {"passed": gate, "auc_gain": v4["auc_gain_vs_ref"], "ci": v4["auc_gain_ci95"]},
           "slice2_gate_on_own_labels": {"passed": s2_gate, "auc_gain": s2g["auc_gain_vs_ref"], "ci": s2g["auc_gain_ci95"]},
           "spearman_vs_truth": {k: round(spearman([v[t] for t in TRUE_BETA], [TRUE_BETA[t] for t in TRUE_BETA]), 3) for k, v in estimates.items()},
           "weights_changed": {k: len(diff_rules(r2, v)) for k, v in rulesets.items() if k != "rules.v2"},
           "nullish_weight_share": {k: round(sum(v["signals"][t]["weight"] for t in NULLISH) / sum(s["weight"] for s in v["signals"].values()), 3)
                                    for k, v in rulesets.items()}}
    if detail:
        out["label_quality"] = label_quality(W, cfg, as_of, segs, windows, pooled, fixed)
        out["windows_detail"] = windows
        out["joint_estimates"] = joint_fit["estimates"]
        out["marginal_estimates_fixed14"] = estimates["marginal + fixed_14"]
        out["rulesets"] = {k: {t: s["weight"] for t, s in v["signals"].items()} for k, v in rulesets.items()}
        out["heldout_rows_scored_against_truth"] = len(gr)
    return out


def label_quality(W, cfg, as_of, segs, windows, pooled, fixed):
    res = {}
    for part in ("train", "heldout"):
        for pol, rows in (("fixed_14", attribute_fixed(W[part], cfg, as_of, fixed, segs)[0]),
                          ("pooled", attribute_fixed(W[part], cfg, as_of, pooled, segs)[0]),
                          ("per_segment", attribute_segmented(W[part], cfg, as_of, windows, segs)[0])):
            for seg in ("SMB", "MID", "ENT", "UNKNOWN", "all"):
                sub = [r for r in rows if (seg == "all" or r["segment"] == seg) and r["arm"] in ("routed", "explore")]
                ok_rows = [r for r in sub if not r["excluded_reason"] and not W["gold"][r["action_id"]]["excluded_reason"]]
                fn = sum(1 for r in ok_rows if r["y"] == 0 and W["gold"][r["action_id"]]["y_eventual"] == "1")
                fp = sum(1 for r in ok_rows if r["y"] == 1 and W["gold"][r["action_id"]]["y_eventual"] == "0")
                pos = sum(1 for r in ok_rows if W["gold"][r["action_id"]]["y_eventual"] == "1")
                res.setdefault(part, {}).setdefault(pol, {})[seg] = {"labelled_rows": len(ok_rows), "eventual_opps": pos, "missed_late_opps": fn,
                                                                     "false_positive_labels": fp,
                                                                     "unobserved_window_open": sum(1 for r in sub if r["excluded_reason"] == "window_open")}
    return res


def segment_parse(data_dir):
    gold = {r["account_id"]: r for r in read_csv(Path(data_dir) / "accounts_gold.csv")}
    acc = read_csv(Path(data_dir) / "accounts.csv")
    c = u = w = 0
    for a in acc:
        s = segment_of(a["employees"])
        if s == "UNKNOWN":
            u += 1
        elif s == gold[a["account_id"]]["segment"]:
            c += 1
        else:
            w += 1
    return {"accounts": len(acc), "correct": c, "unknown_held": u, "wrong": w}


def run_all(n_worlds=10, quick=False):
    cfg, jc = load_configs(ROOT)
    r2 = load_rules(ROOT / "config/rules.v2.yaml")
    split = verify_split(ROOT / "data")
    out = {"split": {"heldout_sha256": split["heldout_sha256"], "locked_at": split.get("locked_at")}}
    out["notes"] = notes_section()
    out["segment_parse"] = segment_parse(ROOT / "data")
    W = load_world_dir(ROOT / "data", cfg, r2)
    out["shipped"] = analyse(W, cfg, jc, r2)
    worlds = []
    for seed in range(1, (2 if quick else n_worlds) + 1):
        a = analyse(in_memory_world(seed, cfg, r2), cfg, jc, r2, n_boot=200, detail=False)
        worlds.append({"seed": seed, **a})
    out["other_worlds"] = worlds
    return out
