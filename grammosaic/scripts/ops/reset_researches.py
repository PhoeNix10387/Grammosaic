"""Reset research database rows while retaining accounts. Does not erase external files."""

import argparse
import json
from datetime import UTC, datetime

from grammosaic.config import ResourceConfig
from grammosaic.platform.database import sqlite_file
from scripts.ops.workspace_maintenance import (
    backup_sqlite,
    check_installation,
    live_database,
    maintenance,
    require_idle,
)


def reset(config):
    path = sqlite_file(config.database_url, writable=True).path
    if not path.is_file():
        raise FileNotFoundError(path)
    root = config.runtime_root.resolve(strict=True)
    with (
        maintenance(root, offline=True, database=path),
        live_database(path, writable=True) as db,
    ):
        db.execute("PRAGMA foreign_keys=ON")
        # All commits before BEGIN are in the backup. No writer can commit
        # between that snapshot and the DELETE statements on this connection.
        db.execute("BEGIN IMMEDIATE")
        names = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        check_installation(db.execute, names, root)
        require_idle(path, root / "uploads")
        if db.execute("SELECT 1 FROM workspace_knowledge_uses WHERE pending LIMIT 1").fetchone():
            raise SystemExit("Complete pending borrowed thread cleanup before reset")
        directory = root / "backups"
        directory.mkdir(mode=0o700, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        backup = directory / f"before-research-reset-{stamp}.sqlite3"
        backup_sqlite(path, backup)
        accounts = db.execute("SELECT count(*) FROM users").fetchone()[0]
        tables = {name for name in names if name.startswith("workspace_")}
        counts = {
            name: db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            for name in sorted(tables)
        }
        # Order distinct tables. A script revision can reference its parent in
        # the same table. SQLite checks that constraint after the whole DELETE.
        dependencies = {
            name: {
                row[2] for row in db.execute(f'PRAGMA foreign_key_list("{name}")')
                if row[2] != name
            }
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
