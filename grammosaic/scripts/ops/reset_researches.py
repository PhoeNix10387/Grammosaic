"""Reset research database rows while retaining accounts. Does not erase external files."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from grammosaic.config import ResourceConfig
from grammosaic.platform.database import sqlite_file


def reset(config):
    path = sqlite_file(config.database_url, writable=True).path
    if not path.is_file():
        raise FileNotFoundError(path)
    directory = config.runtime_root / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    backup = directory / f"before-research-reset-{stamp}.sqlite3"
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db,
        closing(sqlite3.connect(backup)) as target,
    ):
        db.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Recovery backup failed integrity check")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        accounts = db.execute("SELECT count(*) FROM users").fetchone()[0]
        tables = {
            name
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if name.startswith("workspace_")
        }
        counts = {
            name: db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            for name in sorted(tables)
        }
        # Order distinct tables. A script revision can reference its parent in
        # the same table. SQLite checks that constraint after the whole DELETE.
        dependencies = {
            name: {row[2] for row in db.execute(f'PRAGMA foreign_key_list("{name}")') if row[2] != name}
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
