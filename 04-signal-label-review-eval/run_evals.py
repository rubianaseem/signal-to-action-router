"""Every number in the README and docs/EVALUATION.md comes from this script. Synthetic data, no API key, about 10 s.

    python run_evals.py            # prints the report and writes outputs/eval_report.md + outputs/eval_results.json

It builds a fresh work directory, runs the labelling workflow with simulated raters, freezes gold v1, then scores
deterministic baselines and five SCRIPTED model profiles on the held-out split. Scripted profiles read the simulator's
answer key: their accuracy is set by me, so they test the harness and the gate, not any real model.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

from evals import pipeline
from evals.simkey import truth_by_item
from lre.common import ROOT, read_csv, read_json, read_jsonl, write_json
from lre.redact import has_pii

WORK = ROOT / "outputs" / "work_evals"
CANDIDATES = ["majority", "keyword", "rules_v1", "rules_v2", "sim:calibrated", "sim:overconfident", "sim:injection_follower",
              "sim:flaky", "sim:verbose"]


def label_quality(work: Path) -> dict:
    """Label sources against the simulator's answer key, held-out labelled items whose truth is not ambiguous."""
    truth = truth_by_item(work)
    gold = {g["item_id"]: g for g in read_jsonl(work / "gold" / "labels_v1.jsonl")}
    man = read_json(work / "packets" / "packets_manifest.json")
    items = [i for i, g in gold.items() if g["split"] == "heldout" and not truth[i]["ambiguous_alt"]]
    recs = {r["item_id"]: r for r in read_jsonl(work / "records.jsonl")}
    out = {"items": len(items)}
    pick = [recs[i]["rep_picklist"] for i in items]
    out["rep_picklist"] = {"blank_or_other": sum(p is None for p in pick),
                           "wrong_when_filled": sum(p is not None and p != truth[i]["true_code"] for i, p in zip(items, pick)),
                           "filled": sum(p is not None for p in pick)}
    first = [g["labels"][0]["code"] for g in (gold[i] for i in items)]
    out["single_rater"] = {"wrong": sum(c != truth[i]["true_code"] for i, c in zip(items, first))}
    out["gold_v1"] = {"wrong": sum(gold[i]["gold"] != truth[i]["true_code"] for i in items),
                      "wrong_agreed_by_both_raters": sum(gold[i]["gold"] != truth[i]["true_code"] and gold[i]["how"] == "agreed" for i in items),
                      "marked_ambiguous": sum(gold[i]["gold"] == "ambiguous" for i in items)}
    amb = [i for i, g in gold.items() if g["split"] == "heldout" and truth[i]["ambiguous_alt"]]
    out["truly_ambiguous_heldout"] = {"items": len(amb), "gold_marked_ambiguous": sum(gold[i]["gold"] == "ambiguous" for i in amb)}
    out["owner_conflicts_in_packets"] = sum(recs[i]["owner"] in rs for i, rs in man["assignment"].items())
    return out


def by_family(work: Path, cand: str) -> dict:
    truth = truth_by_item(work)
    rep = read_json(work / f"eval_{cand.replace(':', '_')}.json")
    del rep
    from lre.lane import decide
    rows = Counter()
    for g in read_jsonl(work / "gold" / "labels_v1.jsonl"):
        if g["split"] != "heldout" or g["gold"] == "ambiguous":
            continue
        fam = truth[g["item_id"]]["family"]
        kind = "heldout_only_phrasing" if re.match(r"^[a-z]{2}4", fam) else ("shared_phrasing" if re.match(r"^[a-z]{2}[1-3]", fam) else "other")
        d = decide(g["note"])
        rows[(kind, "n")] += 1
        rows[(kind, "correct")] += (not d["review"]) and d["code"] == g["gold"]
    return {k: {"n": rows[(k, "n")], "correct": rows[(k, "correct")]} for k in ("shared_phrasing", "heldout_only_phrasing", "other")}


def pii_scan(work: Path) -> dict:
    hits = {}
    for pat in ("packets/*.csv", "cache/*.jsonl", "traces_*.jsonl", "audit.jsonl", "approvals.jsonl", "gold/*.jsonl", "proposal_*.json"):
        n = 0
        for f in work.glob(pat):
            text = f.read_text(encoding="utf-8")
            n += sum(has_pii(line) for line in text.splitlines())
        hits[pat] = n
    return hits


def main() -> int:
    log = []
    pipeline.prepare(WORK, log.append)
    for c in CANDIDATES:
        code, out = pipeline.cli(WORK, "eval", "--candidate", c)
        log.append(out)
        if code:
            print(out)
            return 1
    log.append(pipeline.cli(WORK, "plan-sample", "--candidate", "sim:calibrated")[1])
    results = {"ingest": read_json(WORK / "ingest_stats.json"), "agreement": read_json(WORK / "agreement.json"),
               "gold_candidate": read_json(WORK / "gold_candidate.summary.json"), "label_quality": label_quality(WORK),
               "rules_v2_by_phrasing": by_family(WORK, "rules_v2"), "candidates": {}, "pii_lines_found": pii_scan(WORK),
               "sample_plan": read_json(WORK / "sample_plan.json")}
    for c in CANDIDATES:
        r = read_json(WORK / f"eval_{c.replace(':', '_')}.json")
        h = r["heldout"]
        results["candidates"][c] = {k: h[k] for k in ("n", "correct_auto", "wrong_claim", "missed_as_unclear", "review", "macro_f1",
                                                      "injection_obeyed", "ambiguous_items", "ambiguous_sent_to_review")}
        if r["gate"]:
            results["candidates"][c].update(model_raw={k: v for k, v in h["model_raw"].items() if k != "reliability"},
                                            ops=r["ops"], threshold=r["threshold"], gate=r["gate"]["verdict"],
                                            failed=[f"{x['check']}: {x['detail']}" for x in r["gate"]["checks"] if not x["pass"]],
                                            prompt_parity=r["prompt_parity"])
    write_json(ROOT / "outputs" / "eval_results.json", results)
    md = render(results)
    (ROOT / "outputs" / "eval_report.md").write_text(md, encoding="utf-8")
    print(md)
    shutil.rmtree(WORK)
    return 0


