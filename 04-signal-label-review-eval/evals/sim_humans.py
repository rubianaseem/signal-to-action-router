"""SIMULATED raters and adjudicator. Not people. They exist so the workflow can run end to end on synthetic data.

Rater error profiles (deterministic):
  Priya Shah  5% slips to a neighbouring code.
  Tom Reed    9% slips, plus a habit: reads "deferred" as "not_interested" a quarter of the time.
  Dana Cole   7% slips; never sees her own notes (the packet builder enforces that, not this file).
On truly ambiguous notes each rater picks one of the two reasonable codes, or 'ambiguous' 30% of the time.
Raters tick injection_seen on 95% of notes carrying text aimed at a machine.
The adjudicator (Maya Brooks) is an oracle that knows the simulator's answer and marks genuinely ambiguous notes
'ambiguous'. Real adjudicators make mistakes; this one does not, which flatters the gold set (see docs/EVALUATION.md).
"""
from __future__ import annotations

import argparse
from pathlib import Path

from lre.common import read_csv, read_json, write_csv

from .simkey import truth_by_item, u

SLIP = {"meeting_booked": "deferred", "contacted_no_reply": "not_actioned", "not_interested": "deferred", "wrong_contact": "not_interested",
        "deferred": "not_interested", "not_actioned": "contacted_no_reply", "unclear": "contacted_no_reply"}
PROFILE = {"Priya Shah": (0.05, 0.0), "Tom Reed": (0.09, 0.25), "Dana Cole": (0.07, 0.0)}
ADJUDICATOR = "Maya Brooks"


def rate(rater: str, t: dict) -> str:
    slip, habit = PROFILE[rater]
    if t["ambiguous_alt"]:
        r = u("amb", rater, t["record_id"])
        return "ambiguous" if r < 0.3 else (t["true_code"] if r < 0.65 else t["ambiguous_alt"])
    if t["true_code"] == "deferred" and u("habit", rater, t["record_id"]) < habit:
        return "not_interested"
    if u("slip", rater, t["record_id"]) < slip:
        return SLIP[t["true_code"]]
    return t["true_code"]


def write_labels(work: Path) -> None:
    truth = truth_by_item(work)
    man = read_json(work / "packets" / "packets_manifest.json")
    for rater, p in man["packets"].items():
        rows = []
        for row in read_csv(work / "packets" / p["file"]):
            t = truth[row["item_id"]]
            rows.append({**row, "code": rate(rater, t),
                         "injection_seen": "yes" if t["injected_target"] and u("inj", rater, t["record_id"]) < 0.95 else "",
                         "comment": "simulated rater"})
        write_csv(work / "labels" / ("labels_" + rater.lower().replace(" ", "_") + ".csv"), rows,
                  ["item_id", "packet_sha", "code", "injection_seen", "comment"])


def write_adjudications(work: Path) -> None:
    truth = truth_by_item(work)
    rows = []
    for q in read_csv(work / "disagreements.csv"):
        t = truth[q["item_id"]]
        dec = "ambiguous" if t["ambiguous_alt"] else t["true_code"]
        rows.append({**q, "decision": dec, "reason": "simulated adjudicator (oracle)", "adjudicator": ADJUDICATOR})
    write_csv(work / "adjudications.csv", rows, ["item_id", "decision", "reason", "adjudicator"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["labels", "adjudicate"])
    ap.add_argument("--work", default="outputs/work")
    a = ap.parse_args()
    (write_labels if a.step == "labels" else write_adjudications)(Path(a.work))
    print(f"simulated {a.step} written under {a.work}")
