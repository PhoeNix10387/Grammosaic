"""Bounded discovery cache for a checked catalogue. Never cache file availability."""

import json
import sqlite3
from contextlib import closing
from functools import lru_cache

from research_literature.catalog.bibliography import doi
from research_literature.catalog.concordance import Concordance
from research_literature.reading.validation import catalog_signature

_FIELDS = (
    "title",
    "authors",
    "editors",
    "year",
    "doi",
    "venue",
    "publisher",
    "isbn",
    "issn",
    "citation",
    "source_abstract",
    "abstract",
    "author_keywords",
    "bibliographic_url",
    "url",
)


def _values(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for part in value:
            yield from _values(part)
    elif value is not None:
        yield str(value).casefold()


@lru_cache(maxsize=2)
def _bibliography(path, signature):
    """Fold bibliographic values once per revision, excluding internal review notes."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        values = {}
        for work, payload in db.execute("SELECT work_id,payload FROM works"):
            metadata = json.loads(payload)
            identifier = doi(metadata.get("doi") or metadata.get("bibliographic_url"))
            values[work] = identifier, tuple(
                (field, text) for field in _FIELDS for text in _values(metadata.get(field))
            )
    if catalog_signature(path) != signature:
        raise ValueError("Catalogue changed during metadata lookup")
    return values


@lru_cache(maxsize=32)
def catalogue_keys(path, signature, query, scope, parameters, prefer_p1):
    """Resolve and order keys before paging. Only chapter matches need extra locators."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        # A DOI in an abstract, a longer identifier or a chapter title is not
        # the identity of the work. Keep every independently catalogued match.
        identifier = doi(query)
        matches = {} if identifier else Concordance(db).catalogue_matches(query)
        term = query.casefold()
        values = _bibliography(path, signature) if term else {}

        def matched_by(work, document):
            fields = ["chapter"] if document in matches else []
            if not term:
                return fields
            assigned, texts = values[work]
            if identifier:
                return ["doi"] if identifier == assigned else []
            return fields + list(dict.fromkeys(key for key, text in texts if term in text))

        rows, fields = [], {}
        for work, document, priority in db.execute(
            "SELECT w.work_id,s.selected_document_id,c.priority FROM works w "
            "LEFT JOIN work_classifications c USING(work_id) "
            "LEFT JOIN work_selections s USING(work_id) "
            f"WHERE {scope} ORDER BY w.work_id",
            parameters,
        ):
            found = matched_by(work, document)
            if term and not found:
                continue
            if found:
                fields[work] = tuple(found)
            rows.append((work, document in matches, priority == "P1"))
    if catalog_signature(path) != signature:
        raise ValueError("Catalogue changed during query")
    if prefer_p1:
        rows.sort(key=lambda row: (not row[1], not row[2]))
    return tuple(row[0] for row in rows), matches, fields
