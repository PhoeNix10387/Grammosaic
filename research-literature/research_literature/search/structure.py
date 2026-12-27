"""Independent publication fields and exact source addresses."""

from __future__ import annotations

import json
import re
import unicodedata


def normalized(value):
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def heading_key(value):
    return normalized(re.sub(r"^\s*\d+(?:\.\d+)*\.?\s+", "", value))


def source_address(query):
    """Only standalone addresses select a locator. A longer question stays an open search."""
    value = unicodedata.normalize("NFKC", query).strip()
    url = re.fullmatch(
        r"https?://(?:www\.)?wals\.info/(feature|chapter)/([0-9a-z]+)/?(?:#[^\s]*)?",
        value,
        re.I | re.ASCII,
    )
    if url:
        # Map viewport/section fragments do not establish a narrower source location.
        if url[1].lower() == "chapter" and re.fullmatch(r"s?[0-9]+", url[2], re.I):
            return "chapter", "wals", url[2].lower()
        if url[1].lower() == "feature" and re.fullmatch(r"[0-9]+[a-z]", url[2], re.I):
            return "measurement", "wals", url[2].upper()
        return None
    match = re.fullmatch(
        r"(?:(?P<db>[\w-]+)[\s:/.-]+)?(?:(?:variable|map|feature|图)[\s:.-]*)?(?P<id>\d+[a-z])",
        value,
        re.I,
    )
    if match:
        db = (match["db"] or "").lower()
        return (
            "measurement",
            None if db in {"", "map", "feature", "variable", "图"} else db,
            match["id"].upper(),
        )
    chapter = re.fullmatch(
        r"(wals|[\w-]+?)[\s:/.-]*(?:(?:ch(?:apter)?\.?[\s:.-]+|第\s*)(s?\d+)\s*章?|(s?\d+)\s*章)",
        value,
        re.I,
    )
    if chapter:
        return ("chapter", chapter[1].lower(), (chapter[2] or chapter[3]).lower())
    return None


def field_matches(db, query, *, work_ids=None, chapter_id=None, limit=20):
    """Retrieve fields separately from paragraphs. Counts on a work never amplify its title."""
    if not (key := normalized(query)) or limit <= 0:
        return []
    clauses, args = [], []
    if work_ids is not None:
        clauses.append("s.work_id IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(work_ids))
    if chapter_id is not None:
        clauses.append("s.chapter_id=?")
        args.append(str(chapter_id))
    scope = " AND ".join(["1", *clauses])
    cols = "s.work_id,s.document_id,s.chapter_id,s.unit_id,s.field,s.label"

    def pack(rows, exact):
        return [
            dict(
                work_id=w, document_id=d, chapter_id=c, unit_id=u, field=f, label=label, exact=exact
            )
            for w, d, c, u, f, label in rows
        ]

    exact_rows = db.execute(
        f"SELECT {cols} FROM structures s WHERE s.normal=? AND {scope} "
        "ORDER BY s.weight DESC, s.rowid LIMIT ?",
        (key, *args, limit),
    )
    exact = pack(exact_rows, True)
    if len(exact) >= limit:
        return exact
    # An intersection keeps high-frequency individual title words from displacing prose.
    # unicode61 treats an uninterrupted Han phrase as one token. Keep its exact
    # substring within the field, intersecting it with all other query terms.
    tokens = dict.fromkeys(key.split())
    han = [term for term in tokens if re.search(r"[㐀-鿿]", term)]
    match = " AND ".join(f'"{term}"' for term in tokens if term not in han)
    join = "JOIN fts_fields ON s.rowid=fts_fields.rowid" if match else ""
    where = "fts_fields MATCH ? AND " if match else ""
    order = "bm25(fts_fields)," if match else ""
    rows = db.execute(
        f"SELECT {cols} FROM structures s {join} "
        f"WHERE {where}s.normal<>? AND {scope} "
        + "AND instr(s.normal, ?) > 0 " * len(han)
        + f"ORDER BY {order}s.weight DESC,s.rowid LIMIT ?",
        (*([match] if match else []), key, *args, *han, limit - len(exact)),
    )
    return exact + pack(rows, False)
