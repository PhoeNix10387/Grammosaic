"""Source-backed reading entries; no inferred summaries or reconstructed hierarchy."""

import copy
import json
import sqlite3
from functools import lru_cache
from pathlib import Path

from research_literature.reading.validation import file_signature


@lru_cache(maxsize=32)
def _entries(signature):
    path = Path(signature[0])
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        total = db.execute("SELECT count(*) FROM units").fetchone()[0]
        # A first explicit overview scans metadata in an existing shard. Subsequent
        # pages reuse only these small entries, never decoded full-document text.
        rows = db.execute("""
            WITH positions AS (
                SELECT id,payload,row_number() OVER (ORDER BY rowid)-1 AS position
                FROM units
            )
            SELECT id,position,CASE WHEN json_type(payload,'$.chapter') = 'object'
                   THEN NULL ELSE json_extract(payload,'$.text') END,
                   json_extract(payload,'$.page'),json_extract(payload,'$.raw.level'),
                   json_extract(payload,'$.section_evidence'),
                   json_extract(payload,'$.chapter')
            FROM positions
            WHERE json_extract(payload,'$.kind') IN ('doc_title','paragraph_title')
               OR json_type(payload,'$.chapter') = 'object'
            ORDER BY position
        """).fetchall()
    headings, chapters, seen = [], [], set()
    for identity, offset, title, page, level, evidence, native in rows:
        if native:
            chapter = json.loads(native)
            key = chapter["anchor"]
            if key not in seen:
                seen.add(key)
                chapters.append(
                    {
                        "unit_id": identity,
                        "offset": offset,
                        "title": chapter["title"],
                        "page": page,
                        "chapter": chapter,
                    }
                )
        else:
            headings.append(
                {
                    "unit_id": identity,
                    "offset": offset,
                    "title": title,
                    "page": page,
                    "level": level,
                    "section_evidence": evidence,
                }
            )
    if file_signature(path) != signature:
        raise ValueError("Literature source changed while reading its overview")
    if chapters:
        return total, "chapters", chapters
    return total, "source_headings" if headings else "unavailable", headings


def overview(path, *, offset=0, limit=40):
    """Page through observed titles or native chapters with source-unit offsets."""
    if not isinstance(offset, int) or offset < 0 or not isinstance(limit, int) or limit <= 0:
        raise ValueError("Overview requires a non-negative offset and positive limit")
    units, structure, entries = _entries(file_signature(path))
    return {
        "view": "overview",
        "structure": structure,
        "total_units": units,
        "total": len(entries),
        "offset": offset,
        "entries": copy.deepcopy(entries[offset : offset + limit]),
        "next_offset": offset + limit if offset + limit < len(entries) else None,
    }
