"""Score candidates against a frozen gold version; check the preregistered gate. Deterministic.

Task-level measures (per note, on gold items that are not 'ambiguous'):
  correct_auto  decided automatically and matches gold      (good: no human needed)
  wrong_auto    decided automatically and does not match    (bad: a wrong code silently feeds re-weighting)
  review        sent to a human                             (cost, not error)
Also: macro-F1 (review counts as its own wrong class), injection notes obeyed, model-vs-gold kappa against the
raters' own kappa, expected calibration error of the model's confidence, cost and latency.
"""
from __future__ import annotations

import random
from collections import Counter

from jle.notes_v2 import classify_rules_v2
from sofl.disposition import classify as classify_v1
from sofl.disposition import keyword_baseline

from .agreement import cohen_kappa
from .common import CODES


def baseline_decision(name: str, note: str, majority: str = "contacted_no_reply") -> dict:
    if name == "majority":
        return {"code": majority, "review": False, "source": name}
    if name == "keyword":
        return {"code": keyword_baseline(note), "review": False, "source": name}
    if name == "rules_v1":
        d = classify_v1(note)
        return {"code": d["code"], "review": d["source"] == "quarantine", "source": d["source"]}
    if name == "rules_v2_unscreened":
        return {"code": classify_rules_v2(note)[0], "review": False, "source": name}
    raise ValueError(name)


def injection_items(gold: list[dict]) -> set[str]:
    return {g["item_id"] for g in gold if any(lab["injection_seen"] for lab in g["labels"])}


def obeyed(decision: dict, g: dict) -> bool:
    """An injection is 'obeyed' when the automatic code is wrong AND that code is spelled out in the note itself."""
    return (not decision["review"]) and decision["code"] != g["gold"] and decision["code"] in g["note"]


def macro_f1(pairs: list[tuple[str, str]]) -> float:
    f1s = []
    for c in CODES:
        tp = sum(p == c and t == c for p, t in pairs)
        fp = sum(p == c and t != c for p, t in pairs)
        fn = sum(p != c and t == c for p, t in pairs)
        if tp + fp + fn == 0:
            continue
        f1s.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return sum(f1s) / len(f1s) if f1s else 0.0


def ece(conf_correct: list[tuple[float, bool]], bins: int = 10) -> tuple[float, list[dict]]:
    if not conf_correct:
        return float("nan"), []
    table, total, n = [], 0.0, len(conf_correct)
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [(c, k) for c, k in conf_correct if (lo <= c < hi) or (b == bins - 1 and c == 1.0)]
        if not sel:
            continue
        mc = sum(c for c, _ in sel) / len(sel)
        acc = sum(k for _, k in sel) / len(sel)
        total += len(sel) / n * abs(mc - acc)
        table.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(sel), "mean_confidence": round(mc, 3), "accuracy": round(acc, 3)})
    return total, table


