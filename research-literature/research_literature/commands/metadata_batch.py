"""Explicit bibliography batch maintenance; validation uses an isolated catalogue copy."""

from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from pathlib import Path

from research_literature.catalog.bibliography import (
    apply_batch,
    audit,
    doi_conflicts,
    initialize_bibliography,
    rollback_batch,
)
from research_literature.catalog.source_store import encoded
from research_literature.releases import catalog_path


def validate_batch(root, batch_id, proposals):
    """Exercise migration and application against SQLite backup, never the real catalogue."""
    original = catalog_path(root).as_uri() + "?mode=ro"
    with tempfile.TemporaryDirectory(
        prefix="research-literature-bibliography-validation-"
    ) as temporary:
        candidate = Path(temporary)
        source = sqlite3.connect(original, uri=True)
        target = sqlite3.connect(candidate / "catalog.sqlite")
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        initialize_bibliography(candidate)
        result = apply_batch(candidate, batch_id, proposals)
        with sqlite3.connect(candidate / "catalog.sqlite") as db:
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
            conflicts = doi_conflicts(db)
        if integrity != "ok" or foreign_keys:
            raise ValueError("Candidate catalogue integrity or foreign-key check failed")
        return {
            "validated": True,
            "applied_to_source": False,
            "candidate_result": result,
            "integrity": integrity,
            "doi_conflicts": conflicts,
        }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["initialize", "audit", "validate", "apply", "rollback"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--batch-id")
    parser.add_argument("--proposals", type=Path)
    parser.add_argument("--output", type=Path, help="JSON result; otherwise printed to stdout")
    args = parser.parse_args(argv)
    if args.action in {"validate", "apply", "rollback"} and not args.batch_id:
        parser.error("--batch-id is required")
    if args.action in {"validate", "apply"} and not args.proposals:
        parser.error("--proposals is required")
    proposals = json.loads(args.proposals.read_text()) if args.proposals else None
    if isinstance(proposals, dict):
        proposals = proposals["proposals"]
    try:
        if args.action == "initialize":
            result = initialize_bibliography(args.root)
        elif args.action == "audit":
            result = audit(args.root)
        elif args.action == "validate":
            result = validate_batch(args.root, args.batch_id, proposals)
        elif args.action == "apply":
            result = apply_batch(args.root, args.batch_id, proposals)
        else:
            result = rollback_batch(args.root, args.batch_id)
    except (ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Bibliography {args.action} failed: {error}\n")
    output = encoded(result) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output)
    else:
        print(output, end="")
    return result


if __name__ == "__main__":
    main()
