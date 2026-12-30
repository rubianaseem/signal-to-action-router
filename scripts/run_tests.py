#!/usr/bin/env python3
"""Run unit tests across all five stages of the signal-to-action router."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STAGES = [
    ("01-revenue-signal-router", ["-m", "unittest", "discover", "-s", "tests", "-t", "."]),
    ("02-signal-outcome-feedback-loop", ["-m", "unittest"]),
    ("03-signal-joint-lift-estimator", ["-m", "unittest"]),
    ("04-signal-label-review-eval", ["-m", "unittest", "discover", "-s", "tests", "-t", "."]),
    ("05-signal-assignment-ledger", ["-m", "unittest", "discover", "-s", "tests", "-t", "."]),
]


def main() -> int:
    failed = []
    for folder, args in STAGES:
        cwd = ROOT / folder
        print(f"==> {folder}", flush=True)
        proc = subprocess.run([sys.executable, *args], cwd=cwd)
        if proc.returncode != 0:
            failed.append(folder)
    if failed:
        print(f"FAILED: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"All {len(STAGES)} stage test suites passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
