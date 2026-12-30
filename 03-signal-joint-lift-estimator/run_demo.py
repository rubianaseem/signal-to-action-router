#!/usr/bin/env python3
"""Offline end-to-end demo (no API key, no network, synthetic data). Prints a transcript and writes
outputs/demo_transcript.txt. Uses a fixed clock so the output is reproducible."""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

import agent

ROOT = Path(__file__).resolve().parent
NOW = "2026-11-30T18:00:00Z"


def step(title, argv):
    print(f"\n$ python agent.py {' '.join(argv)}    # {title}")
    buf_err = io.StringIO()
    with contextlib.redirect_stderr(buf_err):
        code = agent.main(argv)
    if buf_err.getvalue():
        print(buf_err.getvalue().rstrip())
    return code


def main():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        print("signal-joint-lift-estimator demo. SYNTHETIC DATA. No CRM is written to.")
        step("segments from messy employee counts", ["segments"])
        step("notes v2 on edge-case notes (offline rules path)", ["notes"])
        step("joint fit + per-segment windows + held-out gate", ["run", "--now", NOW])
        m = json.loads((ROOT / "outputs/run/manifest.json").read_text())
        c = json.loads((ROOT / "outputs/run/change_set.json").read_text())
        print("weights:", ", ".join(f"{d['signal']} {d['old']['weight']}->{d['new']['weight']}" for d in c["rules_diff"]))
        step("an agent identity tries to approve", ["approve", "--approver", "grok-bot", "--sha256", m["change_sha256"], "--now", NOW])
        step("a named human approves the exact hash", ["approve", "--approver", "demo.reviewer", "--sha256", m["change_sha256"], "--now", NOW])
        step("release writes local files only", ["release", "--now", "2026-11-30T19:00:00Z"])
        step("audit chain", ["verify-audit"])
        step("read-only connector contract, HubSpot shapes, 2 x 429, low cap to force slicing", ["sync", "--flavour", "hubspot", "--cap", "60"])
        step("same contract, Salesforce shapes", ["sync", "--flavour", "salesforce"])
    text = out.getvalue()
    print(text)
    (ROOT / "outputs").mkdir(exist_ok=True)
    (ROOT / "outputs/demo_transcript.txt").write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
