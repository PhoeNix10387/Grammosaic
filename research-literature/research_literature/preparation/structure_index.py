"""Compile one record per observed field or object caption, with its actual reading address."""

from __future__ import annotations

import json
import re

from research_literature.catalog.concordance import Concordance
from research_literature.search.structure import heading_key, normalized


def create_structures(db):
    db.executescript("""
    CREATE TABLE structures(
        work_id TEXT NOT NULL,document_id TEXT NOT NULL,chapter_id TEXT,
        unit_id TEXT NOT NULL,field TEXT NOT NULL,label TEXT NOT NULL,
        normal TEXT NOT NULL,weight INTEGER NOT NULL);
    CREATE INDEX field_key ON structures(normal);
    CREATE INDEX document_fields ON structures(document_id);
    CREATE VIRTUAL TABLE fts_fields USING fts5(
        normal, content='structures',content_rowid='rowid',
        tokenize='unicode61 remove_diacritics 2');
    CREATE TABLE passage_chapters(
        ordinal INTEGER PRIMARY KEY REFERENCES passages(ordinal),chapter_id TEXT NOT NULL);
    CREATE INDEX chapter_passages ON passage_chapters(chapter_id);
    """)


def _captions(value):
    if isinstance(value, list):
        for part in value:
            yield from _captions(part)
    elif isinstance(value, dict):
        if str(value.get("type", "")).endswith("_caption"):
            yield " ".join(_text(value.get("content")))
        else:
            yield from _captions(value.get("content"))


def _text(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for part in value:
            yield from _text(part)
    elif isinstance(value, dict):
        yield from _text(value.get("content"))


def _labels(unit):
    kind, text = unit.get("kind"), unit.get("text", "").strip()
    if kind in {"paragraph_title", "doc_title"}:
        yield "section", text, 4
    elif kind in {"image", "table", "code"}:
        captions = list(_captions(unit.get("raw")))
        # In native publications a table can be an example with no caption.
        if (
            not captions
            and unit.get("chapter")
            and text
            and (
                kind == "image"
                or (kind == "table" and "<caption" in str(unit.get("raw")).casefold())
            )
        ):
            captions = [text.splitlines()[0]]
        for caption in captions:
            yield "caption", caption, 3
    if kind in {"table", "code", "text"} and re.match(
        r"^\s*(?:\(\d+[a-z]?\)|Example \d+)\s+", text, re.I
    ):
        yield "example", text.splitlines()[0], 2


def structures(catalog, shard, item):
    """Yield visible fields with stable anchors. Prose stays in its own FTS and dense channels."""
    did, wid = item["document_id"], item["work_id"]
    title, authors, year, venue, doi = catalog.execute(
        "SELECT title,authors,year,venue,doi FROM documents WHERE document_id=?", (did,)
    ).fetchone()
    record = (title, json.loads(authors or "[]"), year, venue, doi)

    def fields(uid, chapter, values):
        seen = set()
        for field, label, weight in values:
            if not label:
                continue
            norm = heading_key(label) if field == "section" else normalized(label)
            if not norm or (field, norm) in seen:
                continue
            seen.add((field, norm))
            yield (wid, did, chapter, uid, field, str(label), norm, weight)

    def metadata(book, author, year, venue=None, doi=None, *, chapter=False):
        authors = (
            ", ".join(str(a) for a in author) if isinstance(author, list) else str(author or "")
        )
        yield "chapter" if chapter else "title", book, 8
        yield "chapter_author" if chapter else "author", authors, 6
        yield "citation", " ".join(str(s) for s in (authors, year, book) if s), 5
        if not chapter:
            yield "venue", venue, 4
            yield "doi", doi, 9
            yield "year", year, 1

    # The first visible source unit locates the work, not a quotation of its metadata.
    first = None
    chapters = set()
    for (raw,) in shard.execute(
        "SELECT payload FROM units WHERE json_extract(payload,'$.kind') IN "
        "('paragraph_title','doc_title','table','image','code','text') ORDER BY rowid"
    ):
        unit = json.loads(raw)
        uid = unit["id"]
        native = unit.get("chapter") or {}
        ch = native.get("id")
        if first is None and unit.get("text"):
            first = uid
            yield from fields(uid, None, metadata(*record))
        if ch is not None and ch not in chapters:
            chapters.add(ch)
            yield from fields(
                uid, ch, metadata(native.get("title"), native.get("authors"), year, chapter=True)
            )
            continue
        yield from fields(uid, ch, _labels(unit))
    if chapters:
        concordance = Concordance(catalog)
        if concordance.available:
            for source, variable in catalog.execute(
                "SELECT source,variable_id FROM publication_measurements "
                "WHERE document_id=? ORDER BY variable_id",
                (did,),
            ):
                link = concordance.measurement(source, variable)
                yield from fields(
                    link["unit_id"],
                    link["chapter_id"],
                    [
                        ("measurement", link["name"], 7),
                        ("identifier", source + " " + variable, 9),
                    ],
                )
