"""Acceptance checks for FTS5 tables whose content lives in other tables."""

import re
import sqlite3


def check_postings(db: sqlite3.Connection, *, fields: bool) -> None:
    """Run on a writable candidate or a private scratch copy of a sealed database."""
    tables = ("fts_words", "fts_trigrams") + (("fts_fields",) if fields else ())
    for table in tables:
        try:
            # Without rank=1 SQLite checks only the index's internal consistency.
            # A count on an external-content table reads the *source*, even if
            # the index has never been populated.
            db.execute(f"INSERT INTO {table}({table},rank) VALUES ('integrity-check',1)")
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"{table} postings differ from their source") from exc


def probe_postings(db: sqlite3.Connection, *, fields: bool) -> None:
    """Retrieve a known row in each installed channel without writing to the release."""
    channels = [("fts_words", "passages", "text"), ("fts_trigrams", "passages", "text")]
    if fields:
        channels.append(("fts_fields", "structures", "normal"))
    for table, source, column in channels:
        try:
            # Check the virtual table even when the edition has no searchable field.
            db.execute(f"SELECT rowid FROM {table} WHERE {table} MATCH ? LIMIT 0", ('"test"',))
            for row, text in db.execute(f"SELECT rowid,{column} FROM {source} ORDER BY rowid"):
                if table == "fts_trigrams":
                    if len(text) < 3:
                        continue
                    token = text[:3]
                else:
                    # Let the index tokenize the original spelling. Python's \w
                    # splits a word such as mána at its combining accent.
                    token = next(
                        (part[0] for part in re.finditer(r"\S+", text)
                         if any(c.isalnum() for c in part[0])),
                        None,
                    )
                    if token is None:
                        continue
                match = '"' + token.replace('"', '""') + '"'
                if not db.execute(
                    f"SELECT 1 FROM {table} WHERE {table} MATCH ? AND rowid=?", (match, row)
                ).fetchone():
                    raise ValueError(f"{table} cannot retrieve source row {row}")
                break
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Cannot query {table}") from exc
