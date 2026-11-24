"""Build and query a local text layer index for an uploaded PDF."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unicodedata
from contextlib import closing
from pathlib import Path

import pymupdf

_SCHEMA = """
CREATE TABLE page (
    page INTEGER PRIMARY KEY,
    label TEXT,
    passage_count INTEGER NOT NULL
);
CREATE TABLE bookmark (
    position INTEGER PRIMARY KEY,
    level INTEGER NOT NULL,
    title TEXT NOT NULL,
    page INTEGER
);
CREATE TABLE passage (
    passage_id TEXT PRIMARY KEY,
    page INTEGER NOT NULL REFERENCES page(page),
    block INTEGER NOT NULL,
    x0 REAL NOT NULL,
    y0 REAL NOT NULL,
    x1 REAL NOT NULL,
    y1 REAL NOT NULL,
    text TEXT NOT NULL,
    search_text TEXT NOT NULL,
    UNIQUE (page, block)
);
"""

_PASSAGE_COLUMNS = """
    passage_id, passage.page, page.label AS page_label, block,
    x0, y0, x1, y1, text
"""


def _search_text(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.casefold().split()))


def build_index(pdf_path: str | Path, index_path: str | Path) -> dict:
    """Extract embedded text and atomically publish the complete SQLite index."""
    destination = Path(index_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=destination.parent, prefix=".upload-text-")
    os.close(fd)
    try:
        with pymupdf.open(pdf_path) as pdf, closing(sqlite3.connect(temporary)) as db:
            if not pdf.is_pdf or pdf.needs_pass:
                raise ValueError("A PDF that opens without a password is required")
            db.executescript(_SCHEMA)
            with db:
                db.executemany(
                    "INSERT INTO bookmark VALUES (?, ?, ?, ?)",
                    (
                        (position, level, title, page if 1 <= page <= pdf.page_count else None)
                        for position, (level, title, page) in enumerate(pdf.get_toc())
                    ),
                )
                for page_number, pdf_page in enumerate(pdf, start=1):
                    blocks = [
                        (*bounds, text.strip())
                        for *bounds, text, _, kind in pdf_page.get_text(
                            "blocks",
                            flags=pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_IMAGES,
                            sort=True,
                        )
                        if kind == 0 and text.strip()
                    ]
                    db.execute(
                        "INSERT INTO page VALUES (?, ?, ?)",
                        (page_number, pdf_page.get_label() or None, len(blocks)),
                    )
                    db.executemany(
                        "INSERT INTO passage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            (
                                f"p{page_number}-b{block}",
                                page_number,
                                block,
                                *bounds,
                                text,
                                _search_text(text),
                            )
                            for block, (*bounds, text) in enumerate(blocks, start=1)
                        ),
                    )
            summary = _summary(db)
        os.replace(temporary, destination)
        return summary
    finally:
        Path(temporary).unlink(missing_ok=True)


def _summary(db: sqlite3.Connection) -> dict:
    page_count, passage_count = db.execute(
        "SELECT count(*), coalesce(sum(passage_count), 0) FROM page"
    ).fetchone()
    return {
        "page_count": page_count,
        "passage_count": passage_count,
        "bookmark_count": db.execute("SELECT count(*) FROM bookmark").fetchone()[0],
        "missing_pages": [
            row[0]
            for row in db.execute("SELECT page FROM page WHERE passage_count = 0 ORDER BY page")
        ],
    }


def _reader(index_path: str | Path) -> sqlite3.Connection:
    uri = Path(index_path).resolve().as_uri()
    db = sqlite3.connect(f"{uri}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def contents(index_path: str | Path) -> dict:
    """Return PDF bookmarks and physical-page coverage."""
    with closing(_reader(index_path)) as db:
        return {
            **_summary(db),
            "bookmarks": [
                dict(row)
                for row in db.execute("SELECT level, title, page FROM bookmark ORDER BY position")
            ],
            "pages": [dict(row) for row in db.execute("SELECT * FROM page ORDER BY page")],
        }


def _passage_item(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["bbox"] = [item.pop(key) for key in ("x0", "y0", "x1", "y1")]
    return item


def search(index_path: str | Path, query: str, limit: int = 20) -> list[dict]:
    """Find literal Unicode substrings within blocks, in physical reading order."""
    needle = _search_text(query)
    if not needle or limit <= 0:
        return []
    with closing(_reader(index_path)) as db:
        return _matching_passages(db, needle, 0, limit)


def _matching_passages(db: sqlite3.Connection, needle: str, offset: int, limit: int) -> list[dict]:
    rows = db.execute(
        f"""
        SELECT {_PASSAGE_COLUMNS}
        FROM passage JOIN page USING (page)
        WHERE instr(search_text, ?) > 0
        ORDER BY passage.page, block
        LIMIT ? OFFSET ?
        """,
        (needle, limit, offset),
    )
    return [_passage_item(row) for row in rows]


def search_page(index_path: str | Path, query: str, offset: int = 0, limit: int = 20) -> dict:
    """Return a page of literal matches and the total number of matching blocks."""
    if offset < 0 or limit < 0:
        raise ValueError("Search offset and limit must be nonnegative")
    needle = _search_text(query)
    items = []
    total = 0
    if needle:
        with closing(_reader(index_path)) as db:
            total = db.execute(
                "SELECT count(*) FROM passage WHERE instr(search_text, ?) > 0", (needle,)
            ).fetchone()[0]
            if limit and offset < total:
                items = _matching_passages(db, needle, offset, limit)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


def passage(index_path: str | Path, passage_id: str) -> dict | None:
    """Resolve an anchor to source text and a bounding box in unrotated PDF page coordinates."""
    with closing(_reader(index_path)) as db:
        row = db.execute(
            f"SELECT {_PASSAGE_COLUMNS} FROM passage JOIN page USING (page) WHERE passage_id = ?",
            (passage_id,),
        ).fetchone()
        return _passage_item(row) if row else None
