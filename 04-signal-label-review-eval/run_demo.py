"""End-to-end demo on synthetic data, no API key. About 2 seconds.

    python run_demo.py      # prints the transcript and writes outputs/demo_transcript.txt; work files in outputs/work/

Raters, the adjudicator and the model are SIMULATED (see evals/sim_humans.py and evals/sim_models.py). Approvals are
given in this script by name to show the controls; in real use a person runs those commands after reading the files.
"""
from __future__ import annotations

import re
import sys

from evals import pipeline
from lre.common import ROOT, sha256_file

WORK = ROOT / "outputs" / "work"


def main() -> int:
    lines = []
    say = lambda s: (lines.append(s.rstrip("\n")), print(s.rstrip("\n")))  # noqa: E731

    def run(*args):
        code, out = pipeline.cli(WORK, *args)
        say("$ python agent.py " + " ".join(a if len(a) < 70 else a[:12] + "..." for a in args))
        say(out)
        return code, out
    say("== 1. Labelling workflow (simulated raters and adjudicator) ==")
    pipeline.prepare(WORK, say)
    say("\n== 2. Evaluate on held-out gold v1 ==")
    run("eval", "--candidate", "rules_v2")
    run("eval", "--candidate", "sim:overconfident")
    run("eval", "--candidate", "sim:calibrated")
    say("\n== 3. Controls ==")
    bad = WORK / "proposal_sim_overconfident.json"
    run("approve", "--proposal", str(bad.relative_to(ROOT)), "--approver", "Alex Morgan", "--sha", sha256_file(bad))
    good = WORK / "proposal_sim_calibrated.json"
    run("release", "--proposal", str(good.relative_to(ROOT)))
    run("approve", "--proposal", str(good.relative_to(ROOT)), "--approver", "grok-bot", "--sha", sha256_file(good))
    run("approve", "--proposal", str(good.relative_to(ROOT)), "--approver", "Alex Morgan", "--sha", sha256_file(good))
    run("release", "--proposal", str(good.relative_to(ROOT)))
    run("release", "--proposal", str(good.relative_to(ROOT)))
    say("\n== 4. Live model test and sample planning ==")
    run("live-test", "--n", "20")
    run("plan-sample", "--candidate", "sim:calibrated")
    text = "\n".join(lines) + "\n"
    text = text.replace(str(ROOT) + "/", "")
    text = re.sub(r"expires \S+", "expires <48h from now>", text)
    (ROOT / "outputs" / "demo_transcript.txt").write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
