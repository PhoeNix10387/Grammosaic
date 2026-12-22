"""Explicitly build source-bound discovery locators without changing prepared data."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from pathlib import Path

from ..access import open_database
from ..discovery import VERSION, fingerprint, logical_id
from ..source_catalog import MEASUREMENT_SOURCES


def sections(text):
    """Partition exact source reading at Markdown headings outside fenced code."""
    boundaries = [(0, [])]
    stack = []
    offset = 0
    fence = None
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            value = marker.group(1)
            if fence is None:
                fence = value
            elif (
                value[0] == fence[0]
                and len(value) >= len(fence)
                and not line[marker.end() :].strip()
            ):
                fence = None
            offset += len(line)
            continue
        heading = None
        if fence is None:
            atx = re.match(r"^ {0,3}(#{1,6})(?:[ \t]+|$)(.*?)[\r\n]*$", line)
            if atx:
                heading = (len(atx.group(1)), atx.group(2).strip())
            elif (
                index + 1 < len(lines)
                and line.strip()
                and re.match(r"^ {0,3}(=+|-+)[ \t]*[\r\n]*$", lines[index + 1])
            ):
                heading = (
                    1 if lines[index + 1].lstrip().startswith("=") else 2,
                    line.strip(),
                )
        if heading:
            level, title = heading
            stack = [(n, label) for n, label in stack if n < level] + [(level, title)]
            path = [label for _, label in stack]
            if offset == 0:
                boundaries[0] = (0, path)
            elif boundaries[-1][0] != offset:
                boundaries.append((offset, path))
        offset += len(line)
    return [
        (start, boundaries[i + 1][0] if i + 1 < len(boundaries) else len(text), path)
        for i, (start, path) in enumerate(boundaries)
        if start < len(text)
    ]


def section_role(headings, field, text):
    """Use explicit source structure; unmatched prose remains explanation."""
    # A heading with no substantive body identifies the source but defines nothing.
    body = re.sub(r"^ {0,3}#{1,6}[^\n]*(?:\n|$)", "", text).strip()
    if headings and not body:
        return "metadata", {"kind": "heading_only", "heading": headings[-1]}
    captions = re.findall(r"^\*\*Values of Map (\d+[A-Z])\.", text, re.MULTILINE)
    if captions:
        return "coding", {"kind": "values_caption", "variables": captions}
    for heading in reversed(headings):
        label = re.sub(r"^[A-Za-z]*\d+[.]?\s*", "", heading).strip(" *._").casefold()
        role = None
        if re.search(r"\b(references|further reading|bibliography)\b", label):
            role = "references"
        elif re.search(r"\bexamples?\b", label):
            role = "example"
        elif re.search(
            r"\b(procedure|coding|defining.*values|feature values)\b", label
        ) or re.match(r"types? \d", label):
            role = "coding"
        elif label in ("summary", "definition", "definitions") or label.startswith(
            "defining "
        ):
            role = "definition"
        elif re.search(
            r"\b(acknowledgements?|patron|table of contents|related features)\b", label
        ):
            role = "metadata"
        if role:
            return role, {"kind": "heading", "heading": heading}
    if field in ("comment", "source_comment", "changes"):
        return "comment", {"kind": "source_field", "field": field}
    if field == "description" and not headings:
        return "definition", {"kind": "source_field", "field": field}
    return "explanation", {"kind": "unclassified", "field": field}


def section_membership(headings, variables, text):
    """Use explicit map headings or coding table captions, never prose mentions."""
    for heading in reversed(headings):
        match = re.match(
            r"^\s*(?:\*\*)?(?:\d+(?:\.\d+)*\.?\s+)?(?:\*\*)?Map\s+(\d+[A-Z])\s*:",
            heading,
        )
        if match:
            # Some chapters reproduce a second publication's map in full.
            target = match.group(1)
            belongs = target in variables
            return (
                [target] if belongs else [],
                "measurement" if belongs else "other",
                {"kind": "map_heading", "heading": heading},
            )
    captions = list(
        dict.fromkeys(
            re.findall(r"^\*\*Values of Map (\d+[A-Z])\.", text, re.MULTILINE)
        )
    )
    if captions and all(value in variables for value in captions):
        return (
            captions,
            "measurement" if len(captions) == 1 else "group",
            {"kind": "values_caption", "variables": captions},
        )
    return variables, "chapter", {"kind": "chapter_membership"}


def prepare(database, *, root=None, path=None, output=None):
    """Reuse a matching supplement, or explicitly rebuild stale locators atomically."""
    if database not in MEASUREMENT_SOURCES:
        raise ValueError(f"No measurement discovery adapter for {database!r}")
    with open_database(database, root=root, path=path) as source:
        target = (
            Path(output or source.path.with_name("discovery.sqlite"))
            .expanduser()
            .resolve()
        )
        if target == source.path:
            raise ValueError(
                "Discovery output must not overwrite the prepared source database"
            )
        digest = fingerprint(source.path)
        source_meta = source.metadata.get("source", {})
        provenance = source_meta.get("provenance") or {}
        source_version = (
            source_meta.get("snapshot_commit")
            or source_meta.get("version")
            or (provenance.get("version") if isinstance(provenance, dict) else None)
        )
        metadata = {
            "version": VERSION,
            "database": database,
            "source_sha256": digest,
            "source_version": source_version,
            "document_titles": "source chapter names where available",
            "offset_convention": (
                "Unicode character offsets in exact prepared reading; end exclusive"
            ),
        }
        if database == "wals":
            metadata["map_assignment"] = "explicit-heading-or-caption-v2"
        if target.exists():
            try:
                with sqlite3.connect(
                    target.as_uri() + "?mode=ro", uri=True
                ) as existing:
                    old = {
                        k: json.loads(v)
                        for k, v in existing.execute("SELECT key,value FROM metadata")
                    }
                    actual_tables = {
                        r[0]
                        for r in existing.execute(
                            "SELECT name FROM sqlite_master WHERE type='table'"
                        )
                    }
                if not {"metadata", "documents", "sections", "links"} <= actual_tables:
                    raise ValueError("Output exists and is not a discovery supplement")
                if old == metadata:
                    return target
            except (sqlite3.Error, ValueError) as exc:
                raise ValueError(
                    "Refusing to overwrite an existing non-discovery output"
                ) from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(
            prefix=".discovery-", suffix=".sqlite", dir=target.parent
        )
        os.close(handle)
        try:
            with sqlite3.connect(temporary) as conn:
                conn.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE documents(document_id TEXT PRIMARY KEY, source TEXT, title TEXT,
                    text_format TEXT, content_sha256 TEXT,
                    source_locator TEXT, source_version TEXT);
                CREATE TABLE sections(section_id TEXT PRIMARY KEY, document_id TEXT,
                    ordinal INTEGER, heading_path TEXT, start_offset INTEGER, end_offset INTEGER,
                    content_sha256 TEXT, content_role TEXT, role_basis TEXT);
                CREATE TABLE links(variable_id TEXT, measurement_id TEXT, document_id TEXT,
                    section_id TEXT, relation TEXT, scope TEXT, scope_basis TEXT);
                CREATE INDEX links_variable ON links(variable_id);
                CREATE INDEX sections_document ON sections(document_id);
                """)
                conn.executemany(
                    "INSERT INTO metadata VALUES (?,?)",
                    [
                        (k, json.dumps(v, ensure_ascii=False))
                        for k, v in metadata.items()
                    ],
                )
                version = json.dumps(source_version, ensure_ascii=False)

                def document(table, key, value, field, row, relation, variables):
                    text = row.get(field)
                    if not isinstance(text, str) or not text.strip():
                        return
                    doc_id = logical_id(database, "document", table, value, field)
                    loc = {"table": table, "key": key, "value": value, "field": field}
                    loc.update(
                        {
                            k: row[k]
                            for k in (
                                "source_path",
                                "source_format",
                                "media_id",
                                "conversion",
                            )
                            if k in row
                        }
                    )
                    text_format = row.get(
                        "text_format", "markdown" if database == "grambank" else "text"
                    )
                    conn.execute(
                        "INSERT INTO documents VALUES (?,?,?,?,?,?,?)",
                        (
                            doc_id,
                            database,
                            row.get("name") or str(value),
                            text_format,
                            hashlib.sha256(text.encode()).hexdigest(),
                            json.dumps(loc, ensure_ascii=False),
                            version,
                        ),
                    )
                    for ordinal, (start, end, headings) in enumerate(sections(text)):
                        section_id = logical_id(
                            database, "section", table, value, field, ordinal
                        )
                        role, role_basis = section_role(
                            headings, field, text[start:end]
                        )
                        conn.execute(
                            "INSERT INTO sections VALUES (?,?,?,?,?,?,?,?,?)",
                            (
                                section_id,
                                doc_id,
                                ordinal,
                                json.dumps(headings, ensure_ascii=False),
                                start,
                                end,
                                hashlib.sha256(text[start:end].encode()).hexdigest(),
                                role,
                                json.dumps(role_basis, ensure_ascii=False),
                            ),
                        )
                        members, scope, basis = (
                            section_membership(headings, variables, text[start:end])
                            if table == "chapter_texts"
                            else (
                                variables,
                                "measurement",
                                {"kind": "source_variable_field", "field": field},
                            )
                        )
                        for variable in members:
                            conn.execute(
                                "INSERT INTO links VALUES (?,?,?,?,?,?,?)",
                                (
                                    variable,
                                    logical_id(database, "variable", variable),
                                    doc_id,
                                    section_id,
                                    relation,
                                    scope,
                                    json.dumps(basis, ensure_ascii=False),
                                ),
                            )

                variables = list(source.table("variables"))
                for row in variables:
                    for field in (
                        "description",
                        "source_comment",
                        "comment",
                        "changes",
                    ):
                        if field in row:
                            document(
                                "variables",
                                "variable_id",
                                row["variable_id"],
                                field,
                                row,
                                "direct_description"
                                if field == "description"
                                else "source_comment",
                                [row["variable_id"]],
                            )
                if database == "wals":
                    chapter_names = (
                        {
                            row["chapter_id"]: row.get("name")
                            for row in source.table("chapters")
                        }
                        if "chapters" in source._tables
                        else {}
                    )
                    for row in source.table("chapter_texts"):
                        row = {**row, "name": chapter_names.get(row["chapter_id"])}
                        document(
                            "chapter_texts",
                            "chapter_id",
                            row["chapter_id"],
                            "text",
                            row,
                            "shared_context",
                            [
                                v["variable_id"]
                                for v in variables
                                if v.get("chapter_id") == row["chapter_id"]
                            ],
                        )
            if fingerprint(source.path) != digest:
                raise ValueError(
                    "Prepared source changed while building discovery supplement"
                )
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database", required=True, choices=MEASUREMENT_SOURCES
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--root")
    group.add_argument("--path")
    parser.add_argument("--output")
    args = parser.parse_args()
    print(prepare(args.database, root=args.root, path=args.path, output=args.output))


if __name__ == "__main__":
    main()
