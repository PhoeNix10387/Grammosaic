"""Join measured variables to observed publication anchors during offline installation."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing

from research_literature.reading.identity import sha256
from research_literature.releases import inside, reading_path
from research_literature.search.index import _readonly

_SCHEMA = """
CREATE TABLE IF NOT EXISTS publication_chapters(
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    chapter_id TEXT NOT NULL, source TEXT NOT NULL, version TEXT NOT NULL,
    source_document TEXT NOT NULL, start_offset INTEGER NOT NULL, end_offset INTEGER NOT NULL,
    unit_id TEXT NOT NULL, metadata TEXT NOT NULL, sections TEXT NOT NULL,
    PRIMARY KEY(document_id,chapter_id), UNIQUE(source,version,source_document)
);
CREATE TABLE IF NOT EXISTS publication_measurements(
    source TEXT NOT NULL, variable_id TEXT NOT NULL, measurement_id TEXT NOT NULL,
    name TEXT NOT NULL, document_id TEXT NOT NULL, chapter_id TEXT NOT NULL,
    PRIMARY KEY(source,variable_id),
    FOREIGN KEY(document_id,chapter_id) REFERENCES publication_chapters
);
CREATE INDEX IF NOT EXISTS chapter_measurements
    ON publication_measurements(document_id,chapter_id);
