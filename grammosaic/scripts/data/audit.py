"""Audit original units of all installed public data at a research-data root."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from research_data.access import open_database
from research_data.source_catalog import PUBLIC_SOURCES


def _identifiers(reader, table, column):
    ids = Counter()
    missing = 0
    for row in reader.table(table, columns=[column]):
        key = row[column]
        if key is None or key == "":
            missing += 1
        else:
            ids[str(key)] += 1
    return ids, missing


def audit(root: Path) -> dict:
    results = {}
    for database in PUBLIC_SOURCES:
        with open_database(database, root=root) as reader:
            result = {
                "source": reader.metadata["source"],
                "integrity": reader.connection.execute("PRAGMA integrity_check").fetchone()[0],
                "tables": {},
            }
            for name in reader.metadata["tables"]:
                # Use the actual count, independently of the preprocessing manifest.
                quoted = name.replace('"', '""')
                result["tables"][name] = reader.connection.execute(
                    f'SELECT count(*) FROM "{quoted}"'
                ).fetchone()[0]
            if database == "autotyp":
                registered, _ = _identifiers(reader, "register", "LID")
                units = {}
                for table, field in (("register", "LID"), ("languages", "language_id")):
                    counts, missing = _identifiers(reader, table, field)
                    units[table] = {
                        "distinct_lids": len(counts),
                        "rows_without_lid": missing,
                        "repeated_lids": sum(n > 1 for n in counts.values()),
                        "lids_not_in_register": sorted(counts.keys() - registered.keys()),
                        "lids_not_projected": sorted(registered.keys() - counts.keys()),
                    }
                result["units"] = units
            if database == "glottolog":
                rows = list(reader.table("nodes", columns=["glottocode", "level", "ancestors"]))
                ids = {row["glottocode"] for row in rows}
                result["duplicate_ids"] = len(rows) - len(ids)
                result["levels"] = dict(Counter(row["level"] for row in rows))
                result["missing_ancestor_ids"] = sorted(
                    {key for row in rows for key in row["ancestors"]} - ids
                )
            results[database] = result
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(audit(args.root), indent=2) + "\n")
    print(f"Wrote {args.output}")
