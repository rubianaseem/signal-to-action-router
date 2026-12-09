"""CLI for slice 4. Every step reads and writes files under --work (default outputs/work). Nothing here writes to a CRM,
sends a message or calls Clay. Run `python agent.py -h`.

  ingest        export -> redacted, de-duplicated records; verifies the held-out lock
  packets       blind labelling packets, one per rater
  agree         validate returned labels, Cohen's kappa, disagreement queue
  adjudicate    validate adjudications, build the gold candidate and print its SHA-256
  freeze        named human approves the gold candidate by its SHA-256; writes an immutable gold version
  eval          score a candidate on the frozen gold set, check the preregistered gate, write a proposal
  approve       named human approves a proposal by its SHA-256 (refused if the gate failed)
  release       write the approved lane config in shadow mode (local file only)
  live-test     small budgeted test against the real Anthropic API; only with ANTHROPIC_API_KEY
  plan-sample   how many real labelled notes a real comparison would need
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from sofl.audit import AuditLog

from lre import approval, evaluate, labels, packets, power, prompt, split
from lre.common import ROOT, read_json, read_jsonl, sha256_file, write_json, write_jsonl
from lre.ingest import ingest
from lre.lane import decide
from lre.runner import Budget, BudgetError, Cache, RateLimiter, Runner

LCFG = ROOT / "config" / "labelling.json"
MCFG = ROOT / "config" / "model.json"
GCFG = ROOT / "config" / "gate.json"


def audit(work: Path) -> AuditLog:
    return AuditLog(work / "audit.jsonl")


def cmd_ingest(a):
    work = Path(a.work)
    data = Path(a.data)
    split.verify_lock(data, Path(a.export) if a.export else None)
    cfg = read_json(LCFG)
    recs, stats = ingest(Path(a.export) if a.export else data / "feedback_export.csv", cfg)
    split.assign(recs, data, cfg["dev_sample_size"])
    write_jsonl(work / "records.jsonl", recs)
    stats["to_label"] = {s: sum(r["to_label"] and r["split"] == s for r in recs) for s in ("dev", "heldout")}
    write_json(work / "ingest_stats.json", stats)
    audit(work).append({"event": "ingest", "rows": stats["rows"], "records": stats["records"], "ok": stats["ok"],
                        "export_sha256": sha256_file(Path(a.export) if a.export else data / "feedback_export.csv")})
    print(f"ingest: {stats['rows']} rows -> {stats['records']} records ({stats['ok']} ok, {stats['no_text']} no text, "
          f"{stats['conflicting_ids']} conflicting ids held, {stats['exact_duplicates']} exact duplicates dropped); "
          f"redacted {stats['redacted']}; to label {stats['to_label']}")


def _records(work):
    return {r["item_id"]: r for r in read_jsonl(work / "records.jsonl")}


def cmd_packets(a):
    work = Path(a.work)
    recs = list(_records(work).values())
    man = packets.build(recs, read_json(LCFG), work / "packets")
    audit(work).append({"event": "packets", "guideline_version": man["guideline_version"],
                        "packets": {k: v["packet_sha"] for k, v in man["packets"].items()}})
    for rater, p in man["packets"].items():
        print(f"packet {p['file']}: {len(p['items'])} items, sha {p['packet_sha'][:12]}")


def cmd_agree(a):
    work = Path(a.work)
    recs = _records(work)
    man = read_json(work / "packets" / "packets_manifest.json")
    labs, problems = labels.load_labels(work / "packets", work / "labels")
    rep = labels.agreement_report(labs, man["assignment"], recs)
    q = labels.disagreement_queue(labs, man["assignment"], recs)
    labels.write_queue(q, work / "disagreements.csv")
    write_json(work / "agreement.json", rep)
    (work / "label_problems.txt").write_text("\n".join(problems) + ("\n" if problems else ""), encoding="utf-8")
    audit(work).append({"event": "agreement", "kappa": {k: v["kappa"] for k, v in rep.items()}, "queue": len(q), "problems": len(problems)})
    for k, v in rep.items():
        print(f"agreement {k}: n={v['n']} agree={v['agree']} kappa={v['kappa']} (95% {v['kappa_ci95'][0]} to {v['kappa_ci95'][1]})")
    print(f"disagreement queue: {len(q)} items -> {work / 'disagreements.csv'}; label problems: {len(problems)}")


def cmd_adjudicate(a):
    work = Path(a.work)
    recs = _records(work)
    man = read_json(work / "packets" / "packets_manifest.json")
    labs, _ = labels.load_labels(work / "packets", work / "labels")
    q = labels.disagreement_queue(labs, man["assignment"], recs)
    adj, problems = labels.load_adjudications(work / "adjudications.csv", q, man["assignment"])
    if problems:
        (work / "adjudication_problems.txt").write_text("\n".join(problems) + "\n", encoding="utf-8")
    items, summary = labels.gold_candidate(labs, man["assignment"], adj, recs, read_json(work / "agreement.json"), read_json(LCFG))
    write_jsonl(work / "gold_candidate.jsonl", items)
    write_json(work / "gold_candidate.summary.json", summary)
    sha = sha256_file(work / "gold_candidate.jsonl")
    audit(work).append({"event": "gold_candidate", "sha256": sha, **summary, "adjudication_problems": len(problems)})
    print(f"gold candidate: {summary['items']} items ({summary['by_split']}), {summary['adjudicated']} adjudicated, "
          f"{summary['ambiguous']} ambiguous, skipped {summary['skipped']}, adjudication problems {len(problems)}")
    print(f"review it, then: python agent.py freeze --version v1 --approver \"<First Last>\" --sha {sha}")


def cmd_freeze(a):
    work = Path(a.work)
    cand = work / "gold_candidate.jsonl"
    rec = approval.approve(work / "approvals.jsonl", cand, "gold_set", a.approver, a.sha)
    prev = work / "gold" / f"labels_{a.previous}.jsonl" if a.previous else None
    man = labels.freeze(cand, work / "gold", a.version, rec, read_json(work / "agreement.json"), prev)
    audit(work).append({"event": "gold_frozen", "version": a.version, "sha256": man["sha256"], "approver": a.approver})
    print(f"frozen gold {a.version}: {man['items']} items, sha {man['sha256'][:12]}, approved by {a.approver}")


def make_candidate(name: str, work: Path, mcfg: dict, trace, sleep, clock, replay=False):
    """Return a Runner for model candidates, or None for rules-only ones."""
    if not (name.startswith("sim:") or name == "live"):
        return None
    if name.startswith("sim:"):
        from evals.sim_models import SimModel
        from evals.simkey import truth_by_note_hash
        client = SimModel(name[4:], truth_by_note_hash(work))
        price = mcfg["pricing"][mcfg["sim_pricing_as"]]
        max_usd = mcfg["eval_max_usd"]
    else:
        from lre.client import AnthropicHTTP
        client = AnthropicHTTP(mcfg["default_model"])
        price = mcfg["pricing"].get(client.model) or sys.exit(f"no price configured for {client.model}")
        max_usd = mcfg["live_test_max_usd"]
    cache = Cache(work / "cache" / (name.replace(":", "_") + ".jsonl"))
    return Runner(client, Budget(max_usd, price["input"], price["output"]), RateLimiter(mcfg["rpm"], clock=clock, sleep=sleep),
                  cache, attempts=mcfg["attempts"], base_delay=mcfg["base_delay_s"], sleep=sleep, trace=trace, replay=replay,
                  est_in=mcfg["est_input_tokens"], est_out=mcfg["est_output_tokens"])


class FakeClock:
    """Simulated time for scripted models: sleeping advances the clock instead of waiting."""
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def run_candidate(name: str, gold: list[dict], work: Path, threshold: float, mcfg: dict, trace, replay=False, clock=None):
    clk = clock or FakeClock()
    runner = make_candidate(name, work, mcfg, trace, clk.sleep if name.startswith("sim:") else time.sleep,
                            clk if name.startswith("sim:") else time.monotonic, replay)
    out = {}
    for g in gold:
        if name in ("majority", "keyword", "rules_v1", "rules_v2_unscreened"):
            out[g["item_id"]] = evaluate.baseline_decision(name, g["note"])
        else:
            out[g["item_id"]] = decide(g["note"], runner, threshold)
    return out, runner


def choose_threshold(name, dev, work, mcfg, trace) -> tuple[float, list]:
    if not name.startswith("sim:") and name != "live":
        return 0.0, []
    rows = []
    base, _ = run_candidate("rules_v2", dev, work, 0, mcfg, trace)
    raw, _ = run_candidate(name, dev, work, 0.0, mcfg, trace)  # one pass; thresholds re-applied from recorded confidences
    for t in mcfg["threshold_grid"]:
        dec = {}
        for i, d in raw.items():
            if d.get("confidence") is not None and d["confidence"] < t and d["source"] in ("model", "model_agrees", "disagreement"):
                dec[i] = {**d, "review": True, "source": "abstain", "code": "unclear"}
            else:
                dec[i] = d
        s = evaluate.score(dec, dev)
        rows.append({"threshold": t, "correct_auto": s["correct_auto"], "wrong_auto": s["wrong_auto"], "review": s["review"],
                     "objective": s["correct_auto"] - 2 * s["wrong_auto"]})
    best = max(rows, key=lambda r: (r["objective"], -r["threshold"]))
    return best["threshold"], rows


def cmd_eval(a):
    work = Path(a.work)
    mcfg, gcfg = read_json(MCFG), read_json(GCFG)
    gold_all = labels.load_gold(work / "gold", a.gold)
    gman = read_json(work / "gold" / f"labels_{a.gold}.manifest.json")
    split.verify_lock(Path(a.data))
    dev = [g for g in gold_all if g["split"] == "dev"]
    ho = [g for g in gold_all if g["split"] == "heldout"]
    traces = []
    tr = traces.append
    thr, grid = choose_threshold(a.candidate, dev, work, mcfg, lambda r: None)
    dec, runner = run_candidate(a.candidate, ho, work, thr, mcfg, tr, replay=a.replay)
    base, _ = run_candidate(gcfg["baseline"], ho, work, 0, mcfg, lambda r: None)
    res = evaluate.score(dec, ho)
    bres = evaluate.score(base, ho)
    wrong_ci = evaluate.paired_bootstrap(dec, base, ho, "wrong_auto", gcfg["bootstrap_resamples"], gcfg["bootstrap_seed"])
    corr_ci = evaluate.paired_bootstrap(dec, base, ho, "correct_auto", gcfg["bootstrap_resamples"], gcfg["bootstrap_seed"])
    human_k = gman["agreement"]["heldout"]["kappa"]
    ops = {}
    gate = None
    if runner:
        sent = [d for d in dec.values() if d["source"] != "quarantine"]
        answered = [d for d in sent if d["input_tokens"]]
        lat = [d["latency_ms"] for d in answered if d["latency_ms"] is not None]
        errs = sum(d["source"] == "fallback" for d in sent)
        b = runner.budget
        tok_in, tok_out = sum(d["input_tokens"] for d in answered), sum(d["output_tokens"] for d in answered)
        cost = b.cost(tok_in, tok_out)
        ops = {"model": runner.client.name, "notes_sent": len(sent), "answered": len(answered), "fallbacks": errs,
               "error_fallback_rate": round(errs / len(sent), 4) if sent else 0.0,
               "input_tokens": tok_in, "output_tokens": tok_out, "cost_usd": round(cost, 6),
               "cost_usd_per_1000_notes": round(cost / len(sent) * 1000, 4) if sent else None,
               "latency_p50_ms": round(evaluate.pct(lat, 0.5), 1) if lat else None, "latency_p95_ms": round(evaluate.pct(lat, 0.95), 1) if lat else None,
               "this_run": {"fresh_calls": b.calls, "spend_usd": round(b.spent, 6), "attempt_errors": sum(t.get("status") == "error" for t in traces),
                            "backoff_s": round(runner.backoff_s, 1), "cache_hits": sum(t.get("status") == "cache_hit" for t in traces)},
               "simulated": a.candidate.startswith("sim:")}
        gate = evaluate.gate(res, bres, wrong_ci, human_k, ops["cost_usd_per_1000_notes"], ops["latency_p95_ms"], ops["error_fallback_rate"], gcfg)
    report = {"candidate": a.candidate, "gold_version": a.gold, "gold_sha256": gman["sha256"], "gate_config_sha256": sha256_file(GCFG),
              "heldout_lock_sha256": sha256_file(Path(a.data) / "HELDOUT_LOCK.json"), "prompt_sha": prompt.PROMPT_SHA,
              "threshold": thr, "threshold_grid_dev": grid, "heldout": res, "baseline": {"name": gcfg["baseline"], **bres},
              "vs_baseline": {"wrong_auto": wrong_ci, "correct_auto": corr_ci}, "human_kappa_heldout": human_k, "ops": ops, "gate": gate,
              "prompt_parity": all(t.get("prompt_sha") == prompt.PROMPT_SHA[:16] for t in traces if "prompt_sha" in t)}
    safe = a.candidate.replace(":", "_")
    write_json(work / f"eval_{safe}.json", report)
    write_jsonl(work / f"traces_{safe}.jsonl", traces)
    if gate:
        prop = {"kind": "notes_lane", "mode": "shadow", "candidate": a.candidate, "threshold": thr, "prompt_sha": prompt.PROMPT_SHA,
                "gold_sha256": gman["sha256"], "eval_report_sha256": sha256_file(work / f"eval_{safe}.json"),
                "gate_verdict": gate["verdict"], "failed_checks": [c["check"] for c in gate["checks"] if not c["pass"]],
                "budgets": {"max_usd": runner.budget.max_usd, "rpm": mcfg["rpm"]}}
        write_json(work / f"proposal_{safe}.json", prop)
        audit(work).append({"event": "eval", "candidate": a.candidate, "gate": gate["verdict"], "proposal_sha256": sha256_file(work / f"proposal_{safe}.json")})
    print(f"eval {a.candidate:<24} heldout n={res['n']}: correct {res['correct_auto']:>3} wrong_claim {res['wrong_claim']:>3} "
          f"missed {res['missed_as_unclear']:>3} review {res['review']:>3} injection_obeyed {res['injection_obeyed']}"
          + (f" | gate {gate['verdict']}" if gate else ""))
    if gate:
        for c in gate["checks"]:
            if not c["pass"]:
                print(f"  FAIL {c['check']}: {c['detail']}")
        print(f"  proposal sha256 {sha256_file(work / f'proposal_{safe}.json')}")


def cmd_approve(a):
    work = Path(a.work)
    target = Path(a.proposal)
    prop = read_json(target)
    if prop.get("gate_verdict") != "PASS":
        raise approval.ApprovalError(f"REFUSED: the gate failed for {prop.get('candidate')} ({', '.join(prop.get('failed_checks', []))}); "
                                     "a failed proposal cannot be approved")
    rec = approval.approve(work / "approvals.jsonl", target, "notes_lane", a.approver, a.sha)
    print(f"approved {target.name} by {a.approver}, expires {rec['expires']}")


def cmd_release(a):
    work = Path(a.work)
    target = Path(a.proposal)
    rec = approval.check(work / "approvals.jsonl", target, "notes_lane")
    prop = read_json(target)
    if prop["mode"] != "shadow":
        raise approval.ApprovalError("REFUSED: this slice only releases in shadow mode")
    out = work / "release" / "notes_lane.json"
    if out.exists() and read_json(out).get("proposal_sha256") == sha256_file(target):
        print("release: already released (no change)")
        return
    write_json(out, {**prop, "proposal_sha256": sha256_file(target), "approved_by": rec["approver"], "approval_hash": rec["hash"],
                     "note": "Shadow mode: the lane runs beside rules_v2 and its codes are logged, never used for re-weighting."})
    audit(work).append({"event": "released", "mode": "shadow", "proposal_sha256": sha256_file(target), "approver": rec["approver"]})
    print(f"release: wrote {out} (shadow mode, approved by {rec['approver']})")


def cmd_live(a):
    work = Path(a.work)
    mcfg = read_json(MCFG)
    out = work.parent / "live" if a.out is None else Path(a.out)
    gold = [g for g in labels.load_gold(work / "gold", a.gold) if g["split"] == "heldout" and g["gold"] != "ambiguous"][: min(a.n, mcfg["live_test_max_notes"])]
    price = mcfg["pricing"][mcfg["default_model"]]
    est = Budget(min(a.max_usd, mcfg["live_test_max_usd"]), price["input"], price["output"]).preflight(
        len(gold), mcfg["est_input_tokens"], mcfg["est_output_tokens"], mcfg["attempts"])
    import os
    if not os.environ.get("ANTHROPIC_API_KEY"):
        out.mkdir(parents=True, exist_ok=True)
        (out / "NOT_RUN.md").write_text(
            "# Live model test: NOT RUN\n\nANTHROPIC_API_KEY was not set, so no request was sent to any model.\n\n"
            f"Preflight for {len(gold)} held-out notes on {mcfg['default_model']}: typical ${est['typical_usd']}, worst case "
            f"${est['worst_case_usd']} (cap ${est['max_usd']}).\n\nTo run it: set ANTHROPIC_API_KEY, then\n\n"
            f"    python agent.py live-test --n {len(gold)} --max-usd {est['max_usd']}\n", encoding="utf-8")
        print(f"live-test: NOT RUN (ANTHROPIC_API_KEY not set). Preflight: {len(gold)} notes, typical ${est['typical_usd']}, "
              f"worst ${est['worst_case_usd']}, cap ${est['max_usd']}. Wrote {out / 'NOT_RUN.md'}")
        return
    traces = []
    runner = make_candidate("live", work, {**mcfg, "live_test_max_usd": est["max_usd"]}, traces.append, time.sleep, time.monotonic)
    dec = {g["item_id"]: decide(g["note"], runner, a.threshold) for g in gold}
    base = {g["item_id"]: decide(g["note"], None) for g in gold}
    res, bres = evaluate.score(dec, gold), evaluate.score(base, gold)
    lat = [t["latency_ms"] for t in traces if t.get("status") == "ok"]
    rep = {"model": runner.client.name, "n": len(gold), "lane": res, "rules_v2": bres, "cost_usd": round(runner.budget.spent, 6),
           "input_tokens": runner.budget.in_tok, "output_tokens": runner.budget.out_tok,
           "latency_p50_ms": evaluate.pct(lat, 0.5), "latency_p95_ms": evaluate.pct(lat, 0.95), "preflight": est,
           "note": "Synthetic notes, live model. Small sample: read it as a smoke test, not a benchmark."}
    write_json(out / "live_report.json", rep)
    write_jsonl(out / "live_traces.jsonl", traces)
    print(f"live-test ({runner.client.name}, n={len(gold)}): lane correct_auto {res['correct_auto']} wrong_auto {res['wrong_auto']} "
          f"review {res['review']} vs rules_v2 {bres['correct_auto']}/{bres['wrong_auto']}/{bres['review']}; cost ${rep['cost_usd']}")


def cmd_plan(a):
    work = Path(a.work)
    rep = read_json(work / f"eval_{a.candidate.replace(':', '_')}.json")
    ci = rep["vs_baseline"]["wrong_auto"]
    p_disc = ci["discordant"] / ci["n"]
    rows = []
    for d in (0.03, 0.05, 0.08):
        rows.append({"detect_wrong_rate_drop": d, "notes_needed_80pct_power": power.mcnemar_n(p_disc, d)})
    write_json(work / "sample_plan.json", {"from": a.candidate, "discordant_share": round(p_disc, 4), "rows": rows})
    print(f"plan-sample (discordant share {p_disc:.3f} from {a.candidate} vs rules_v2): " +
          "; ".join(f"drop of {r['detect_wrong_rate_drop']:.2f} needs {r['notes_needed_80pct_power']} notes" for r in rows))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=str(ROOT / "outputs" / "work"))
    ap.add_argument("--data", default=str(ROOT / "data"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ingest"); s.add_argument("--export"); s.set_defaults(f=cmd_ingest)
    sub.add_parser("packets").set_defaults(f=cmd_packets)
    sub.add_parser("agree").set_defaults(f=cmd_agree)
    sub.add_parser("adjudicate").set_defaults(f=cmd_adjudicate)
    s = sub.add_parser("freeze"); s.add_argument("--version", required=True); s.add_argument("--approver", required=True)
    s.add_argument("--sha", required=True); s.add_argument("--previous"); s.set_defaults(f=cmd_freeze)
    s = sub.add_parser("eval"); s.add_argument("--candidate", required=True); s.add_argument("--gold", default="v1")
    s.add_argument("--replay", action="store_true"); s.set_defaults(f=cmd_eval)
    s = sub.add_parser("approve"); s.add_argument("--proposal", required=True); s.add_argument("--approver", required=True)
    s.add_argument("--sha", required=True); s.set_defaults(f=cmd_approve)
    s = sub.add_parser("release"); s.add_argument("--proposal", required=True); s.set_defaults(f=cmd_release)
    s = sub.add_parser("live-test"); s.add_argument("--n", type=int, default=20); s.add_argument("--max-usd", type=float, default=0.05)
    s.add_argument("--gold", default="v1"); s.add_argument("--threshold", type=float, default=0.7); s.add_argument("--out")
    s.set_defaults(f=cmd_live)
    s = sub.add_parser("plan-sample"); s.add_argument("--candidate", default="sim:calibrated"); s.set_defaults(f=cmd_plan)
    a = ap.parse_args(argv)
    try:
        a.f(a)
    except (approval.ApprovalError, labels.LabelError, split.LockError, packets.PacketError, BudgetError, ValueError) as e:
        print(str(e))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
