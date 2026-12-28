"""Build and query a local text layer index for an uploaded PDF."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import unicodedata
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import pymupdf

from grammosaic.research.pdf_layout import visible_text_gap

_SCHEMA = """
CREATE TABLE page (
    page INTEGER PRIMARY KEY,
    label TEXT,
    passage_count INTEGER NOT NULL,
    visual_gap INTEGER NOT NULL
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

# Page diagnostics are optional. Only the source wording and location bind an anchor.
_ANCHOR_COLUMNS = """
    passage_id, passage.page, page.label AS page_label, block,
    x0, y0, x1, y1, text
"""
_PASSAGE_COLUMNS = "passage_id, page.*, block, x0, y0, x1, y1, text"


def _search_text(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.casefold().split()))


def text_blocks(page):
    """Keep the same text-layer bounds for indexing and single-page previews."""
    return [
        (*bounds, text.strip())
        for *bounds, text, _, kind in page.get_text(
            "blocks",
            flags=pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_IMAGES,
            sort=True,
        )
        if kind == 0 and text.strip()
    ]


def build_index(
    pdf_path: str | Path, index_path: str | Path, *, expected_anchors=None, readings=()
) -> dict:
    """Extract embedded text and atomically publish the complete SQLite index."""
    destination = Path(index_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=destination.parent, prefix=".upload-text-")
    os.close(fd)
    try:
        with pymupdf.open(pdf_path) as pdf, closing(sqlite3.connect(temporary)) as db:
            if not pdf.is_pdf or pdf.needs_pass:
                raise ValueError("A PDF that opens without a password is required")
            db.row_factory = sqlite3.Row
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
                    blocks = text_blocks(pdf_page)
                    db.execute(
                        "INSERT INTO page VALUES (?, ?, ?, ?)",
                        (
                            page_number,
                            pdf_page.get_label() or None,
                            len(blocks),
                            visible_text_gap(pdf_page, blocks),
                        ),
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
            if expected_anchors is not None or readings:
                digest = _anchors(db, readings)
                if expected_anchors is not None and digest != expected_anchors:
                    raise ValueError("Recovered PDF passage anchors have changed")
        os.replace(temporary, destination)
        return summary
    finally:
        Path(temporary).unlink(missing_ok=True)


def _page_item(row: sqlite3.Row) -> dict:
    item = dict(row)
    if item.pop("visual_gap", False):
        item["visual_gap"] = True
    return item


def _pages(db: sqlite3.Connection) -> list[dict]:
    return [_page_item(row) for row in db.execute("SELECT * FROM page ORDER BY page")]


def _coverage(pages: list[dict]) -> dict:
    return {
        "page_count": len(pages),
        "passage_count": sum(row["passage_count"] for row in pages),
        "missing_pages": [row["page"] for row in pages if not row["passage_count"]],
    }


def _summary(db: sqlite3.Connection) -> dict:
    pages = _pages(db)
    gaps = [row["page"] for row in pages if row.get("visual_gap")]
    return {
        **_coverage(pages),
        "bookmark_count": db.execute("SELECT count(*) FROM bookmark").fetchone()[0],
        **({"visual_gap_pages": gaps} if gaps else {}),
    }


def _reader(index_path: str | Path) -> sqlite3.Connection:
    uri = Path(index_path).resolve().as_uri()
    # Publication always replaces a closed, standalone file.
    db = sqlite3.connect(f"{uri}?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    return db


def reading_digest(passage_id, page, text):
    return hashlib.sha256(json.dumps([passage_id, page, text]).encode()).hexdigest()


def _anchors(db, readings=()):
    """Bind each reusable position to its exact wording and PDF coordinates."""
    digest = hashlib.sha256()
    pages = dict(db.execute("SELECT page, passage_count FROM page ORDER BY page"))
    if not pages or list(pages) != list(range(1, len(pages) + 1)):
        raise ValueError("Invalid PDF page sequence")
    counts = dict.fromkeys(pages, 0)
    missing = set(readings)
    rows = db.execute(
        f"SELECT {_ANCHOR_COLUMNS}, search_text FROM passage JOIN page USING(page) "
        "ORDER BY passage.page, block"
    )
    for row in rows:
        identity, page, _, block, *bounds, text, search_text = row
        counts[page] += 1
        if (
            block != counts[page]
            or identity != f"p{page}-b{block}"
            or not isinstance(text, str)
            or not text.strip()
            or _search_text(text) != search_text
        ):
            raise ValueError("Invalid PDF passage")
        digest.update(json.dumps(row[:-1], ensure_ascii=False, allow_nan=False).encode())
        if missing:
            missing.discard(reading_digest(identity, page, text))
    if missing:
        raise ValueError("Recovered PDF passages differ from saved readings")
    if counts != pages or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Incomplete PDF passage coverage")
    return digest.hexdigest()


def checked_state(index_path: Path) -> dict:
    """Run the full check once per immutable file version, including after replacement."""
    stat = index_path.stat()
    return _checked_state(
        index_path.resolve(), stat.st_dev, stat.st_ino, stat.st_size, stat.st_ctime_ns
    )


@lru_cache(maxsize=256)
def _checked_state(path, *version):
    with closing(_reader(path)) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Corrupt PDF text index")
        summary = _summary(db)
        anchors = _anchors(db)
        # Include the real bookmark, direct reading and substring search paths.
        db.execute("SELECT level, title, page FROM bookmark ORDER BY position").fetchall()
        first = db.execute("SELECT passage_id, text FROM passage ORDER BY page, block").fetchone()
        if first:
            matches = _matching_passages(db, _search_text(first["text"])[:40], 0, 1)
            if not matches or matches[0] != passage(path, first["passage_id"]):
                raise ValueError("Unreadable PDF passage")
        return {
            "status": "ready" if first else "no_text",
            **summary,
            "anchors_sha256": anchors,
        }


def contents(index_path: str | Path) -> dict:
    """Return PDF bookmarks and physical-page coverage."""
    with closing(_reader(index_path)) as db:
        pages = _pages(db)
        bookmarks = [
            dict(row)
            for row in db.execute("SELECT level, title, page FROM bookmark ORDER BY position")
        ]
        return {
            **_coverage(pages),
            "bookmark_count": len(bookmarks),
            "bookmarks": bookmarks,
            "pages": pages,
        }


def _passage_item(row: sqlite3.Row) -> dict:
    item = _page_item(row)
    item["page_label"] = item.pop("label")
    item.pop("passage_count")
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
