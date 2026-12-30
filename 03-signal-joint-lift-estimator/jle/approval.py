"""Enforced human approval of a slice 3 change set, bound to the SHA-256 of change_set.json.

Enforced in code (each rule has a unit test or failure-suite scenario):
  - The approver is a named human listed in config/approvers.json. Agent, model, bot and service identities are refused.
  - The approver supplies the full 64-character SHA-256 of change_set.json. It must match the file on disk AND the
    hash recorded in manifest.json. The change set pins the candidate rules, the candidate windows, both configs and
    the slice 3 source files (plus VENDORED.sha256, which pins slice 2). Editing any of them voids the approval.
  - A change set whose held-out gate failed can never be approved or released.
  - Approvals expire after approval_ttl_hours and live in a hash-chained approvals.jsonl (slice 2's AuditLog, vendored).
  - release() is the only code that writes the released rules and windows files, only after verify() passes, and only
    under outputs/. There is no auto-approve flag, and nothing in this repository writes to a CRM.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from sofl.audit import AuditLog, verify as verify_chain
from sofl.util import iso, parse_dt, read_json, sha256_file, sha256_text

ROOT = Path(__file__).resolve().parent.parent


class ApprovalError(Exception):
    pass


def is_agent(approver_id: str, blocked) -> bool:
    toks = set(re.split(r"[^a-z0-9]+", (approver_id or "").lower()))
    return not (approver_id or "").strip() or bool(toks & {b.lower() for b in blocked})


def check_artifacts(run_dir: Path, root: Path = ROOT) -> dict:
    run_dir = Path(run_dir)
    m = read_json(run_dir / "manifest.json")
    cs = run_dir / "change_set.json"
    if sha256_file(cs) != m["change_sha256"]:
        raise ApprovalError("change_set.json differs from what this run generated; re-run instead of editing outputs")
    c = read_json(cs)
    if sha256_file(run_dir / "rules.v4.candidate.yaml") != c["candidate_rules_sha256"]:
        raise ApprovalError("rules.v4.candidate.yaml was edited after the run")
    if sha256_file(run_dir / "windows.v1.candidate.yaml") != c["candidate_windows_sha256"]:
        raise ApprovalError("windows.v1.candidate.yaml was edited after the run")
    for f, h in c["code_sha256"].items():
        if sha256_file(root / f) != h:
            raise ApprovalError(f"{f} changed since the run; the reviewed numbers no longer describe this code")
    for f, h in c["config_sha256"].items():
        if sha256_file(root / "config" / f) != h:
            raise ApprovalError(f"config/{f} changed since the run")
    return {"manifest": m, "change": c}


def approve(run_dir, sha: str, approver_id: str, now: datetime, cfg: dict, root: Path = ROOT) -> dict:
    run_dir = Path(run_dir)
    if is_agent(approver_id, cfg["blocked_identities"]):
        raise ApprovalError(f"'{approver_id}' looks like an agent or service identity; approval needs a named human")
    if approver_id not in cfg["approvers"]:
        raise ApprovalError(f"'{approver_id}' is not a listed approver in config/approvers.json")
    if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
        raise ApprovalError("give the full 64-character SHA-256 of change_set.json")
    art = check_artifacts(run_dir, root)
    if sha != art["manifest"]["change_sha256"]:
        raise ApprovalError("hash does not match this run's change set")
    if not art["change"]["gate"]["passed"]:
        raise ApprovalError("the held-out gate failed for this change set; it cannot be approved")
    rec = {"event": "approved", "change_sha256": sha, "approver_id": approver_id, "approver_name": cfg["approvers"][approver_id]["name"],
           "approved_at": iso(now), "expires_at": iso(now + timedelta(hours=cfg["approval_ttl_hours"]))}
    AuditLog(run_dir / "approvals.jsonl", clock=lambda: now).append(rec)
    return rec


def verify(run_dir, now: datetime, root: Path = ROOT) -> dict:
    run_dir = Path(run_dir)
    art = check_artifacts(run_dir, root)
    p = run_dir / "approvals.jsonl"
    if not p.exists():
        raise ApprovalError("no approval recorded for this change set")
    ok, why = verify_chain(p)
    if not ok:
        raise ApprovalError(f"approvals log failed its hash-chain check: {why}")
    if not art["change"]["gate"]["passed"]:
        raise ApprovalError("the held-out gate failed for this change set")
    recs = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    live = [r for r in recs if r.get("event") == "approved" and r["change_sha256"] == art["manifest"]["change_sha256"]
            and parse_dt(r["expires_at"]) > now]
    if not live:
        raise ApprovalError("no unexpired approval for this exact change-set hash")
    return live[-1]


def release(run_dir, now: datetime, root: Path = ROOT) -> list[Path]:
    run_dir = Path(run_dir)
    rec = verify(run_dir, now, root)
    out = run_dir / "released"
    out.mkdir(exist_ok=True)
    paths = []
    for src, dst in (("rules.v4.candidate.yaml", "rules.v4.yaml"), ("windows.v1.candidate.yaml", "windows.v1.yaml")):
        text = (run_dir / src).read_text().replace("CANDIDATE", f"RELEASED (approved by {rec['approver_name']}, change {rec['change_sha256'][:12]})", 1)
        (out / dst).write_text(text)
        paths.append(out / dst)
    AuditLog(run_dir / "audit.jsonl", clock=lambda: now).append({"event": "released", "change_sha256": rec["change_sha256"],
                                                                "approver_id": rec["approver_id"], "files": [p.name for p in paths],
                                                                "files_sha256": [sha256_text(p.read_text()) for p in paths], "writes_to_crm": 0})
    return paths
