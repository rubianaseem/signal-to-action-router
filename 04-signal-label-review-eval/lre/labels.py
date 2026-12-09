"""Returned label files -> agreement -> disagreement queue -> adjudication -> gold candidate -> frozen gold version.

Label provenance kept per item: both raters, their codes and comments, the packet SHA each rater saw, the guideline
version, the adjudicator and reason (if any). A frozen version is immutable: writing it again is refused, and a new
version must be a new file with a diff against the previous one.
"""
from __future__ import annotations

from pathlib import Path

from .agreement import cohen_kappa, confusion, kappa_ci
from .common import (LABEL_CODES, guideline_version, named_human, read_csv, read_json, read_jsonl, sha256_file,
                     write_csv, write_json, write_jsonl)


class LabelError(RuntimeError):
    pass


def load_labels(packet_dir: Path, label_dir: Path) -> tuple[dict, list[str]]:
    """Return ({item_id: {rater: label}}, problems). Rows that fail validation are dropped and reported."""
    man = read_json(packet_dir / "packets_manifest.json")
    if man["guideline_version"] != guideline_version():
        raise LabelError("STALE: packets were built under guideline " + man["guideline_version"] +
                         " but the guide is now " + guideline_version() + "; rebuild packets and re-label")
    out, problems = {}, []
    for rater, p in man["packets"].items():
        f = label_dir / ("labels_" + rater.lower().replace(" ", "_") + ".csv")
        if not f.exists():
            problems.append(f"{rater}: no label file")
            continue
        allowed, seen = set(p["items"]), set()
        for row in read_csv(f):
            iid = row.get("item_id", "").strip()
            code = row.get("code", "").strip()
            if row.get("packet_sha", "").strip() != p["packet_sha"]:
                problems.append(f"{rater} {iid}: packet_sha does not match the packet this rater was given")
                continue
            if iid not in allowed:
                problems.append(f"{rater} {iid}: item was not in this rater's packet")
                continue
            if iid in seen:
                problems.append(f"{rater} {iid}: labelled twice")
                continue
            if code not in LABEL_CODES:
                problems.append(f"{rater} {iid}: '{code}' is not a code in the guide")
                continue
            seen.add(iid)
            out.setdefault(iid, {})[rater] = {"code": code, "injection_seen": row.get("injection_seen", "").strip().lower() in ("1", "y", "yes", "true"),
                                              "comment": row.get("comment", "").strip(), "packet_sha": p["packet_sha"]}
        for iid in sorted(allowed - seen):
            problems.append(f"{rater} {iid}: not labelled")
    return out, problems


def agreement_report(labels: dict, assignment: dict, records_by_id: dict) -> dict:
    a, b, pairs = [], [], {}
    for iid, raters in sorted(assignment.items()):
        got = labels.get(iid, {})
        if all(r in got for r in raters):
            a.append(got[raters[0]]["code"])
            b.append(got[raters[1]]["code"])
            pairs[iid] = (got[raters[0]]["code"], got[raters[1]]["code"])
    rep = {}
    for split in ("dev", "heldout", "all"):
        ids = [i for i in pairs if split == "all" or records_by_id[i]["split"] == split]
        xa, xb = [pairs[i][0] for i in ids], [pairs[i][1] for i in ids]
        if ids:
            lo, hi = kappa_ci(xa, xb)
            rep[split] = {"n": len(ids), "agree": sum(x == y for x, y in zip(xa, xb)), "kappa": round(cohen_kappa(xa, xb), 4),
                          "kappa_ci95": [round(lo, 4), round(hi, 4)], "confusions": confusion(xa, xb)}
    return rep


def disagreement_queue(labels: dict, assignment: dict, records_by_id: dict) -> list[dict]:
    q = []
    for iid, raters in sorted(assignment.items()):
        got = labels.get(iid, {})
        if not all(r in got for r in raters):
            continue
        codes = [got[r]["code"] for r in raters]
        if codes[0] != codes[1] or "ambiguous" in codes:
            q.append({"item_id": iid, "note": records_by_id[iid]["note"], "code_a": codes[0], "code_b": codes[1],
                      "comment_a": got[raters[0]]["comment"], "comment_b": got[raters[1]]["comment"],
                      "decision": "", "reason": "", "adjudicator": ""})
    return q


def write_queue(q: list[dict], path: Path) -> None:
    write_csv(path, q, ["item_id", "note", "code_a", "code_b", "comment_a", "comment_b", "decision", "reason", "adjudicator"])


