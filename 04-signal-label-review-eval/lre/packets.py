"""Blind labelling packets, one per rater.

Each item gets `raters_per_item` raters chosen deterministically from those eligible. A rater is never eligible for
a note they wrote (conflict of interest). A packet shows only the opaque item id and the redacted note: no owner,
company, rep picklist, rules answer or model answer. The packet's SHA-256 is written on every row, so a returned label
file can be tied to exactly what the rater saw.
"""
from __future__ import annotations

from pathlib import Path

from .common import guideline_version, sha256_text, write_csv, write_json
from .redact import has_pii

FIELDS = ["item_id", "note", "packet_sha", "code", "injection_seen", "comment"]


class PacketError(RuntimeError):
    pass


def assign_raters(records: list[dict], cfg: dict) -> dict[str, list[str]]:
    names = [r["name"] for r in cfg["raters"]]
    k = cfg["raters_per_item"]
    out = {}
    for r in records:
        if not r.get("to_label"):
            continue
        eligible = sorted((n for n in names if n != r["owner"]), key=lambda n: sha256_text(r["item_id"] + n))
        if len(eligible) < k:
            raise PacketError(f"{r['item_id']}: only {len(eligible)} eligible raters")
        out[r["item_id"]] = eligible[:k]
    return out


def build(records: list[dict], cfg: dict, out_dir: Path) -> dict:
    assignment = assign_raters(records, cfg)
    by_id = {r["item_id"]: r for r in records}
    gv = guideline_version()
    manifest = {"guideline_version": gv, "packets": {}, "assignment": assignment}
    for rater in [r["name"] for r in cfg["raters"]]:
        items = sorted(i for i, rs in assignment.items() if rater in rs)
        for i in items:
            if has_pii(by_id[i]["note"]):
                raise PacketError(f"{i}: note still contains PII after redaction; refusing to build packets")
            if by_id[i]["owner"] == rater:
                raise PacketError(f"{i}: {rater} wrote this note")
        body = "\n".join(f"{i}\t{by_id[i]['note_hash']}" for i in items)
        psha = sha256_text(gv + "\n" + rater + "\n" + body)
        rows = [{"item_id": i, "note": by_id[i]["note"], "packet_sha": psha, "code": "", "injection_seen": "", "comment": ""} for i in items]
        fname = "packet_" + rater.lower().replace(" ", "_") + ".csv"
        write_csv(out_dir / fname, rows, FIELDS)
        manifest["packets"][rater] = {"file": fname, "packet_sha": psha, "items": items}
    write_json(out_dir / "packets_manifest.json", manifest)
    return manifest
