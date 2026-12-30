"""Propose a new ruleset from joint estimates. Same guard rails as slice 2's reweight.propose (vendored), on joint numbers.

  1. Scale: k = total rules.v2 weight / total positive beta over signals with enough evidence, so total weight mass and
     the route threshold stay comparable. A weight w implies beta = w / k.
  2. A weight changes only if its implied beta lies OUTSIDE the change_z interval of the joint estimate.
  3. It moves `shrink` of the way to max(beta, 0) * k, at most max_relative_step per release, at most max_changes per
     release (largest standardised gap first). Caps keep their old cap/weight ratio.
  4. Not enough rows with the signal (min_rows_with) -> untouched. VIF above vif_hold -> untouched and flagged: the data
     cannot separate this signal from its companions, so the honest answer is "no change", not a guess.
"""
from __future__ import annotations

import copy


def propose_joint(rules_v2: dict, fit_res: dict, rc: dict, new_version="rules.v4") -> tuple[dict, list[dict]]:
    est = {e["signal"]: e for e in fit_res["estimates"]}
    ok = {t: e for t, e in est.items() if e.get("beta") is not None and e["n_rows_with"] >= rc["min_rows_with"]
          and (e.get("vif") is None or e["vif"] <= rc["vif_hold"])}
    pos_w = sum(rules_v2["signals"][t]["weight"] for t, e in ok.items() if e["beta"] > 0)
    pos_b = sum(e["beta"] for e in ok.values() if e["beta"] > 0)
    k = pos_w / pos_b if pos_b > 0 else 0.0
    notes, cands = [], []
    for t in rules_v2["signals"]:
        e = est.get(t, {})
        w = rules_v2["signals"][t]["weight"]
        if e.get("beta") is None or e.get("n_rows_with", 0) < rc["min_rows_with"]:
            notes.append({"signal": t, "decision": "insufficient_evidence", "n_rows_with": e.get("n_rows_with", 0)})
            continue
        if e.get("vif") is not None and e["vif"] > rc["vif_hold"]:
            notes.append({"signal": t, "decision": "collinear_hold", "vif": e["vif"]})
            continue
        if k <= 0:
            notes.append({"signal": t, "decision": "no_positive_effects_in_data"})
            continue
        implied = w / k
        if e["lo_change"] <= implied <= e["hi_change"]:
            notes.append({"signal": t, "decision": "unchanged_within_noise", "beta": e["beta"], "implied_beta": round(implied, 4)})
            continue
        target = max(0.0, e["beta"]) * k
        nw = w + rc["shrink"] * (target - w)
        nw = min(w * (1 + rc["max_relative_step"]), max(w * (1 - rc["max_relative_step"]), nw))
        gap = abs(e["beta"] - implied) / e["se"] if e["se"] else 0.0
        cands.append({"signal": t, "w": w, "new_w": nw, "gap": gap, "beta": e["beta"], "implied": implied})
    cands.sort(key=lambda c: (-c["gap"], c["signal"]))
    rules = copy.deepcopy(rules_v2)
    rules["version"] = new_version
    for i, c in enumerate(cands):
        t = c["signal"]
        if i >= rc["max_changes"]:
            notes.append({"signal": t, "decision": "deferred_max_changes", "beta": c["beta"]})
            continue
        old = rules_v2["signals"][t]
        nw = max(1, round(c["new_w"])) if c["new_w"] > 0.5 else 0
        if nw == old["weight"]:
            notes.append({"signal": t, "decision": "unchanged_rounding"})
            continue
        ratio = old["cap"] / old["weight"] if old["weight"] else 1
        rules["signals"][t] = {"weight": nw, "cap": max(nw, round(nw * ratio))}
        notes.append({"signal": t, "decision": "reweight", "old_weight": old["weight"], "new_weight": nw,
                      "beta": c["beta"], "implied_beta": round(c["implied"], 4), "standardised_gap": round(c["gap"], 2)})
    order = list(rules_v2["signals"])
    notes.sort(key=lambda n: order.index(n["signal"]))
    return rules, notes
