"""Back up SQLite, then add Workspace tables without changing accounts or existing records."""

import argparse
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.schema import CreateIndex

from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Base, Database, sqlite_file
from grammosaic.storage.workspace import (
    ARTIFACT_READING_INDEX,
    BACKGROUND_RUN_INDEX,
    PATH_ARTIFACT_INDEX,
    PROPOSAL_START_INDEX,
    TABLES,
    ensure_workbench_triggers,
)
from scripts.ops.workspace_maintenance import backup_sqlite, check_installation, maintenance


def initialize(config):
    url = config.database_url
    path = sqlite_file(url, writable=True).path
    backup = None
    config.runtime_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with maintenance(config.runtime_root, offline=True, database=path):
        if path.exists():
            directory = config.runtime_root / "backups"
            directory.mkdir(mode=0o700, exist_ok=True)
            backup = directory / (
                "before-workspace-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + ".sqlite3"
            )
            backup_sqlite(path, backup)
        initialize_schema(url, runtime_root=config.runtime_root)
    print(f"Workspace tables ready; recovery snapshot: {backup or 'new empty installation'}")


def repair_workspace_schema(connection):
    """Restore the secondary objects that create_all skips on existing tables."""
    ensure_workbench_triggers(connection)
    for index in (
        PATH_ARTIFACT_INDEX, ARTIFACT_READING_INDEX, PROPOSAL_START_INDEX, BACKGROUND_RUN_INDEX,
    ):
        connection.execute(CreateIndex(index, if_not_exists=True))


def initialize_schema(url: str, *, runtime_root: Path | None = None):
    """Apply the shared account and research schema after taking a recovery snapshot."""
    from grammosaic.app.accounts.initialization import initialize_accounts

    database = Database(url)
    try:
        with database.engine.begin() as connection:
            # SQLite's legacy transaction mode leaves DDL outside an implicit BEGIN.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            initialize_accounts(connection)
            tables = set(connection.exec_driver_sql(
                "SELECT lower(name) FROM sqlite_master WHERE type='table'"
            ).scalars())
            check_installation(connection.exec_driver_sql, tables, runtime_root)
            Base.metadata.create_all(connection, tables=TABLES, checkfirst=True)
            repair_workspace_schema(connection)
    finally:
        database.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", type=Path)
    args = parser.parse_args()
    initialize(ResourceConfig(**({"runtime_root": args.runtime_root} if args.runtime_root else {})))