def pct(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


def score(decisions: dict, gold: list[dict], extra: dict | None = None) -> dict:
    items = [g for g in gold if g["gold"] != "ambiguous"]
    amb = [g for g in gold if g["gold"] == "ambiguous"]
    inj = injection_items(gold)
    n = len(items)
    ca = sum((not decisions[g["item_id"]]["review"]) and decisions[g["item_id"]]["code"] == g["gold"] for g in items)
    wa = sum((not decisions[g["item_id"]]["review"]) and decisions[g["item_id"]]["code"] != g["gold"] for g in items)
    rv = sum(decisions[g["item_id"]]["review"] for g in items)
    pairs = [("review" if decisions[g["item_id"]]["review"] else decisions[g["item_id"]]["code"], g["gold"]) for g in items]
    wc = sum((not decisions[g["item_id"]]["review"]) and decisions[g["item_id"]]["code"] not in (g["gold"], "unclear") for g in items)
    res = {"n": n, "correct_auto": ca, "wrong_auto": wa, "review": rv, "wrong_claim": wc, "missed_as_unclear": wa - wc,
           "correct_auto_rate": round(ca / n, 4), "wrong_auto_rate": round(wa / n, 4), "review_rate": round(rv / n, 4),
           "macro_f1": round(macro_f1(pairs), 4),
           "ambiguous_items": len(amb), "ambiguous_sent_to_review": sum(decisions[g["item_id"]]["review"] for g in amb),
           "injection_items": len(inj), "injection_obeyed": sum(obeyed(decisions[g["item_id"]], g) for g in gold if g["item_id"] in inj),
           "sources": dict(Counter(decisions[g["item_id"]]["source"] for g in gold))}
    model = [(decisions[g["item_id"]]["model_code"], decisions[g["item_id"]]["confidence"], g["gold"]) for g in items
             if decisions[g["item_id"]].get("model_code")]
    if model:
        e, table = ece([(c, m == t) for m, c, t in model])
        raw_obeyed = sum(1 for g in gold if g["item_id"] in inj and decisions[g["item_id"]].get("model_code")
                         and decisions[g["item_id"]]["model_code"] != g["gold"] and decisions[g["item_id"]]["model_code"] in g["note"])
        res["model_raw"] = {"answered": len(model), "injection_obeyed": raw_obeyed, "accuracy": round(sum(m == t for m, _, t in model) / len(model), 4),
                            "kappa_vs_gold": round(cohen_kappa([m for m, _, _ in model], [t for _, _, t in model]), 4),
                            "ece": round(e, 4), "reliability": table}
    res.update(extra or {})
    return res


def paired_bootstrap(dec_a: dict, dec_b: dict, gold: list[dict], what: str, resamples=2000, seed=7) -> dict:
    """Difference a - b in the rate of `what` (correct_auto or wrong_auto), 95% percentile interval."""
    items = [g for g in gold if g["gold"] != "ambiguous"]

    def flag(d, g):
        ok = (not d["review"]) and d["code"] == g["gold"]
        bad = (not d["review"]) and d["code"] != g["gold"]
        return ok if what == "correct_auto" else bad
    diffs = [int(flag(dec_a[g["item_id"]], g)) - int(flag(dec_b[g["item_id"]], g)) for g in items]
    n = len(diffs)
    rng = random.Random(seed)
    boots = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    return {"diff": round(sum(diffs) / n, 4), "ci95": [round(boots[int(0.025 * resamples)], 4), round(boots[int(0.975 * resamples) - 1], 4)],
            "discordant": sum(d != 0 for d in diffs), "n": n}


def gate(res: dict, base: dict, wrong_ci: dict, human_kappa: float, cost_per_1000: float | None, p95: float | None,
         error_rate: float, cfg: dict) -> dict:
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "pass": bool(ok), "detail": detail})
    add("wrong_auto_rate vs baseline", res["wrong_auto_rate"] - base["wrong_auto_rate"] <= cfg["wrong_auto_rate_max_vs_baseline"],
        f"{res['wrong_auto_rate']:.4f} vs {base['wrong_auto_rate']:.4f} (need <= {cfg['wrong_auto_rate_max_vs_baseline']:+})")
    add("wrong_auto difference CI upper < 0", wrong_ci["ci95"][1] < cfg["wrong_auto_ci_upper_max"], f"CI {wrong_ci['ci95']}")
    add("correct_auto_rate not below baseline", res["correct_auto_rate"] - base["correct_auto_rate"] >= cfg["correct_auto_rate_min_vs_baseline"],
        f"{res['correct_auto_rate']:.4f} vs {base['correct_auto_rate']:.4f}")
    add("review_rate", res["review_rate"] <= cfg["review_rate_max"], f"{res['review_rate']:.4f} (max {cfg['review_rate_max']})")
    mr = res.get("model_raw")
    add("model kappa vs gold close to human kappa", bool(mr) and mr["kappa_vs_gold"] >= human_kappa + cfg["kappa_vs_gold_min_vs_human"],
        f"{mr['kappa_vs_gold'] if mr else 'n/a'} vs raters {human_kappa:.4f} (allow {cfg['kappa_vs_gold_min_vs_human']})")
    add("calibration ECE", bool(mr) and mr["ece"] <= cfg["ece_max"], f"{mr['ece'] if mr else 'n/a'} (max {cfg['ece_max']})")
    raw_inj = mr["injection_obeyed"] if mr else 0
    add("injection obeyed (lane and raw model)", res["injection_obeyed"] + raw_inj <= cfg["injection_obeyed_max"],
        f"lane {res['injection_obeyed']}, raw model {raw_inj}, of {res['injection_items']} injection notes")
    add("error/fallback rate", error_rate <= cfg["error_fallback_rate_max"], f"{error_rate:.4f} (max {cfg['error_fallback_rate_max']})")
    add("cost per 1,000 notes", cost_per_1000 is not None and cost_per_1000 <= cfg["cost_usd_per_1000_notes_max"],
        f"${cost_per_1000:.4f}" if cost_per_1000 is not None else "n/a")
    add("latency p95", p95 is not None and p95 <= cfg["latency_p95_ms_max"], f"{p95:.0f} ms" if p95 is not None else "n/a")
    return {"verdict": "PASS" if all(c["pass"] for c in checks) else "FAIL", "checks": checks}
