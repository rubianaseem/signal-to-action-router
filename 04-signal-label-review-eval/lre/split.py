"""Held-out split from the lock committed before any lre/ code. Split by company so one account never sits on both sides.

verify_lock() refuses to run if the export or the held-out company list differs from the hashes in HELDOUT_LOCK.json.
It never opens the simulator's answer key under data/ (that file belongs to evals/ only).
"""
from __future__ import annotations

from pathlib import Path

from .common import read_json, sha256_file, sha256_text


class LockError(RuntimeError):
    pass


def verify_lock(data_dir: Path, export_path: Path | None = None) -> dict:
    lock = read_json(data_dir / "HELDOUT_LOCK.json")
    export_path = export_path or data_dir / "feedback_export.csv"
    for name, path in (("feedback_export.csv", export_path), ("heldout_accounts.txt", data_dir / "heldout_accounts.txt")):
        got = sha256_file(path)
        if got != lock["files"][name]:
            raise LockError(f"{name} does not match HELDOUT_LOCK.json ({got[:12]} vs {lock['files'][name][:12]}): "
                            "the held-out split was changed after it was locked")
    return lock


def assign(records: list[dict], data_dir: Path, dev_sample_size: int, seed: int = 4) -> list[dict]:
    heldout = {x.strip() for x in (data_dir / "heldout_accounts.txt").read_text(encoding="utf-8").splitlines() if x.strip()}
    for r in records:
        r["split"] = "heldout" if r["company"] in heldout else "dev"
    ok_dev = [r for r in records if r["status"] == "ok" and r["split"] == "dev"]
    ok_dev.sort(key=lambda r: sha256_text(str(seed) + r["item_id"]))
    chosen = {r["item_id"] for r in ok_dev[:dev_sample_size]}
    for r in records:
        r["to_label"] = r["status"] == "ok" and (r["split"] == "heldout" or r["item_id"] in chosen)
    return records
