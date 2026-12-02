"""Back up SQLite, then add Workspace tables without changing accounts or existing records."""

import argparse
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.schema import CreateIndex

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.storage import ARTIFACT_READING_INDEX, PATH_ARTIFACT_INDEX, PROPOSAL_START_INDEX, TABLES
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Base, Database


def initialize(config):
    url = config.database_url
    prefix = "sqlite+pysqlite:///"
    if not url.startswith(prefix) or ":memory:" in url:
        raise ValueError("Initialization requires a file-backed SQLite database")
    path = Path(url.removeprefix(prefix))
    backup = None
    if path.exists():
        directory = config.runtime_root / "backups"
        directory.mkdir(parents=True, exist_ok=True)
        backup = directory / (
            "before-workspace-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + ".sqlite3"
        )
        with (
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as source,
            sqlite3.connect(backup) as target,
        ):
            source.backup(target)
    database = Database(url)
    try:
        initialize_accounts(database)
        Base.metadata.create_all(database.engine, tables=TABLES, checkfirst=True)
        # create_all skips indexes on an existing table.
        with database.engine.begin() as connection:
            for index in (PATH_ARTIFACT_INDEX, ARTIFACT_READING_INDEX, PROPOSAL_START_INDEX):
                connection.execute(CreateIndex(index, if_not_exists=True))
    finally:
        database.dispose()
    print(f"Workspace tables ready; recovery snapshot: {backup or 'new empty installation'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", type=Path)
    args = parser.parse_args()
    initialize(ResourceConfig(**({"runtime_root": args.runtime_root} if args.runtime_root else {})))
