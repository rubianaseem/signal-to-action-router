"""Rep-feedback export -> clean, redacted, de-duplicated records.

Input: a CRM task export (data/feedback_export.csv shape, see docs/DATA_CONTRACTS.md). Output records carry an opaque
item_id, the redacted note, its hash, the rep's picklist value mapped to a code (or none), and a status:
  ok                     goes on to sampling and labelling
  no_text                blank or placeholder note; nothing for a human to label
  conflicting_duplicate  same Record ID exported twice with different notes; both copies held for review
Exact re-exports (same id, same note) are dropped and counted. Dates in three formats are parsed; others are flagged.
"""
from __future__ import annotations

from datetime import datetime

from .common import read_csv, sha256_text
from .redact import redact

REQUIRED = ["Record ID", "Associated Company", "Activity Date", "Activity Owner", "Outcome", "Notes"]


class ExportError(ValueError):
    pass


def parse_date(s: str):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%b %d %Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def item_id(record_id: str) -> str:
    return "it_" + sha256_text("item:" + record_id.strip())[:10]


def ingest(path, cfg: dict) -> tuple[list[dict], dict]:
    rows = read_csv(path)
    if not rows:
        raise ExportError("export is empty")
    missing = [c for c in REQUIRED if c not in rows[0]]
    if missing:
        raise ExportError(f"export is missing columns: {missing}")
    pmap = {k.lower(): v for k, v in cfg["picklist_map"].items()}
    blanks = set(cfg["blank_notes"])
    by_id: dict[str, list[dict]] = {}
    stats = {"rows": len(rows), "exact_duplicates": 0, "conflicting_ids": 0, "no_text": 0, "bad_dates": 0,
             "redacted": {"email": 0, "phone": 0, "url": 0}, "picklist_blank_or_other": 0}
    for r in rows:
        rid = (r.get("Record ID") or "").strip()
        if not rid:
            raise ExportError("row without Record ID")
        note, counts = redact(r.get("Notes", ""))
        for k, v in counts.items():
            stats["redacted"][k] += v
        d = parse_date(r.get("Activity Date", ""))
        if d is None:
            stats["bad_dates"] += 1
        pick = pmap.get((r.get("Outcome") or "").strip().lower())
        if pick is None:
            stats["picklist_blank_or_other"] += 1
        rec = {"item_id": item_id(rid), "record_id": rid, "company": r["Associated Company"].strip(),
               "owner": r["Activity Owner"].strip(), "activity_date": d, "rep_picklist": pick,
               "note": note, "note_hash": sha256_text(note)}
        by_id.setdefault(rid, []).append(rec)
    out = []
    for rid, recs in by_id.items():
        hashes = {x["note_hash"] for x in recs}
        stats["exact_duplicates"] += len(recs) - len(hashes) if len(hashes) == 1 else 0
        rec = dict(recs[0])
        if len(hashes) > 1:
            stats["conflicting_ids"] += 1
            rec["status"] = "conflicting_duplicate"
        elif rec["note"].strip(" .").lower().replace("/", " ") in blanks or len(rec["note"].strip()) < 2:
            stats["no_text"] += 1
            rec["status"] = "no_text"
        else:
            rec["status"] = "ok"
        out.append(rec)
    out.sort(key=lambda x: x["item_id"])
    stats["records"] = len(out)
    stats["ok"] = sum(x["status"] == "ok" for x in out)
    return out, stats
