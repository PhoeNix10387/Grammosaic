"""Restore a SQLite recovery point into a NEW file; never overwrite an active database."""

import argparse
import sqlite3
from pathlib import Path


def restore(backup: Path, target: Path):
    if target.exists():
        raise FileExistsError("Choose a new destination; existing records are never overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(backup.resolve().as_uri() + "?mode=ro", uri=True) as source:
        if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Recovery source failed SQLite integrity check")
        # Exclusive creation prevents accidentally replacing a concurrently created destination.
        target.touch(exist_ok=False)
        with sqlite3.connect(target) as destination:
            source.backup(destination)
    print(f"Restored to {target}; inspect it before selecting it as the application database")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    restore(args.backup, args.target)
