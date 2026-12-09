"""Hash-bound human approval, shared by gold-set freezing and lane release.

An approval names a human, quotes the full SHA-256 of the exact file that was reviewed, and expires. It is appended to
a hash-chained log (vendored slice 2 audit chain). Agent, bot and service identities are refused. There is no flag or
environment variable that approves anything automatically.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sofl.audit import AuditLog, verify

from .common import named_human, read_jsonl, sha256_file

TTL_HOURS = 48


class ApprovalError(RuntimeError):
    pass


def _now(clock):
    return (clock or (lambda: datetime.now(timezone.utc)))()


def approve(log_path: Path, target: Path, kind: str, approver: str, sha: str, clock=None, extra: dict | None = None) -> dict:
    ok, why = named_human(approver)
    if not ok:
        raise ApprovalError("REFUSED: " + why + "; approval needs a named human")
    if not target.exists():
        raise ApprovalError(f"REFUSED: {target.name} does not exist")
    actual = sha256_file(target)
    if len(sha or "") != 64:
        raise ApprovalError("REFUSED: quote the full 64-character SHA-256 of the file you reviewed")
    if sha != actual:
        raise ApprovalError(f"REFUSED: {target.name} changed after review (reviewed {sha[:12]}, now {actual[:12]})")
    if log_path.exists():
        chain_ok, msg = verify(log_path)
        if not chain_ok:
            raise ApprovalError("REFUSED: approvals log is broken: " + msg)
    now = _now(clock)
    rec = {"event": "approved", "kind": kind, "target": target.name, "sha256": actual, "approver": approver,
           "expires": (now + timedelta(hours=TTL_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ"), **(extra or {})}
    return AuditLog(log_path, clock=lambda: now).append(rec)


def check(log_path: Path, target: Path, kind: str, clock=None) -> dict:
    """Return the valid approval for this exact file content, or raise."""
    if not log_path.exists():
        raise ApprovalError(f"BLOCKED: no approval recorded for {target.name}")
    chain_ok, msg = verify(log_path)
    if not chain_ok:
        raise ApprovalError("BLOCKED: approvals log is broken: " + msg)
    actual = sha256_file(target)
    now = _now(clock)
    found, expired = None, None
    for rec in read_jsonl(log_path):
        if rec.get("event") == "approved" and rec.get("kind") == kind and rec.get("target") == target.name:
            if rec["sha256"] != actual:
                continue
            exp = datetime.strptime(rec["expires"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if exp < now:
                expired = rec
            else:
                found = rec
    if not found and expired:
        raise ApprovalError(f"BLOCKED: approval of {target.name} by {expired['approver']} expired at {expired['expires']}")
    if not found:
        raise ApprovalError(f"BLOCKED: {target.name} has no approval for its current contents ({actual[:12]})")
    return found
