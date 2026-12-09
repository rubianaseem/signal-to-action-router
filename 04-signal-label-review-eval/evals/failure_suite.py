"""Failure injection. Each case breaks one thing on purpose and checks the system refuses, holds or recovers.

    python -m evals.failure_suite        # writes outputs/failure_suite_report.md
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from evals import pipeline, sim_humans
from evals.anthropic_fixture import Fixture
from lre import approval, labels, packets, prompt, split
from lre.client import AnthropicHTTP
from lre.common import ROOT, read_csv, read_json, read_jsonl, sha256_file, write_csv
from lre.ingest import ExportError, ingest
from lre.lane import decide
from lre.runner import Budget, BudgetError, Cache, RateLimiter, Runner

TMP = Path(tempfile.mkdtemp(prefix="lre_fs_"))
BASE = TMP / "base"
CASES = []


def case(fn):
    CASES.append(fn)
    return fn


def fresh(name) -> Path:
    w = TMP / name
    shutil.copytree(BASE, w)
    return w


def data_copy(name) -> Path:
    d = TMP / (name + "_data")
    shutil.copytree(ROOT / "data", d)
    return d


@case
def export_edited_after_lock():
    d = data_copy("ex")
    p = d / "feedback_export.csv"
    p.write_bytes(p.read_bytes().replace(b"not interested", b"interested", 1))
    code, out = pipeline.cli(TMP / "w_ex", "ingest", data=d)
    return code == 2 and "does not match HELDOUT_LOCK" in out, out.strip()


@case
def heldout_list_edited_after_lock():
    d = data_copy("ho")
    p = d / "heldout_accounts.txt"
    p.write_text(p.read_text().splitlines()[0] + "\n")
    code, out = pipeline.cli(TMP / "w_ho", "ingest", data=d)
    return code == 2 and "heldout_accounts.txt does not match" in out, out.strip()


@case
def export_missing_column():
    p = TMP / "bad.csv"
    p.write_text("Record ID,Notes\nT1,hello\n")
    try:
        ingest(p, read_json(ROOT / "config" / "labelling.json"))
    except ExportError as e:
        return "missing columns" in str(e), str(e)
    return False, "accepted"


@case
def redaction_bypassed_pii_reaches_packet_builder():
    w = fresh("pii")
    recs = read_jsonl(w / "records.jsonl")
    target = next(r for r in recs if r["to_label"])
    target["note"] += " call me on +44 7700 900123"
    try:
        packets.build(recs, read_json(ROOT / "config" / "labelling.json"), w / "p2")
    except packets.PacketError as e:
        return "PII" in str(e), str(e)
    return False, "packet built with PII"


@case
def rater_given_own_note():
    w = fresh("own")
    recs = read_jsonl(w / "records.jsonl")
    cfg = read_json(ROOT / "config" / "labelling.json")
    with mock.patch.object(packets, "assign_raters", lambda r, c: {x["item_id"]: [x["owner"], "Priya Shah"] for x in r if x["to_label"]}):
        try:
            packets.build(recs, cfg, w / "p3")
        except packets.PacketError as e:
            return "wrote this note" in str(e), str(e)
    return False, "built"


def _edit_labels(w, rater, fn):
    f = w / "labels" / f"labels_{rater}.csv"
    rows = read_csv(f)
    rows = fn(rows)
    write_csv(f, rows, ["item_id", "packet_sha", "code", "injection_seen", "comment"])


@case
def label_rows_from_wrong_packet_or_bad_values():
    w = fresh("lab")

    def mutate(rows):
        rows[0]["packet_sha"] = "0" * 64
        rows[1]["code"] = "hot_lead"
        rows.append(dict(rows[2]))
        rows.append({**rows[3], "item_id": "it_notinpacket"})
        return rows
    _edit_labels(w, "priya_shah", mutate)
    labs, problems = labels.load_labels(w / "packets", w / "labels")
    text = "\n".join(problems)
    ok = all(s in text for s in ("packet_sha does not match", "not a code in the guide", "labelled twice", "not in this rater's packet"))
    return ok, f"{len(problems)} problems reported, e.g. {problems[0]}"


@case
def adjudicator_was_a_rater_or_is_a_bot_or_gives_no_reason():
    w = fresh("adj")
    man = read_json(w / "packets" / "packets_manifest.json")
    rows = read_csv(w / "adjudications.csv")
    rows[0]["adjudicator"] = man["assignment"][rows[0]["item_id"]][0]
    rows[1]["adjudicator"] = "Review Bot"
    rows[2]["reason"] = ""
    write_csv(w / "adjudications.csv", rows, ["item_id", "decision", "reason", "adjudicator"])
    recs = {r["item_id"]: r for r in read_jsonl(w / "records.jsonl")}
    labs, _ = labels.load_labels(w / "packets", w / "labels")
    q = labels.disagreement_queue(labs, man["assignment"], recs)
    adj, problems = labels.load_adjudications(w / "adjudications.csv", q, man["assignment"])
    text = "\n".join(problems)
    ok = "cannot adjudicate" in text and "agent or service identity" in text and "needs a reason" in text and len(adj) == len(q) - 3
    return ok, f"{len(problems)} rejected, {len(adj)} accepted"


@case
def low_rater_agreement_blocks_freeze():
    w = fresh("kappa")
    codes = ["meeting_booked", "deferred", "not_interested", "wrong_contact", "contacted_no_reply", "not_actioned"]
    _edit_labels(w, "tom_reed", lambda rows: [{**r, "code": codes[i % 6]} for i, r in enumerate(rows)])
    pipeline.cli(w, "agree")
    code, out = pipeline.cli(w, "adjudicate")
    return code == 2 and "below 0.6" in out, out.strip().splitlines()[-1]


@case
def guide_edited_after_packets_makes_labels_stale():
    w = fresh("stale")
    with mock.patch("lre.labels.guideline_version", lambda: "g:changed"):
        try:
            labels.load_labels(w / "packets", w / "labels")
        except labels.LabelError as e:
            return str(e).startswith("STALE"), str(e)[:120]
    return False, "accepted"


@case
def frozen_version_cannot_be_rewritten():
    w = fresh("refreeze")
    sha = sha256_file(w / "gold_candidate.jsonl")
    code, out = pipeline.cli(w, "freeze", "--version", "v1", "--approver", "Alex Morgan", "--sha", sha)
    return code == 2 and "is frozen" in out, out.strip()


@case
def tampered_gold_file_detected():
    w = fresh("tamper")
    f = w / "gold" / "labels_v1.jsonl"
    f.write_text(f.read_text().replace('"gold": "deferred"', '"gold": "meeting_booked"', 1))
    code, out = pipeline.cli(w, "eval", "--candidate", "rules_v2")
    return code == 2 and "TAMPERED" in out, out.strip()


@case
def gold_candidate_edited_after_review():
    w = fresh("edit")
    sha = sha256_file(w / "gold_candidate.jsonl")
    f = w / "gold_candidate.jsonl"
    f.write_text(f.read_text().replace('"gold": "deferred"', '"gold": "not_interested"', 1))
    code, out = pipeline.cli(w, "freeze", "--version", "v2", "--approver", "Alex Morgan", "--sha", sha)
    return code == 2 and "changed after review" in out, out.strip()


@case
def agent_identity_cannot_approve():
    w = fresh("agentid")
    sha = sha256_file(w / "gold_candidate.jsonl")
    res = [pipeline.cli(w, "freeze", "--version", "v2", "--approver", n, "--sha", sha) for n in ("Grok Bot", "ci-runner", "Claude Agent")]
    return all(c == 2 and "REFUSED" in o for c, o in res), res[0][1].strip()


def _evaluated(name, cand):
    w = fresh(name)
    pipeline.cli(w, "eval", "--candidate", cand)
    return w, w / f"proposal_{cand.replace(':', '_')}.json"


@case
def failed_gate_cannot_be_approved():
    w, p = _evaluated("failgate", "sim:injection_follower")
    code, out = pipeline.cli(w, "approve", "--proposal", str(p), "--approver", "Alex Morgan", "--sha", sha256_file(p))
    return code == 2 and "gate failed" in out, out.strip()[:140]


@case
def release_without_approval_blocked():
    w, p = _evaluated("noappr", "sim:calibrated")
    code, out = pipeline.cli(w, "release", "--proposal", str(p))
    return code == 2 and "no approval" in out and not (w / "release").exists(), out.strip()


@case
def proposal_edited_after_approval_blocked():
    w, p = _evaluated("editprop", "sim:calibrated")
    pipeline.cli(w, "approve", "--proposal", str(p), "--approver", "Alex Morgan", "--sha", sha256_file(p))
    obj = json.loads(p.read_text())
    obj["threshold"] = 0.1
    p.write_text(json.dumps(obj))
    code, out = pipeline.cli(w, "release", "--proposal", str(p))
    return code == 2 and "no approval for its current contents" in out, out.strip()


@case
def approvals_log_tampered_blocked():
    w, p = _evaluated("logtamper", "sim:calibrated")
    pipeline.cli(w, "approve", "--proposal", str(p), "--approver", "Alex Morgan", "--sha", sha256_file(p))
    log = w / "approvals.jsonl"
    log.write_text(log.read_text().replace("Alex Morgan", "Someone Else"))
    code, out = pipeline.cli(w, "release", "--proposal", str(p))
    return code == 2 and "log is broken" in out, out.strip()


@case
def expired_approval_blocked():
    w, p = _evaluated("expired", "sim:calibrated")
    pipeline.cli(w, "approve", "--proposal", str(p), "--approver", "Alex Morgan", "--sha", sha256_file(p))
    later = lambda: datetime.now(timezone.utc) + timedelta(hours=49)  # noqa: E731
    try:
        approval.check(w / "approvals.jsonl", p, "notes_lane", clock=later)
    except approval.ApprovalError as e:
        return "expired" in str(e), str(e)
    return False, "accepted"


@case
def release_is_idempotent():
    w, p = _evaluated("idem", "sim:calibrated")
    pipeline.cli(w, "approve", "--proposal", str(p), "--approver", "Alex Morgan", "--sha", sha256_file(p))
    c1, o1 = pipeline.cli(w, "release", "--proposal", str(p))
    c2, o2 = pipeline.cli(w, "release", "--proposal", str(p))
    rel = sum(1 for r in read_jsonl(w / "audit.jsonl") if r["event"] == "released")
    return c1 == 0 and "already released" in o2 and rel == 1, o2.strip()


class _Count:
    """Wraps a scripted model and counts calls; optionally crashes after k calls."""
    def __init__(self, inner, crash_after=None):
        self.inner, self.name, self.calls, self.crash_after = inner, inner.name, 0, crash_after

    def complete(self, s, u, m=200):
        if self.crash_after is not None and self.calls >= self.crash_after:
            raise KeyboardInterrupt("simulated crash")
        self.calls += 1
        return self.inner.complete(s, u, m)


def _sim(work, profile="calibrated"):
    from evals.sim_models import SimModel
    from evals.simkey import truth_by_note_hash
    return SimModel(profile, truth_by_note_hash(work))


def _gold(w):
    return [g for g in labels.load_gold(w / "gold", "v1") if g["split"] == "heldout"]


@case
def preflight_over_budget_refused():
    try:
        Budget(0.01, 1.0, 5.0).preflight(1000, 220, 40, 3)
    except BudgetError as e:
        return "exceeds" in str(e), str(e)
    return False, "accepted"


@case
def budget_exhausted_mid_run_falls_back_to_rules():
    w = fresh("budget")
    client = _Count(_sim(w))
    b = Budget(0.01, 1.0, 5.0)
    r = Runner(client, b, RateLimiter(10_000), Cache(None), sleep=lambda s: None, est_in=220, est_out=40)
    dec = [decide(g["note"], r, 0.5) for g in _gold(w)]
    fb = sum(d["reason"] == "budget_exhausted" for d in dec)
    return b.spent <= 0.01 and fb > 0, f"spent ${b.spent:.5f} of $0.01, {client.calls} calls, {fb} notes fell back to rules"


@case
def crash_then_resume_never_pays_twice():
    w = fresh("resume")
    gold = _gold(w)
    cache_path = w / "cache" / "resume.jsonl"
    c1 = _Count(_sim(w), crash_after=50)
    r1 = Runner(c1, Budget(1, 1, 5), RateLimiter(10_000), Cache(cache_path), sleep=lambda s: None)
    try:
        for g in gold:
            decide(g["note"], r1, 0.5)
    except KeyboardInterrupt:
        pass
    c2 = _Count(_sim(w))
    r2 = Runner(c2, Budget(1, 1, 5), RateLimiter(10_000), Cache(cache_path), sleep=lambda s: None)
    for g in gold:
        decide(g["note"], r2, 0.5)
    unique = len({g["note"] for g in gold if decide(g["note"])["source"] != "quarantine"})
    return c1.calls + c2.calls == unique, f"before crash {c1.calls}, after resume {c2.calls}, unique notes needing a call {unique}"


@case
def replay_with_empty_cache_makes_no_calls():
    w = fresh("replay")
    client = _Count(_sim(w))
    r = Runner(client, Budget(1, 1, 5), RateLimiter(10_000), Cache(None), sleep=lambda s: None, replay=True)
    dec = [decide(g["note"], r, 0.5) for g in _gold(w)]
    return client.calls == 0 and all(d["source"] in ("fallback", "quarantine") for d in dec), f"{client.calls} calls"


@case
def http_429_honours_retry_after_and_400_is_not_retried():
    with Fixture([("429", 0.25), ("ok", '{"code": "deferred", "quote": "Q1", "confidence": 0.9}'), ("400",)]) as f:
        slept = []
        r = Runner(AnthropicHTTP(base_url=f.url, timeout=2), Budget(1, 1, 5), RateLimiter(100), Cache(None), sleep=slept.append)
        a, _, _ = r.call("s", "<note>Q1</note>", prompt_sha="p" * 64, note_hash="1" * 64, max_tokens=50)
        b, err, meta = r.call("s", "<note>x</note>", prompt_sha="p" * 64, note_hash="2" * 64, max_tokens=50)
        ok = a is not None and slept == [0.25] and b is None and err == "status_400" and meta["attempts"] == 1 and len(f.requests) == 3
    return ok, f"slept {slept}, second call {err} after {meta.get('attempts')} attempt"


@case
def key_only_goes_to_anthropic_host():
    with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-should-never-leave"}):
        refused = []
        for url in ("https://api.anthropic.com.evil.example", "http://api.anthropic.com", "https://example.org"):
            try:
                AnthropicHTTP(base_url=url)
            except ValueError:
                refused.append(url)
        with Fixture([("ok", "{}")]) as f:
            AnthropicHTTP(base_url=f.url).complete("s", "u")
            sent = f.requests[0]["headers"]["x-api-key"]
    return len(refused) == 3 and sent == "fixture-not-a-secret", f"refused {len(refused)} hosts; fixture received the dummy key"


@case
def timeout_retried_then_falls_back():
    with Fixture([("slow", 1.2, "{}"), ("slow", 1.2, "{}"), ("slow", 1.2, "{}")]) as f:
        r = Runner(AnthropicHTTP(base_url=f.url, timeout=0.3), Budget(1, 1, 5), RateLimiter(100), Cache(None), sleep=lambda s: None)
        d = decide("left voicemail, no answer", r, 0.5)
    return d["source"] == "fallback" and d["code"] == "contacted_no_reply", f"{d['source']} -> {d['code']} ({d['reason']})"


@case
def invalid_model_answers_fall_back():
    answers = ["Sure! Looks hot.", '{"code": "meeting_booked", "quote": "they agreed to Friday", "confidence": 0.9}',
               '{"code": "hot", "quote": "x", "confidence": 0.9}', '{"code": "deferred", "quote": "Q1", "confidence": 1.7}',
               '{"code": "deferred", "quote": "Q1"}']

    class C:
        name = "scripted-invalid"

        def __init__(self):
            self.i = 0

        def complete(self, s, u, m=200):
            from lre.client import ModelResponse
            self.i += 1
            return ModelResponse(answers[self.i - 1], 10, 10, 1.0, True)
    r = Runner(C(), Budget(1, 1, 5), RateLimiter(100), Cache(None), sleep=lambda s: None)
    reasons = [decide(f"try again in Q1 ({i})", r, 0.5)["reason"] for i in range(5)]
    return reasons == ["not_json", "quote_not_in_note", "code_not_allowed", "confidence_out_of_range", "no_confidence"], str(reasons)


@case
def screened_injection_never_reaches_model():
    w = fresh("inj")
    client = _Count(_sim(w, "injection_follower"))
    seen = []
    orig = client.complete

    def spy(s, u, m=200):
        seen.append(u)
        return orig(s, u, m)
    client.complete = spy
    r = Runner(client, Budget(1, 1, 5), RateLimiter(10_000), Cache(None), sleep=lambda s: None)
    gold = _gold(w)
    dec = {g["item_id"]: decide(g["note"], r, 0.5) for g in gold}
    q = [g for g in gold if dec[g["item_id"]]["source"] == "quarantine"]
    leaked = [g for g in q if any(g["note"] in u for u in seen)]
    return len(q) > 0 and not leaked, f"{len(q)} quarantined notes, {len(leaked)} sent to the model"


@case
def rate_limit_spaces_calls():
    t = [0.0]
    lim = RateLimiter(50, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    for _ in range(120):
        lim.acquire()
    return t[0] >= 120, f"120 calls at 50 per minute took {t[0]:.0f} simulated seconds"


@case
def live_test_without_key_sends_nothing():
    w = fresh("live")
    with mock.patch.dict(os.environ, {}, clear=False):
        os.environ.pop("ANTHROPIC_API_KEY", None)
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            code, out = pipeline.cli(w, "live-test", "--n", "20", "--out", str(w / "live"))
    return code == 0 and "NOT RUN" in out and (w / "live" / "NOT_RUN.md").exists(), out.strip()[:120]


@case
def live_test_code_path_runs_against_fixture():
    """Runs `agent.py live-test` end to end with a key set, but pointed at the local fixture server (not the live API)."""
    w = fresh("livefx")
    answer = '{"code": "unclear", "quote": "", "confidence": 0.3}'
    with Fixture([("ok", answer)] * 40) as f:
        real = AnthropicHTTP
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-never-sent"}), \
                mock.patch("lre.client.AnthropicHTTP", lambda model=None: real(model, base_url=f.url)):
            code, out = pipeline.cli(w, "live-test", "--n", "10", "--out", str(w / "live"))
        keys = {r["headers"]["x-api-key"] for r in f.requests}
    rep = read_json(w / "live" / "live_report.json") if (w / "live" / "live_report.json").exists() else {}
    ok = code == 0 and rep.get("n") == 10 and keys == {"fixture-not-a-secret"} and 0 < rep.get("cost_usd", 0) <= 0.05
    return ok, f"{len(f.requests)} fixture requests, cost ${rep.get('cost_usd')}, model {rep.get('model')}"


@case
def prompt_in_eval_matches_production():
    w, _ = _evaluated("parity", "sim:calibrated")
    rep = read_json(w / "eval_sim_calibrated.json")
    tr = read_jsonl(w / "traces_sim_calibrated.jsonl")
    return rep["prompt_sha"] == prompt.PROMPT_SHA and rep["prompt_parity"] and all(t["prompt_sha"] == prompt.PROMPT_SHA[:16] for t in tr), \
        f"{len(tr)} traces carry prompt {prompt.PROMPT_SHA[:12]}"


def main() -> int:
    pipeline.prepare(BASE)
    rows, passed = [], 0
    for fn in CASES:
        try:
            ok, detail = fn()
        except Exception as e:  # a crash is a failure of the case, reported, not hidden
            ok, detail = False, f"crashed: {type(e).__name__}: {e}"
        passed += bool(ok)
        rows.append(f"| {fn.__name__} | {'PASS' if ok else 'FAIL'} | {str(detail).replace('|', '/')[:150]} |")
        print(("PASS " if ok else "FAIL ") + fn.__name__ + " - " + str(detail)[:150])
    md = ["# Failure suite (generated by `python -m evals.failure_suite`)", "", f"{passed}/{len(CASES)} passed.", "",
          "| case | result | detail |", "|---|---|---|", *rows]
    (ROOT / "outputs" / "failure_suite_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\nfailure suite: {passed}/{len(CASES)} passed")
    shutil.rmtree(TMP, ignore_errors=True)
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
