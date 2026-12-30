"""Load the versioned note sets. The held-out file is checked against its lock before it is read."""
from __future__ import annotations

import json
from pathlib import Path

from sofl.util import sha256_file

D = Path(__file__).resolve().parent / "notes"


class NotesLockError(Exception):
    pass


def load_heldout():
    lock = json.loads((D / "notes_heldout_v2.lock.json").read_text())
    if sha256_file(D / "notes_heldout_v2.jsonl") != lock["sha256"]:
        raise NotesLockError("notes_heldout_v2.jsonl changed after it was locked")
    return [json.loads(l) for l in (D / "notes_heldout_v2.jsonl").read_text().splitlines() if l.strip()]


def load_dev():
    return [json.loads(l) for l in (D / "notes_dev_v2.jsonl").read_text().splitlines() if l.strip()]
