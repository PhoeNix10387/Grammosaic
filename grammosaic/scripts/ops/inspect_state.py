"""Print account counts and table names without credentials."""

import json
import sqlite3
from contextlib import closing

from grammosaic.config import ResourceConfig
from grammosaic.platform.database import sqlite_file


def inspect():
    path = sqlite_file(ResourceConfig().database_url).path
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        result = {
            "database": str(path),
        }
        result["counts"] = {
            name: db.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            for name in ("users", "sessions")
        }
        result["tables"] = [
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        ]
    return result


if __name__ == "__main__":
    print(json.dumps(inspect(), indent=2))
