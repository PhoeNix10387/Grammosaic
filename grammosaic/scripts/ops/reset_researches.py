"""Explicitly remove all private research records, retaining accounts and public data."""

import argparse
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from grammosaic.config import ResourceConfig


def reset(config):
    prefix = "sqlite+pysqlite:///"
    if not config.database_url.startswith(prefix) or ":memory:" in config.database_url:
        raise ValueError("A file-backed SQLite installation is required")
    path = Path(config.database_url.removeprefix(prefix))
    if not path.is_file():
        raise FileNotFoundError(path)
    directory = config.runtime_root / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    backup = directory / f"before-research-reset-{stamp}.sqlite3"
    with sqlite3.connect(path) as db, sqlite3.connect(backup) as target:
        db.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Recovery backup failed integrity check")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        tables = {
            name
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if name.startswith("workspace_")
        }
        counts = {
            name: db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            for name in sorted(tables)
        }
        # Delete children before parents, including tables introduced by any domain.
        dependencies = {
            name: {row[2] for row in db.execute(f'PRAGMA foreign_key_list("{name}")')}
            for name in tables
        }
        pending = set(tables)
        while pending:
            children = {
                name
                for name in pending
                if not any(name in dependencies[other] for other in pending)
            }
            if not children:
                raise ValueError("Research schema contains a foreign-key cycle")
            for name in sorted(children):
                db.execute(f'DELETE FROM "{name}"')
            pending -= children
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Research reset left invalid references")
        db.commit()
        accounts = db.execute("SELECT count(*) FROM users").fetchone()[0]
    report = {
        "time": stamp,
        "backup": str(backup),
        "deleted": counts,
        "accounts_retained": accounts,
    }
    (directory / f"research-reset-{stamp}.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all-researches", action="store_true", required=True)
    args = parser.parse_args()
    print(json.dumps(reset(ResourceConfig()), indent=2))
