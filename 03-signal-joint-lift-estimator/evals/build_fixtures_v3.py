"""Build the versioned synthetic fixtures v3: data/train, data/heldout, data/accounts.csv and data/SPLIT.json.

Messiness comes from slice 2's messify (vendored unchanged in sofl_evals/). The held-out files are hashed into
data/SPLIT.json when they are written; agent.py and run_evals.py refuse to run the backtest if a hash changes.
    python -m evals.build_fixtures_v3            (already run; re-running with the same seed gives identical files)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from evals.world_v3 import SPLIT_DATE, generate, make_accounts
from sofl.rules import load_rules
from sofl.util import sha256_file
from sofl_evals.messify import messify, write_csv

ROOT = Path(__file__).resolve().parent.parent
ACTION_FIELDS = ["action_id", "account_id", "routed_at", "rules_version", "score", "signals", "icp_tier", "owner_id", "arm", "p_worked", "open_opp_at_route"]
ACT_FIELDS = ["activity_id", "action_id", "account_id", "contact_email", "type", "ts", "owner_id", "status", "text"]
SEED = 20261130


def build(data_dir, seed=SEED, per_week=500):
    data_dir = Path(data_dir)
    rules = load_rules(ROOT / "config/rules.v2.yaml")
    accounts = make_accounts()
    world = generate(rules, seed=seed, accounts=accounts, per_week=per_week)
    train_ids = {a["action_id"] for a in world["actions"] if a["routed_at"] < SPLIT_DATE}
    counts = {}
    for name, keep in (("train", lambda i: i in train_ids), ("heldout", lambda i: i not in train_ids)):
        acts_ = [a for a in world["actions"] if keep(a["action_id"])]
        ids = {a["action_id"] for a in acts_}
        w = {"accounts": accounts, "actions": acts_, "activities": [r for r in world["activities"] if r["action_id"] in ids]}
        gold = [g for g in world["gold"] if g["action_id"] in ids]
        a_rows, act_rows = messify(w, seed=1 if name == "train" else 2)
        d = data_dir / name
        write_csv(d / "actions.csv", a_rows, ACTION_FIELDS)
        write_csv(d / "activities.csv", act_rows, ACT_FIELDS)
        write_csv(d / "gold.csv", gold, list(gold[0]))
        counts[name] = len(acts_)
    acc_rows = [{"account_id": a["account_id"], "domain": a["domain"], "domain_aliases": ";".join(a["aliases"]), "icp_tier": a["icp"],
                 "owner_id": a["owner_id"], "employees": a["employees"]} for a in accounts.values()]
    write_csv(data_dir / "accounts.csv", acc_rows, list(acc_rows[0]))
    seg_gold = [{"account_id": a["account_id"], "segment": a["segment"], "employees_true": a["employees_true"]} for a in accounts.values()]
    write_csv(data_dir / "accounts_gold.csv", seg_gold, list(seg_gold[0]))
    split = {"fixtures_version": "v3", "seed": seed, "split_date": SPLIT_DATE.strftime("%Y-%m-%d"),
             "unobserved_below_threshold_not_exported": world["unobserved"], "counts": counts,
             "heldout_sha256": {f: sha256_file(data_dir / "heldout" / f) for f in ("actions.csv", "activities.csv", "gold.csv")},
             "accounts_sha256": sha256_file(data_dir / "accounts.csv")}
    return split


def main():
    split = build(ROOT / "data")
    split["note"] = "Hashed when the fixtures were built, before any slice 3 estimator, window or classifier code existed in jle/."
    split["locked_at"] = sys.argv[1] if len(sys.argv) > 1 else ""
    (ROOT / "data/SPLIT.json").write_text(json.dumps(split, indent=2, sort_keys=True) + "\n")
    print(json.dumps(split, indent=2))


if __name__ == "__main__":
    main()
