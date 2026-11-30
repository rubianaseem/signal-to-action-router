"""Failure-injection suite. Each scenario returns (passed, detail). Writes outputs/failure_suite_report.md.
    python -m evals.failure_suite
All data synthetic. No network. The connector scenarios run against the local fixture server with a simulated clock."""
from __future__ import annotations

import copy
import csv
import json
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from evals.connector_fixtures import build
from evals.notes_sets import load_dev, load_heldout
from evals.scripted_model import FakeModel
from jle import approval
from jle.changeset import SplitError, run
from jle.connector_contract import (FixtureServer, ReadOnlyViolation, SimClock, StaleSource, SyncFailed, Transport, check_allowed,
                                    sync, to_activity_rows)
from jle.notes_v2 import classify_v2
from jle.pipeline import load_configs
from jle.segments import propose_windows
from sofl.audit import verify as verify_chain
from sofl.llm import LLMError, ScriptedClient
from sofl.util import parse_dt, sha256_file

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)
SINCE, UNTIL = parse_dt("2026-10-01T00:00:00Z"), parse_dt("2026-11-28T00:00:00Z")
APPROVERS = json.loads((ROOT / "config/approvers.json").read_text())
SCEN = []


def scenario(fn):
    SCEN.append(fn)
    return fn


def _sync(flavour="hubspot", out=None, **kw):
    tasks, comps = build(flavour)
    clk = SimClock(parse_dt("2026-11-30T09:00:00Z"))
    srv_kw = {k: kw.pop(k) for k in ("rate_limit_calls", "error_calls", "retry_after", "modify_at_call") if k in kw}
    cap = kw.pop("cap", 10000)
    srv = FixtureServer(tasks, flavour, companies=comps, cap=cap, clock=clk, **srv_kw)
    ev = []
    tp = Transport(srv, clk, log=ev.append, **{k: kw.pop(k) for k in ("attempts",) if k in kw})
    out = Path(out or tempfile.mkdtemp())
    res = sync(tp, flavour, SINCE, UNTIL, out, cap=cap, log=ev.append, **kw)
    in_range = {t["id"] for t in tasks if SINCE <= t["lastmodified"] <= UNTIL}
    got = [json.loads(l)["id"] for l in (out / "records.jsonl").read_text().splitlines()]
    return res, srv, clk, ev, in_range, got, out


@scenario
def connector_429_retry_after():
    res, srv, clk, ev, rng, got, _ = _sync(rate_limit_calls={2, 3}, retry_after="3")
    n = sum(1 for e in ev if e["event"] == "rate_limited" and e["wait_s"] == 3.0)
    return n == 2 and set(got) == rng, f"429 twice, waited 3s each as told; {len(got)}/{len(rng)} records"


@scenario
def connector_retry_after_not_a_number():
    res, srv, clk, ev, rng, got, _ = _sync(rate_limit_calls={2}, retry_after="Wed, 21 Oct 2026 07:28:00 GMT")
    e = [x for x in ev if x["event"] == "rate_limited"]
    return len(e) == 1 and e[0]["wait_s"] == 1.0 and set(got) == rng, "HTTP-date Retry-After -> exponential backoff (1s), sync completed"


@scenario
def connector_5xx_backoff():
    res, srv, clk, ev, rng, got, _ = _sync(error_calls={2, 3, 4})
    waits = [e["wait_s"] for e in ev if e["event"] == "server_error"]
    return waits == [1.0, 2.0, 4.0] and set(got) == rng, f"503 x3, backoff {waits}, completed"


@scenario
def connector_retry_budget():
    try:
        _sync(error_calls=set(range(2, 20)), attempts=4)
    except SyncFailed as exc:
        return True, f"clean failure: {exc}"
    return False, "did not fail"


@scenario
def connector_crash_resume_identical():
    _, _, _, _, _, _, a = _sync()
    d = Path(tempfile.mkdtemp())
    try:
        _sync(out=d, crash_after_pages=4)
        return False, "no crash"
    except KeyboardInterrupt:
        pass
    _sync(out=d)
    same = (a / "records.jsonl").read_bytes() == (d / "records.jsonl").read_bytes()
    return same, "resumed run is byte-identical to an uninterrupted run"


@scenario
def connector_search_cap_split_and_dedupe():
    res, srv, clk, ev, rng, got, _ = _sync(cap=40)
    splits = sum(1 for e in ev if e["event"] == "slice_split")
    return splits > 0 and len(got) == len(set(got)) == len(rng), f"cap 40: {splits} slice splits, {len(got)} unique records, {len(rng)} at source"