"""


def _label(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def located_sections(record, units, start):
    """Align the full ordered outline. Identical subheadings need their actual occurrence."""
    titles = [
        (offset, unit)
        for offset, unit in enumerate(units[1:], start + 1)
        if unit["kind"] == "paragraph_title"
    ]
    heads = [_label(s["heading_path"][-1]) for s in record["sections"] if s["heading_path"]]
    if heads != [_label(unit["text"]) for _, unit in titles]:
        raise ValueError(f"Chapter outline differs: {record['chapter_id']}")
    titles = iter(titles)
    result = []
    for section in record["sections"]:
        offset, unit = next(titles) if section["heading_path"] else (start, units[0])
        result.append(
            {
                **section,
                "unit_id": unit["id"],
                "section_key": unit["section"],
                "offset": offset,
                "kind": "section",
                "title": unit["text"],
            }
        )
    for i, section in enumerate(result):
        section["end_offset"] = (
            result[i + 1]["offset"] if i + 1 < len(result) else start + len(units)
        )
    # A caption is an exact table locator even if the enclosing discussion compares maps.
    variables = {v["variable_id"] for v in record["measurements"]}
    for offset, unit in enumerate(units, start):
        if unit["kind"] != "table":
            continue
        match = re.match(r"^Values of Map (\d+[A-Z])\.", unit["text"])
        if not match or match[1] not in variables:
            continue
        result.append(
            {
                "scope": "measurement",
                "variable_ids": [match[1]],
                "unit_id": unit["id"],
                "offset": offset,
                "end_offset": offset + 1,
                "basis": "values_caption",
                "kind": "table",
                "title": unit["text"].splitlines()[0],
                "content_role": "coding",
            }
        )
    return sorted(result, key=lambda s: s["offset"])


def bind_publication(root, folder, item, publication):
    """Only join a verified edition; refuse fuzzy chapter, title or filename associations."""
    directory = inside(root, reading_path(item))
    manifest = directory / "manifest.json"
    if sha256(manifest) != item["reading_id"]:
        raise ValueError("Selected reading manifest changed")
    metadata = json.loads(manifest.read_bytes())
    provenance = metadata["source_provenance"]
    source = publication["source"]
    if not publication.get("version") or not publication.get("inputs"):
        raise ValueError("Missing publication version or source identities")
    if provenance["dataset"] != source:
        raise ValueError("Wrong publication source")
    inputs = provenance["inputs"]
    for path, digest in publication["inputs"].items():
        if inputs.get(path) != digest:
            raise ValueError(f"Different publication snapshot: {path}")
    content = directory / "content.sqlite"
    if sha256(content) != item["sqlite_sha256"]:
        raise ValueError("Publication text changed")
    chapters = defaultdict(list)
    starts = {}
    with closing(_readonly(content)) as reader:
        for pos, (raw,) in enumerate(reader.execute("SELECT payload FROM units ORDER BY rowid")):
            unit = json.loads(raw)
            ch = unit["chapter"]["id"]
            starts.setdefault(ch, pos)
            if starts[ch] + len(chapters[ch]) != pos or unit["document_id"] != item["document_id"]:
                raise ValueError("Publication has non-contiguous or unrelated units")
            chapters[ch].append(unit)
    did = item["document_id"]
    with closing(sqlite3.connect(folder / "catalog.sqlite")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(_SCHEMA)
        db.execute("DELETE FROM publication_measurements WHERE document_id=?", (did,))
        db.execute("DELETE FROM publication_chapters WHERE document_id=?", (did,))
        for record in publication["chapters"]:
            ch = record["chapter_id"]
            if inputs.get(record["source_path"]) != record["sha256"] or ch not in chapters:
                raise ValueError(f"Chapter identity differs: {ch}")
            units = chapters.pop(ch)
            first = units[0]
            chapter = {k: v for k, v in first["chapter"].items() if k != "page_idx"}
            if _label(chapter["title"]) != _label(record["title"]):
                raise ValueError(f"Chapter title differs: {ch}")
            sections = located_sections(record, units, starts[ch])
            db.execute(
                "INSERT INTO publication_chapters VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    did,
                    ch,
                    source,
                    publication["version"],
                    record["document_id"],
                    starts[ch],
                    starts[ch] + len(units),
                    first["id"],
                    _encode(chapter),
                    _encode(sections),
                ),
            )
            db.executemany(
                "INSERT INTO publication_measurements VALUES (?,?,?,?,?,?)",
                [
                    (source, var["variable_id"], var["measurement_id"], var["name"], did, ch)
                    for var in record["measurements"]
                ],
            )
        if chapters:
            raise ValueError("Publication has unaccounted chapters")


def verify_bindings(catalog, reader, document_id):
    """Check all published source ranges against the actual reading, without the data project."""
    if not catalog.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_chapters'"
    ).fetchone():
        return 0, 0
    chapters = catalog.execute(
        "SELECT chapter_id,start_offset,end_offset,unit_id,sections FROM publication_chapters "
        "WHERE document_id=? ORDER BY start_offset",
        (document_id,),
    ).fetchall()
    if not chapters:
        return 0, 0
    variables = 0
    units = [
        json.loads(raw) for (raw,) in reader.execute("SELECT payload FROM units ORDER BY rowid")
    ]
    previous = 0
    for chapter_id, start, end, unit_id, raw in chapters:
        ids = {
            r[0]
            for r in catalog.execute(
                "SELECT variable_id FROM publication_measurements "
                "WHERE document_id=? AND chapter_id=?",
                (document_id, chapter_id),
            )
        }
        variables += len(ids)
        if not (previous == start < end <= len(units) and units[start]["id"] == unit_id):
            raise ValueError("Incorrect chapter start or extent")
        if any(u["chapter"]["id"] != chapter_id for u in units[start:end]):
            raise ValueError("Chapter crosses publication boundaries")
        for record in json.loads(raw):
            position = record["offset"]
            members = set(record["variable_ids"])
            if (
                not start <= position < record["end_offset"] <= end
                or units[position]["id"] != record["unit_id"]
                or not members <= ids
                or record["scope"] not in ("measurement", "group", "chapter", "other")
                or record["scope"] == "measurement"
                and len(members) != 1
                or record["scope"] == "group"
                and len(members) < 2
                or record["scope"] in ("chapter", "other")
                and members
            ):
                raise ValueError("Publication section scope or position differs")
        previous = end
    if previous != len(units):
        raise ValueError("Unaccounted publication units")
    return len(chapters), variables