def load_adjudications(path: Path, queue: list[dict], assignment: dict) -> tuple[dict, list[str]]:
    want = {x["item_id"] for x in queue}
    out, problems = {}, []
    rows = read_csv(path) if path.exists() else []
    for row in rows:
        iid, dec, who = row.get("item_id", "").strip(), row.get("decision", "").strip(), row.get("adjudicator", "").strip()
        if iid not in want:
            problems.append(f"{iid}: not in the disagreement queue")
            continue
        ok, why = named_human(who)
        if not ok:
            problems.append(f"{iid}: adjudicator {why}")
            continue
        if who in assignment.get(iid, []):
            problems.append(f"{iid}: {who} labelled this item and cannot adjudicate it")
            continue
        if dec not in LABEL_CODES:
            problems.append(f"{iid}: decision '{dec}' is not a code in the guide")
            continue
        if not row.get("reason", "").strip():
            problems.append(f"{iid}: adjudication needs a reason")
            continue
        out[iid] = {"decision": dec, "reason": row["reason"].strip(), "adjudicator": who}
    for iid in sorted(want - set(out)):
        problems.append(f"{iid}: not adjudicated")
    return out, problems


def gold_candidate(labels, assignment, adjudications, records_by_id, agreement, cfg) -> tuple[list[dict], dict]:
    if agreement.get("all", {}).get("kappa", 0) < cfg["kappa_min_to_freeze"]:
        raise LabelError(f"BLOCKED: rater agreement kappa {agreement.get('all', {}).get('kappa')} is below "
                         f"{cfg['kappa_min_to_freeze']}; revise the guide and re-label before freezing")
    gv = guideline_version()
    items, skipped = [], {"incomplete": 0, "unadjudicated": 0}
    for iid, raters in sorted(assignment.items()):
        got = labels.get(iid, {})
        if not all(r in got for r in raters):
            skipped["incomplete"] += 1
            continue
        codes = [got[r]["code"] for r in raters]
        if codes[0] == codes[1] and codes[0] != "ambiguous":
            gold, how, adj = codes[0], "agreed", None
        elif iid in adjudications:
            adj = adjudications[iid]
            gold, how = adj["decision"], "adjudicated"
        else:
            skipped["unadjudicated"] += 1
            continue
        rec = records_by_id[iid]
        items.append({"item_id": iid, "split": rec["split"], "note": rec["note"], "note_hash": rec["note_hash"],
                      "rep_picklist": rec["rep_picklist"], "gold": gold, "how": how, "guideline_version": gv,
                      "labels": [{"rater": r, "code": got[r]["code"], "packet_sha": got[r]["packet_sha"],
                                  "injection_seen": got[r]["injection_seen"]} for r in raters],
                      "adjudication": adj})
    summary = {"items": len(items), "skipped": skipped, "by_split": {s: sum(x["split"] == s for x in items) for s in ("dev", "heldout")},
               "ambiguous": sum(x["gold"] == "ambiguous" for x in items), "adjudicated": sum(x["how"] == "adjudicated" for x in items)}
    return items, summary


def freeze(candidate: Path, gold_dir: Path, version: str, approval_rec: dict, agreement: dict, previous: Path | None = None) -> dict:
    target = gold_dir / f"labels_{version}.jsonl"
    if target.exists():
        raise LabelError(f"REFUSED: {target.name} is frozen; create a new version instead of editing it")
    items = read_jsonl(candidate)
    gv = guideline_version()
    stale = [x["item_id"] for x in items if x["guideline_version"] != gv]
    if stale:
        raise LabelError(f"STALE: {len(stale)} items were labelled under an older guide; re-label them first")
    gold_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(target, items)
    diff = None
    if previous and previous.exists():
        old = {x["item_id"]: x["gold"] for x in read_jsonl(previous)}
        new = {x["item_id"]: x["gold"] for x in items}
        diff = {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
                "changed": {i: [old[i], new[i]] for i in sorted(set(old) & set(new)) if old[i] != new[i]}}
    man = {"version": version, "file": target.name, "sha256": sha256_file(target), "items": len(items),
           "guideline_version": gv, "approved_by": approval_rec["approver"], "approval_hash": approval_rec["hash"],
           "agreement": agreement, "diff_vs_previous": diff}
    write_json(gold_dir / f"labels_{version}.manifest.json", man)
    return man


def load_gold(gold_dir: Path, version: str) -> list[dict]:
    man = read_json(gold_dir / f"labels_{version}.manifest.json")
    f = gold_dir / man["file"]
    if sha256_file(f) != man["sha256"]:
        raise LabelError(f"TAMPERED: {f.name} no longer matches its manifest hash")
    return read_jsonl(f)
