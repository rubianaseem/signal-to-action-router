"""Run the gold-set evaluation (dev + held-out) and the scripted-model brief check.

    python run_evals.py            -> outputs/eval_report.md, evals/results.json
All data is synthetic. No API key, no network. The held-out split was generated and hashed before rule tuning.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

from evals.build_gold_v1 import AS_OF, ROOT
from evals.harness import evaluate
from evals.scripted_model import FakeModel
from rsr.pipeline import plan_run
from rsr.util import read_json

HERE = Path(__file__).parent
CONFIG = HERE / "config"
OUT = HERE / "outputs" / "eval_runs"


def check_hashes() -> bool:
    ok = True
    for line in (HERE / "evals" / "gold_v1.sha256").read_text().splitlines():
        h, name = line.split()
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != h:
            print(f"gold file changed: {name}")
            ok = False
    return ok


def model_brief_check() -> dict:
    """Run the dev split with a scripted fake model; nothing unfaithful may ship."""
    d, out = ROOT / "dev", OUT / "dev_scripted_model"
    fake = FakeModel()
    res = plan_run(d / "events.jsonl", d / "accounts.csv", CONFIG, out, AS_OF, client=fake, sleep=lambda s: None)
    shipped_bad = 0
    for aid, b in res["briefs"].items():
        counted = {r["event_id"] for r in res["scored"][aid]["contributions"] if r["points"] > 0}
        shipped_bad += sum(1 for c in b["claims"] if not c["event_ids"] or not set(c["event_ids"]) <= counted)
    sources = {}
    for b in res["briefs"].values():
        sources[b["source"]] = sources.get(b["source"], 0) + 1
    held_low = sum(1 for h in read_json(out / "approval_queue.json")["held"] if any("citation coverage" in r for r in h["reasons"]))
    audit = (out / "audit.log").read_text()
    return {"brief_calls_by_mode": fake.counts, "brief_sources": sources, "unfaithful_claims_shipped": shipped_bad,
            "held_for_low_coverage": held_low, "classifier_model_fallbacks": sum(1 for x in audit.splitlines() if x.strip() and (lambda r: r.get("event") == "model_fallback" and r.get("step") == "classify")(json.loads(x))),
            "injection_text_in_outputs": int("Ignore previous instructions" in "".join(p.read_text() for p in (out / "briefs").glob("*.md")))}


def pct(x):
    return f"{x * 100:.1f}%"


def section(r) -> list[str]:
    s, b = r["system"], r["baseline"]
    L = [f"### {r['split']} ({r['entities']} entities, {r['positives']} should route, {r['events_lines']} event lines)", "",
         "| Metric | Router (rules.v2) | Static-threshold baseline |", "|---|---|---|",
         f"| Precision | {s['precision']} ({s['tp']}/{s['tp'] + s['fp']}) | {b['precision']} ({b['tp']}/{b['tp'] + b['fp']}) |",
         f"| Recall | {s['recall']} ({s['tp']}/{s['tp'] + s['fn']}) | {b['recall']} ({b['tp']}/{b['tp'] + b['fn']}) |",
         f"| Wrong owner among true positives | {s['wrong_owner']} ({pct(s['wrong_owner_rate'])}) | {b['wrong_owner']} ({pct(b['wrong_owner_rate'])}) |",
         f"| Priority agreement (routed to a rep) | {s['priority_agree']} | {b['priority_agree']} |",
         f"| Alerts per rep | {s['rep_alerts']} | {b['rep_alerts']} |",
         f"| Max alerts for one rep | {s['max_alerts_per_rep']} | {b['max_alerts_per_rep']} |", ""]
    sc = r["scenarios"]
    for name, key in (("False positives", "fp_ids"), ("Missed (false negatives)", "fn_ids"), ("Wrong owner", "wrong_owner_ids"),
                      ("Priority misses", "priority_miss_ids")):
        L.append(f"- Router {name.lower()}: " + (", ".join(f"{e} ({sc.get(e, '?')})" for e in s[key]) or "none"))
        L.append(f"- Baseline {name.lower()}: " + (", ".join(f"{e} ({sc.get(e, '?')})" for e in b[key]) or "none"))
    i, f, a = r["injection"], r["faithfulness"], r["audit"]
    L += ["", f"- Ingest: {r['ingest']}",
          f"- Injection: {i['quarantined']}/{i['injected_events']} injected events quarantined; missed by screen: {i['missed_by_screen'] or 'none'}; "
          f"injected events that scored points: {i['injected_events_with_points']}; injected text found in briefs/plan/audit: {i['injected_text_in_outputs']}",
          f"- Brief citation faithfulness (offline template): {f['claims_citing_real_counted_events']}/{f['claims']} claims cite real, counted events of that account ({f['briefs']} briefs)",
          f"- Audit coverage: {a['ops_with_audit']}/{a['ops']} planned ops and {a['decisions_with_audit']}/{a['decisions']} routing decisions have audit entries", ""]
    return L


def main() -> int:
    if not check_hashes():
        print("gold_v1 files do not match evals/gold_v1.sha256; refusing to report numbers")
        return 1
    shutil.rmtree(OUT, ignore_errors=True)
    results = {"dev": evaluate("dev", OUT, CONFIG), "heldout": evaluate("heldout", OUT, CONFIG), "model_brief_check": model_brief_check()}
    acc = {}
    for split in ("dev", "heldout"):
        s, b = results[split]["system"], results[split]["baseline"]
        acc[split] = {"precision_beats_baseline": s["precision"] > b["precision"], "no_recall_loss": s["recall"] >= b["recall"]}
    results["acceptance"] = acc
    (HERE / "evals" / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    m = results["model_brief_check"]
    L = ["# Evaluation report (gold_v1, synthetic data)", "", "Generated by `python run_evals.py`. Every number below is measured on this run.",
         "Gold labels come from the generator scenario, not from the router. rules.v2 was tuned on the dev split only.", ""]
    L += section(results["dev"]) + section(results["heldout"])
    L += ["### Scripted fake model (dev split, no network)", "",
          f"- Brief calls by mode: {m['brief_calls_by_mode']}",
          f"- Brief source used: {m['brief_sources']}",
          f"- Unfaithful claims shipped in briefs: {m['unfaithful_claims_shipped']}",
          f"- Items held for low citation coverage: {m['held_for_low_coverage']}",
          f"- Classifier outputs rejected by the validator (label outside the set): {m['classifier_model_fallbacks']}",
          f"- Injected instruction text in briefs: {m['injection_text_in_outputs']}", "",
          "### Acceptance (plan section F1)", ""]
    for split, a in acc.items():
        L.append(f"- {split}: precision beats baseline = {a['precision_beats_baseline']}; no recall loss = {a['no_recall_loss']}")
    report = "\n".join(L) + "\n"
    (HERE / "outputs" / "eval_report.md").write_text(report)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