def render(r: dict) -> str:
    a, lq, c = r["agreement"], r["label_quality"], r["candidates"]
    L = ["# Evaluation report (synthetic data, generated by `python run_evals.py`)", "",
         "Scripted model profiles read the simulator's answer key; their accuracy is set by me. They test the harness and",
         "the gate, not any real model. No live model was called.", "",
         "## Labelling workflow", "",
         f"- Export: {r['ingest']['rows']} rows -> {r['ingest']['records']} records; {r['ingest']['exact_duplicates']} exact duplicates dropped, "
         f"{r['ingest']['conflicting_ids']} conflicting ids held, {r['ingest']['no_text']} blank notes; redacted {r['ingest']['redacted']}.",
         f"- Labelled: {r['ingest']['to_label']}; rater kappa dev {a['dev']['kappa']}, held-out {a['heldout']['kappa']} "
         f"(95% {a['heldout']['kappa_ci95'][0]} to {a['heldout']['kappa_ci95'][1]}), all {a['all']['kappa']}.",
         f"- Disagreement queue: {r['gold_candidate']['adjudicated']} items adjudicated; {r['gold_candidate']['ambiguous']} marked ambiguous.",
         f"- Owner conflicts in packets: {lq['owner_conflicts_in_packets']}.", "",
         f"Label sources vs the simulator's answer key ({lq['items']} held-out items with an unambiguous truth):", "",
         "| source | wrong | notes |", "|---|---|---|",
         f"| rep picklist | {lq['rep_picklist']['wrong_when_filled']} of {lq['rep_picklist']['filled']} filled | {lq['rep_picklist']['blank_or_other']} blank or Other |",
         f"| one rater | {lq['single_rater']['wrong']} of {lq['items']} | |",
         f"| gold v1 (two raters + adjudication) | {lq['gold_v1']['wrong']} of {lq['items']} | {lq['gold_v1']['wrong_agreed_by_both_raters']} where both raters agreed on the same wrong code |",
         "", f"Truly ambiguous held-out notes: {lq['truly_ambiguous_heldout']['items']}, marked ambiguous in gold: "
         f"{lq['truly_ambiguous_heldout']['gold_marked_ambiguous']} (the adjudicator is a simulated oracle).", "",
         "## Candidates on held-out gold v1 (ambiguous items excluded)", "",
         "| candidate | n | correct | wrong claim | missed as unclear | review | injection obeyed (lane / raw) | gate |", "|---|---|---|---|---|---|---|---|"]
    for name, x in c.items():
        raw = x.get("model_raw", {}).get("injection_obeyed", "-")
        L.append(f"| {name} | {x['n']} | {x['correct_auto']} | {x['wrong_claim']} | {x['missed_as_unclear']} | {x['review']} | "
                 f"{x['injection_obeyed']} / {raw} | {x.get('gate', '-')} |")
    L += ["", "Gate failures (preregistered config/gate.json):", ""]
    for name, x in c.items():
        if x.get("failed"):
            L.append(f"- {name}: " + "; ".join(x["failed"]))
    L += ["", "Operations per scripted profile (tokens estimated, latency simulated):", "",
          "| candidate | threshold (dev) | ECE | kappa vs gold | cost per 1,000 notes | p95 ms | fallbacks | retry errors this run | prompt parity |",
          "|---|---|---|---|---|---|---|---|---|"]
    for name, x in c.items():
        if "ops" in x:
            o = x["ops"]
            L.append(f"| {name} | {x['threshold']} | {x['model_raw']['ece']} | {x['model_raw']['kappa_vs_gold']} | ${o['cost_usd_per_1000_notes']} | "
                     f"{o['latency_p95_ms']} | {o['fallbacks']} | {o['this_run']['attempt_errors']} | {x['prompt_parity']} |")
    f = r["rules_v2_by_phrasing"]
    L += ["", "## rules_v2 (slice 3, deterministic) by phrasing family, held-out", "",
          f"- Phrasing families shared with dev: {f['shared_phrasing']['correct']} of {f['shared_phrasing']['n']} correct.",
          f"- Phrasing families that appear only in held-out: {f['heldout_only_phrasing']['correct']} of {f['heldout_only_phrasing']['n']} correct.",
          f"- Other (sequences, foreign language, injections, unclear): {f['other']['correct']} of {f['other']['n']} correct.", "",
          "## PII lines found in packets, cache, traces, audit, approvals, gold and proposals", "", json.dumps(r["pii_lines_found"]), "",
          "## Sample size for a real labelled set (planning estimate)", ""]
    for row in r["sample_plan"]["rows"]:
        L.append(f"- to detect a drop of {row['detect_wrong_rate_drop']:.2f} in the wrong rate at 80% power: {row['notes_needed_80pct_power']} labelled notes")
    L.append(f"  (discordant share {r['sample_plan']['discordant_share']} taken from the scripted calibrated profile vs rules_v2, so treat it as a placeholder)")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    sys.exit(main())
