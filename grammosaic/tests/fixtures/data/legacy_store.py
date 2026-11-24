"""Minimal SQLite fixture writer for retained source-format read tests."""
import json
import sqlite3


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class Store:
    def __init__(self, path):
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE records (table_name TEXT, ordinal INTEGER, source_id TEXT,
                payload TEXT NOT NULL, PRIMARY KEY(table_name,ordinal));
            CREATE INDEX records_source ON records(table_name,source_id);
            CREATE TABLE tables (name TEXT PRIMARY KEY, schema_json TEXT NOT NULL);
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE cards (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        """)
        self.counts = {}

    def table(self, name, rows, schema):
        self.db.execute("INSERT INTO tables VALUES (?,?)", (name, dump(schema)))
        count = 0
        for count, row in enumerate(rows, 1):
            key = row.get("ID", row.get("id", row.get("LID")))
            self.db.execute("INSERT INTO records VALUES (?,?,?,?)",
                (name, count, str(key) if key is not None else None, dump(row)))
        self.counts[name] = count

    def card(self, value):
        self.db.execute("INSERT INTO cards VALUES (?,?)", (value["id"], dump(value)))
