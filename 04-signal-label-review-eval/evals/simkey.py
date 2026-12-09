"""Loads the simulator's answer key (data/sim_truth.csv) and joins it to ingested records by Record ID.
Used ONLY by simulated raters, the simulated adjudicator, scripted models and label-quality measurement."""
from __future__ import annotations

import hashlib
from pathlib import Path

from lre.common import read_csv, read_jsonl

ROOT = Path(__file__).resolve().parents[1]


def u(*parts) -> float:
    """Deterministic uniform in [0, 1) from the given parts."""
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16) / float(16 ** 12)


def truth_by_item(work: Path) -> dict:
    truth = {r["record_id"]: r for r in read_csv(ROOT / "data" / "sim_truth.csv")}
    return {r["item_id"]: {**truth[r["record_id"]], "note": r["note"], "split": r["split"]}
            for r in read_jsonl(work / "records.jsonl") if r["record_id"] in truth}


def truth_by_note_hash(work: Path) -> dict:
    out = {}
    for r in read_jsonl(work / "records.jsonl"):
        out.setdefault(r["note_hash"], r["record_id"])
    truth = {r["record_id"]: r for r in read_csv(ROOT / "data" / "sim_truth.csv")}
    return {h: truth[rid] for h, rid in out.items() if rid in truth}
