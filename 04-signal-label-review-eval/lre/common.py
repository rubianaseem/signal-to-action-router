"""Shared helpers. Hashing and atomic JSON come from the vendored slice 2 util (sofl.util)."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from sofl.util import canonical_json, read_json, sha256_bytes, sha256_file, sha256_text, write_json  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
CODES = ["meeting_booked", "contacted_no_reply", "not_interested", "wrong_contact", "deferred", "not_actioned", "unclear"]
LABEL_CODES = CODES + ["ambiguous"]
GUIDE = ROOT / "docs" / "LABELLING_GUIDE.md"


def guideline_version(path: Path = GUIDE) -> str:
    return "g:" + sha256_file(path)[:16]


def sha_obj(obj) -> str:
    return sha256_text(canonical_json(obj))


def write_jsonl(path, rows) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")
    tmp.replace(p)


def read_jsonl(path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def read_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return [{(k or "").strip(): (v if v is not None else "") for k, v in r.items()} for r in csv.DictReader(fh)]


def write_csv(path, rows, fields) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


_MACHINE = re.compile(r"\b(bot|agent|service|svc|system|automation|automated|script|cron|ci|api|ai|llm|gpt|claude|grok|"
                      r"copilot|admin|root|test|demo|noreply|no-reply)\b", re.I)
_HUMAN = re.compile(r"^[A-Z][a-zA-Z'\-]+(?: [A-Z][a-zA-Z'\-]+)+$")


def named_human(name: str) -> tuple[bool, str]:
    """A named human is 'First Last' (letters only) and contains no machine-like token."""
    n = (name or "").strip()
    if not _HUMAN.match(n):
        return False, f"'{n}' is not a 'First Last' name"
    if _MACHINE.search(n.replace("-", " ")):
        return False, f"'{n}' looks like an agent or service identity"
    return True, ""
