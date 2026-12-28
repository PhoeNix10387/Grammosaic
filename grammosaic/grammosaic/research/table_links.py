"""Recognize nonportable session links without resolving or modifying saved cells."""

import csv
import io
import re

from grammosaic.research.artifact_csv import csv_records
from grammosaic.research.delivery import reply_citations

_SESSION_LINK = re.compile(
    r"[EH][1-9][0-9]*"
    r"(?:#/data(?:/.*)?|\.observations"
    r"|\.(?:row|table|file|group|item|change|card|definition|memory|object|m)[0-9]+"
    r"(?:\.(?:row[0-9]+|text|record|periods|states|candidates|facts|source|observations|languages))?)?"
)
_SIMPLE_LINK = re.compile(r"\[[^\\\[\]\r\n]*\]\(([EH][1-9][^\s()<>\\]*)\)")


def _cell_links(text, locations):
    # A bare E3 could be a language code and a dotted name could be a filename.
    if ("." in text and text in locations) or (
        "#/data" in text and _SESSION_LINK.fullmatch(text)
    ):
        return 1
    if "[" not in text or ("](" not in text and "]:" not in text):
        return 0
    # A plain link per record is common in large crosswalks. Compound Markdown
    # and code examples still need the same renderer as a reply.
    if (plain := _SIMPLE_LINK.fullmatch(text)) and _SESSION_LINK.fullmatch(plain[1]):
        return 1
    return sum(
        1 for href, _ in reply_citations(text)
        if href in locations or _SESSION_LINK.fullmatch(href)
    )


def table_session_links(rows, locations=()):
    """Identify explicit evidence links. Only a live receipt can disambiguate bare aliases."""
    columns = set()
    count = 0
    for row in rows:
        for column, cell in enumerate(row, 1):
            if not isinstance(cell, str):
                continue
            if links := _cell_links(cell.strip(), locations):
                columns.add(column)
                count += links
    return columns, count


def csv_session_link_count(data: bytes) -> int | None:
    """Inspect the bytes already being sealed. A missing hint makes no claim of portability."""
    # Tables often contain entire arrays of source row numbers. Those cells
    # do not need a Markdown parse, even when a different column has links.
    if b"#/data" not in data and b"](" not in data and b"]:" not in data:
        return None
    try:
        with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline="") as stream:
            rows = csv_records(stream)
            next(rows, None)
            _, count = table_session_links(rows)
            return count or None
    except (csv.Error, UnicodeError, RecursionError):
        # Arbitrary script files remain available for download even without a CSV preview.
        return None
