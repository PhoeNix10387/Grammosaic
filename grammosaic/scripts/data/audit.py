"""Audit source-local units and metadata without constructing cross-database links."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from grammosaic.data.sources.database import SourceDatabase


class AuditSource(SourceDatabase):
    """Sequentially snapshot one source for checks without random disk traversal."""

    def __init__(self, directory):
        super().__init__(directory)
        self.db = sqlite3.connect(":memory:")
        self.db.deserialize(self.path.read_bytes())

    @contextmanager
    def connect(self):
        yield self.db


def audit(prepared: Path) -> dict:
    results = {}
    for directory in sorted(prepared.iterdir()):
        if not (directory / "records.sqlite").is_file():
            continue
        print(f"Auditing {directory.name}", flush=True)
        source = AuditSource(directory)
        with source.connect() as db:
            result = {
                "integrity": db.execute("PRAGMA integrity_check").fetchone()[0],
                "tables": {
                    name: count
                    for name, count in db.execute(
                        "SELECT table_name,count(*) FROM records GROUP BY table_name"
                    )
                },
                "cards": db.execute("SELECT count(*) FROM cards").fetchone()[0],
            }
        if directory.name == "autotyp":
            registered = {str(row["LID"]) for row in source.records("Register")}
            units = {}
            for table in source.tables():
                if table in {"metadata", "variable_overview"} or table.startswith("Definitions/"):
                    continue
                counts = Counter()
                missing = 0
                for row in source.records(table):
                    if row.get("LID") is None:
                        missing += 1
                    else:
                        counts[str(row["LID"])] += 1
                units[table] = {
                    "distinct_lids": len(counts),
                    "rows_without_lid": missing,
                    "repeated_lids": sum(n > 1 for n in counts.values()),
                    "lids_not_in_register": sorted(set(counts) - registered),
                }
            result["units"] = units
        if directory.name == "glottolog":
            rows = list(source.records("languoids"))
            ids = {row["ID"] for row in rows}
            result["duplicate_ids"] = len(rows) - len(ids)
            result["levels"] = dict(Counter(row["sections"]["core"]["level"] for row in rows))
            result["missing_ancestor_ids"] = sorted(
                {a for row in rows for a in row["ancestors"]} - ids
            )
        results[directory.name] = result
        source.db.close()
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepared", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(audit(args.prepared), indent=2) + "\n")
    print(f"Wrote {args.output}")
