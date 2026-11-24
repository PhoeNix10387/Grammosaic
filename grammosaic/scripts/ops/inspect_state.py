"""Print account counts and table names without credentials."""

import json
import sqlite3
from pathlib import Path

from sqlalchemy.engine import make_url

from grammosaic.config import ResourceConfig


def inspect():
    path = Path(make_url(ResourceConfig().database_url).database).resolve()
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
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