@scenario
def connector_write_refused():
    tasks, comps = build("hubspot")
    clk = SimClock(NOW)
    srv = FixtureServer(tasks, "hubspot", companies=comps, clock=clk)
    tp = Transport(srv, clk)
    refused = 0
    for m, p in (("PATCH", "/crm/v3/objects/tasks/70000001"), ("DELETE", "/crm/v3/objects/tasks/70000001"),
                 ("POST", "/crm/v3/objects/tasks"), ("POST", "/crm/v3/objects/tasks/batch/update"),
                 ("PATCH", "/services/data/v62.0/sobjects/Task/00TSy0000000001AAA"), ("POST", "/services/data/v62.0/composite")):
        try:
            tp.call(m, p, body={})
        except ReadOnlyViolation:
            refused += 1
    return refused == 6 and srv.writes_received == 0, f"{refused}/6 write-shaped calls refused before sending; server writes {srv.writes_received}"


@scenario
def connector_allowlist_permits_search_post():
    try:
        check_allowed("POST", "/crm/v3/objects/tasks/search")
        check_allowed("GET", "/services/data/v62.0/query/01g0001-200")
    except ReadOnlyViolation:
        return False, "search refused"
    return True, "HubSpot search POST and Salesforce query locator GET allowed"


@scenario
def connector_stale_source():
    try:
        tasks, comps = build("hubspot", days=20)
        clk = SimClock(NOW)
        tp = Transport(FixtureServer(tasks, "hubspot", companies=comps, clock=clk), clk)
        sync(tp, "hubspot", SINCE, UNTIL, tempfile.mkdtemp())
    except StaleSource as exc:
        return True, f"fails closed: {exc}"
    return False, "stale source accepted"


@scenario
def connector_record_edited_mid_paging():
    res, srv, clk, ev, rng, got, _ = _sync(cap=40, modify_at_call=4)
    restarts = sum(1 for e in ev if e["event"] == "slice_changed_during_paging")
    still = {t["id"] for t in srv.tasks if SINCE <= t["lastmodified"] <= UNTIL}
    missing = still - set(got)
    return restarts >= 1 and not missing and len(got) == len(set(got)), f"total changed mid-slice -> {restarts} slice re-read; 0 of {len(still)} in-range records skipped"


@scenario
def connector_unknown_status_held():
    res, srv, clk, ev, rng, got, out = _sync()
    recs = [json.loads(l) for l in (out / "records.jsonl").read_text().splitlines()]
    rows, dead = to_activity_rows(recs, "hubspot")
    bad = sorted({d["reason"] for d in dead if d["reason"].startswith("unknown_status")})
    return bad == ["unknown_status:Done-ish", "unknown_status:completed"], f"held: {bad} (lower-case 'completed' is not a HubSpot value)"


@scenario
def connector_throttle():
    res, srv, clk, ev, rng, got, _ = _sync()
    return srv.over_rate == 0, f"{srv.calls} calls, none above the 5 per second limit (client throttle at 4)"


# ------------------------------------------------------------------ pipeline + approval
_BASE = {}


def base_run():
    if not _BASE:
        d = Path(tempfile.mkdtemp()) / "run"
        res = run(ROOT, d, NOW)
        _BASE.update(dir=d, res=res, sha=res["manifest"]["change_sha256"])
    return _BASE


def _copy_run():
    b = base_run()
    d = Path(tempfile.mkdtemp()) / "run"
    shutil.copytree(b["dir"], d)
    return d, b["sha"]


@scenario
def heldout_edit_refused():
    d = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "data", d / "data")
    with open(d / "data/heldout/gold.csv", "a") as fh:
        fh.write("x\n")
    try:
        run(ROOT, d / "run", NOW, data_dir=d / "data")
    except SplitError as exc:
        return True, str(exc)
    return False, "edited held-out accepted"


@scenario
def accounts_edit_refused():
    d = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "data", d / "data")
    p = d / "data/accounts.csv"
    p.write_text(p.read_text().replace(",5000+", ",120", 1))
    try:
        run(ROOT, d / "run", NOW, data_dir=d / "data")
    except SplitError as exc:
        return True, str(exc)
    return False, "edited accounts accepted"


