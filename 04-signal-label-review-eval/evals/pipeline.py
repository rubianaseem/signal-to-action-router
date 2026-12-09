"""Runs the whole labelling workflow into a work directory with simulated raters and adjudicator (used by the demo,
run_evals and the failure suite). Every step goes through agent.py, the same CLI a person would use."""
from __future__ import annotations

import contextlib
import io
import shutil
from pathlib import Path

import agent
from lre.common import sha256_file

from . import sim_humans

APPROVER = "Alex Morgan"  # a synthetic person; approvals in the demo are scripted


def cli(work: Path, *args, data: Path | None = None) -> tuple[int, str]:
    buf = io.StringIO()
    pre = ["--work", str(work)] + (["--data", str(data)] if data else [])
    with contextlib.redirect_stdout(buf):
        code = agent.main([*pre, *args])
    return code, buf.getvalue()


def prepare(work: Path, log=None) -> Path:
    if work.exists():
        shutil.rmtree(work)
    say = log or (lambda s: None)
    for step in (("ingest",), ("packets",)):
        say(cli(work, *step)[1])
    sim_humans.write_labels(work)
    say("(simulated raters returned their label files)\n")
    say(cli(work, "agree")[1])
    sim_humans.write_adjudications(work)
    say("(simulated adjudicator returned adjudications.csv)\n")
    say(cli(work, "adjudicate")[1])
    sha = sha256_file(work / "gold_candidate.jsonl")
    say(cli(work, "freeze", "--version", "v1", "--approver", APPROVER, "--sha", sha)[1])
    return work
