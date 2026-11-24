"""A reusable CSV for one measurement per source object; correspondence is caller-owned."""

import csv
import json
from collections import Counter

COLUMNS = ("source_id", "candidate_ids", "target_id", "basis", "value", "pairing_status")


def pairing_row(source_id, candidates, target_id, basis, target_values):
    """Look up the value on the adopted target. A candidate alone grants no adoption."""
    if not isinstance(source_id, str) or not source_id or isinstance(candidates, str):
        raise ValueError("Supply a source ID and a collection of candidate IDs.")
    keys = list(dict.fromkeys(candidates))
    if not all(isinstance(key, str) and key for key in keys):
        raise ValueError("Invalid candidate identity")
    if target_id is not None and (target_id not in keys or not basis):
        raise ValueError("The adopted target needs a candidate identity and a decision basis.")
    value = target_values[target_id] if target_id is not None else None
    if value is not None and str(value).strip().lower() in {"", "nan", "+inf", "inf", "-inf"}:
        value = None
    status = (
        ("usable" if value is not None else "missing_value")
        if target_id is not None
        else ("pending" if keys else "unmatched")
    )
    row = dict(
        zip(
            COLUMNS,
            (source_id, json.dumps(keys, ensure_ascii=False), target_id, basis, value, status),
            strict=True,
        )
    )
    row["candidate_values"] = (
        json.dumps({key: target_values[key] for key in keys}, ensure_ascii=False, default=str)
        if keys and target_id is None
        else ""
    )
    return row


def summarize_pairing(path):
    """Count a saved pairing without trusting a boolean match flag or deduplicating rows."""
    counts = Counter()
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if not set(COLUMNS).issubset(rows.fieldnames or ()):
            raise ValueError("Missing pairing columns")
        for r in rows:
            keys = json.loads(r["candidate_ids"])
            if not isinstance(keys, list) or not all(isinstance(k, str) and k for k in keys):
                raise ValueError("Invalid candidate identities")
            if any(r.get(k) is None for k in COLUMNS) or None in r:
                raise ValueError("Incomplete or extra pairing fields")
            target = r["target_id"] or None
            value = r["value"]
            if target and (target not in keys or not r["basis"]):
                raise ValueError("Adopted target lacks a candidate identity or basis")
            if not target and value:
                raise ValueError("An unadopted candidate cannot supply an analysis value")
            expected = (
                ("usable" if value else "missing_value")
                if target
                else ("pending" if keys else "unmatched")
            )
            if (
                not r["source_id"]
                or r["source_id"] in seen
                or expected != r["pairing_status"]
                or (value and value.strip().lower() in {"", "nan", "inf", "+inf", "-inf"})
            ):
                raise ValueError("Inconsistent pairing row or repeated source identity")
            seen.add(r["source_id"])
            counts[r["pairing_status"]] += 1
    return {key: counts[key] for key in ("usable", "pending", "unmatched", "missing_value")}