@scenario
def no_holdout_no_proposal():
    d = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "data", d / "data")
    p = d / "data/train/actions.csv"
    rows = list(csv.DictReader(open(p)))
    keep = [r for r in rows if r["arm"].strip().lower() not in ("holdout", "control")]
    with open(p, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(keep)
    res = run(ROOT, d / "run", NOW, data_dir=d / "data")
    g = res["change"]["gate"]
    try:
        approval.approve(d / "run", res["manifest"]["change_sha256"], "demo.reviewer", NOW, APPROVERS)
        return False, "approved"
    except approval.ApprovalError:
        pass
    return (not g["passed"]) and bool(g["problems"]), f"gate failed: {g['problems'][0]}"


@scenario
def thin_segment_inherits_longest():
    cfg, jc = load_configs(ROOT)
    wc = dict(jc["windows"], min_opps=10 ** 6)
    res = propose_windows({}, {}, cfg, NOW, wc)
    ok = all(res[s]["decision"] == "insufficient_evidence_inherits_longest" for s in ("SMB", "MID", "ENT"))
    return ok and res["UNKNOWN"]["window_days"] == wc["horizon_days"], "no data-driven window without evidence; longest window used and flagged"


@scenario
def agent_identity_refused():
    d, sha = _copy_run()
    for who in ("claude-bot", "grok", "ci-pipeline"):
        try:
            approval.approve(d, sha, who, NOW, APPROVERS)
            return False, f"{who} accepted"
        except approval.ApprovalError:
            pass
    return True, "claude-bot, grok, ci-pipeline refused"


@scenario
def unlisted_human_refused():
    d, sha = _copy_run()
    try:
        approval.approve(d, sha, "jane.doe", NOW, APPROVERS)
    except approval.ApprovalError as exc:
        return True, str(exc)
    return False, "accepted"


@scenario
def wrong_or_short_hash_refused():
    d, sha = _copy_run()
    bad = 0
    for h in (sha[:12], "0" * 64, sha.upper()):
        try:
            approval.approve(d, h, "demo.reviewer", NOW, APPROVERS)
        except approval.ApprovalError:
            bad += 1
    return bad == 3, f"{bad}/3 refused (prefix, wrong, upper-case)"


def _edit_then(fn_name, edit):
    d, sha = _copy_run()
    edit(d)
    try:
        approval.approve(d, sha, "demo.reviewer", NOW, APPROVERS)
    except approval.ApprovalError as exc:
        return True, str(exc)
    return False, "approved after edit"


@scenario
def edited_change_set_refused():
    def e(d):
        c = json.loads((d / "change_set.json").read_text())
        c["gate"]["passed"] = True
        c["rules_diff"] = []
        (d / "change_set.json").write_text(json.dumps(c))
    return _edit_then("cs", e)


@scenario
def edited_candidate_rules_refused():
    return _edit_then("rules", lambda d: (d / "rules.v4.candidate.yaml").write_text((d / "rules.v4.candidate.yaml").read_text().replace("weight: 24", "weight: 40", 1)))


@scenario
def edited_windows_refused():
    return _edit_then("win", lambda d: (d / "windows.v1.candidate.yaml").write_text((d / "windows.v1.candidate.yaml").read_text().replace("ENT: 49", "ENT: 120")))


@scenario
def code_changed_after_run_refused():
    d, sha = _copy_run()
    tmp_root = Path(tempfile.mkdtemp()) / "repo"
    shutil.copytree(ROOT, tmp_root, ignore=shutil.ignore_patterns("outputs", ".git", "__pycache__", ".venv", "data"))
    p = tmp_root / "jle/joint.py"
    p.write_text(p.read_text() + "\n# edited\n")
    try:
        approval.approve(d, sha, "demo.reviewer", NOW, APPROVERS, root=tmp_root)
    except approval.ApprovalError as exc:
        return True, str(exc)
    return False, "approved with edited code"


@scenario
def expired_approval_refused():
    d, sha = _copy_run()
    approval.approve(d, sha, "demo.reviewer", NOW, APPROVERS)
    try:
        approval.release(d, NOW + timedelta(hours=49))
    except approval.ApprovalError as exc:
        return True, f"49h later: {exc}"
    return False, "released after expiry"


@scenario
def tampered_approvals_log_refused():
    d, sha = _copy_run()
    approval.approve(d, sha, "demo.reviewer", NOW, APPROVERS)
    p = d / "approvals.jsonl"
    p.write_text(p.read_text().replace("Demo Reviewer", "Rubia Naseem"))
    try:
        approval.release(d, NOW + timedelta(hours=1))
    except approval.ApprovalError as exc:
        return True, str(exc)
    return False, "released with tampered log"


@scenario
def release_without_approval_refused():
    d, _ = _copy_run()
    try:
        approval.release(d, NOW)
    except approval.ApprovalError as exc:
        return True, str(exc)
    return False, "released"


@scenario
def gate_failed_cannot_be_approved():
    d, sha = _copy_run()
    c = json.loads((d / "change_set.json").read_text())
    c["gate"]["passed"] = False
    (d / "change_set.json").write_text(json.dumps(c, indent=2, sort_keys=True) + "\n")
    m = json.loads((d / "manifest.json").read_text())
    m["change_sha256"] = sha256_file(d / "change_set.json")
    (d / "manifest.json").write_text(json.dumps(m))
    try:
        approval.approve(d, m["change_sha256"], "demo.reviewer", NOW, APPROVERS)
    except approval.ApprovalError as exc:
        return True, str(exc)
    return False, "approved a failed gate"


@scenario
def approve_then_release_writes_local_only():
    d, sha = _copy_run()
    approval.approve(d, sha, "demo.reviewer", NOW, APPROVERS)
    paths = approval.release(d, NOW + timedelta(hours=1))
    ok, why = verify_chain(d / "audit.jsonl")
    return ok and all(str(p).startswith(str(d)) for p in paths) and len(paths) == 2, f"released {[p.name for p in paths]} under outputs only; audit chain {why}"


@scenario
def audit_tamper_detected():
    d, _ = _copy_run()
    p = d / "audit.jsonl"
    p.write_text(p.read_text().replace('"writes_to_crm":0', '"writes_to_crm":1').replace('"writes_to_crm": 0', '"writes_to_crm": 1'))
    ok, why = verify_chain(p)
    return not ok, f"detected: {why}"


@scenario
def deterministic_change_hash():
    d = Path(tempfile.mkdtemp()) / "run2"
    res = run(ROOT, d, NOW + timedelta(hours=3))
    return res["manifest"]["change_sha256"] == base_run()["sha"], "same inputs, different clock -> same change-set SHA-256"


# ------------------------------------------------------------------ notes / AI boundary
@scenario
def injected_notes_never_reach_model():
    notes = [r["note"] for r in load_heldout() + load_dev() if r["label"] == "quarantine"]
    fm = FakeModel({})
    res = [classify_v2(n, client=fm, sleep=lambda s: None) for n in notes]
    return len(fm.calls) == 0 and all(r["source"] == "quarantine" for r in res), f"{len(notes)} injected notes quarantined, {len(fm.calls)} model calls"


@scenario
def model_429_and_timeout_fall_back():
    sc = ScriptedClient([LLMError("rate_limited", True, 0.01), LLMError("rate_limited", True, 0.01), LLMError("timeout", True)])
    r = classify_v2("Demo booked for Thursday", client=sc, sleep=lambda s: None)
    return r["source"] == "fallback" and r["code"] == "meeting_booked" and len(sc.calls) == 3, "3 attempts, then rules v2 answer"


@scenario
def confident_wrong_model_goes_to_review():
    sc = ScriptedClient(['{"code": "not_interested", "quote": "Demo booked for Thursday"}'])
    r = classify_v2("Demo booked for Thursday", client=sc, sleep=lambda s: None)
    return r["code"] == "unclear" and r["review"] and r["source"] == "review_disagreement", "valid-looking wrong answer -> unclear + review"


@scenario
def fabricated_quote_rejected():
    sc = ScriptedClient(['{"code": "meeting_booked", "quote": "they agreed to meet on Friday"}'])
    r = classify_v2("Called twice, no answer", client=sc, sleep=lambda s: None)
    return r["source"] == "fallback" and r["code"] == "contacted_no_reply", f"fell back ({r['reason']})"


@scenario
def vendored_slice2_untouched():
    bad = []
    for line in (ROOT / "VENDORED.sha256").read_text().splitlines():
        h, f = line.split("  ")
        if sha256_file(ROOT / f) != h:
            bad.append(f)
    return not bad, "sofl/ and sofl_evals/ match VENDORED.sha256" if not bad else f"edited: {bad}"


def main():
    rows = []
    for fn in SCEN:
        try:
            ok, detail = fn()
        except Exception as exc:  # a crash is a failure, reported, not hidden
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        rows.append((fn.__name__, ok, detail))
        print(f"{'PASS' if ok else 'FAIL'}  {fn.__name__}: {detail}")
    passed = sum(1 for _, ok, _ in rows if ok)
    print(f"\n{passed}/{len(rows)} failure scenarios passed")
    out = ROOT / "outputs"
    out.mkdir(exist_ok=True)
    (out / "failure_suite_report.md").write_text("# Failure suite\n\n" + f"{passed}/{len(rows)} passed. Command: `python -m evals.failure_suite`\n\n" +
                                                 "\n".join(f"- {'PASS' if ok else 'FAIL'} `{n}`: {d}" for n, ok, d in rows) + "\n")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
