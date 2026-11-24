"""Deterministic, complete Markdown readings of published WALS chapters."""

from __future__ import annotations

import html
import os
import re
import sqlite3
from pathlib import Path

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

CONVERSION = (
    "markdownify 1.x, ATX headings, source tables/lists/links retained; "
    "inline images replaced in place by original-image or source-HTML links; "
    "__values_ID__ expanded from codes and language observations in this snapshot."
)
COLUMNS = {
    "chapter_id": "string",
    "media_id": "string",
    "source_path": "string",
    "source_format": "string",
    "text_format": "string",
    "text": "string",
    "conversion": "string",
}


def _values(connection: sqlite3.Connection, variable_id: str) -> str:
    variable = connection.execute(
        "SELECT name FROM variables WHERE variable_id=?", (variable_id,)
    ).fetchone()
    if variable is None:
        raise ValueError(f"Unknown chapter value placeholder: {variable_id}")
    rows = connection.execute(
        "SELECT c.code_id, c.number, c.name, c.description, COUNT(o.observation_id) "
        "FROM codes c LEFT JOIN observations o ON o.code_id=c.code_id "
        "AND o.language_id IN (SELECT language_id FROM languages WHERE record_kind='language') "
        "WHERE c.variable_id=? GROUP BY c.code_id ORDER BY c._source_row",
        (variable_id,),
    ).fetchall()
    headings = ("Code ID", "Number", "Name", "Description", "Observation count")

    def cell(value):
        return html.escape(str(value if value is not None else ""))

    return (
        "<table><caption>Source data expansion: "
        + cell(variable_id)
        + " — "
        + cell(variable[0])
        + "; codes.csv and values.csv in this prepared snapshot; counts of recorded "
        "observations for WALS language objects (not classification nodes).</caption><thead><tr>"
        + "".join("<th>" + h + "</th>" for h in headings)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join("<td>" + cell(v) + "</td>" for v in row) + "</tr>"
            for row in rows
        )
        + "</tbody></table>"
    )


def readable_text(
    connection: sqlite3.Connection, text: str, source_format: str, source_path: str
) -> str:
    """Retain all chapter prose; replace publication placeholders without inference."""
    if source_format == "markdown":

        def expand(match):
            return MarkdownConverter(heading_style="ATX").convert(
                _values(connection, match[1])
            )

        return re.sub(r"__values_([A-Za-z0-9]+)__", expand, text).strip() + "\n"
    text = re.sub(r"<\?xml[^>]*\?>", "", text)
    soup = BeautifulSoup(text, "html.parser")
    # The upstream placeholders sit directly inside otherwise empty table shells.
    # Replace their shells rather than nesting a generated table inside a table.
    for node in list(soup.find_all(string=re.compile(r"__values_"))):
        matches = list(re.finditer(r"__values_([A-Za-z0-9]+)__", str(node)))
        if not matches:
            continue
        expanded = re.sub(
            r"__values_([A-Za-z0-9]+)__", lambda m: _values(connection, m[1]), str(node)
        )
        fragment = BeautifulSoup(expanded, "html.parser")
        parent = node.parent
        if parent.name == "table" and len(matches) == 1:
            caption = parent.find("caption")
            if caption:
                fragment.insert(0, caption.extract())
            parent.replace_with(fragment)
        else:
            node.replace_with(fragment)
    for image_number, image in enumerate(soup.find_all("img"), 1):
        label = image.get("alt") or image.get("title") or f"Image {image_number}"
        uri = image.get("src", "")
        if uri.startswith("data:"):
            ancestor = image.find_parent("a", href=True)
            uri = ancestor["href"] if ancestor else source_path
            label += " (image in original HTML)"
        image.replace_with(
            BeautifulSoup(
                '<a href="'
                + html.escape(uri, quote=True)
                + '">['
                + html.escape(label)
                + "]</a>",
                "html.parser",
            )
        )
    result = (
        MarkdownConverter(
            heading_style="ATX",
            bullets="-",
            table_infer_header=True,
            keep_inline_images_in=[],
            escape_underscores=False,
        )
        .convert(str(soup))
        .strip()
        + "\n"
    )
    if re.search(r"__values_[A-Za-z0-9]+__", result):
        raise ValueError(f"Unexpanded source placeholder in {source_path}")
    return result


def add_chapter_texts(
    connection: sqlite3.Connection, table_info: dict, output: Path
) -> int:
    definitions = ", ".join(f'"{name}" TEXT NOT NULL' for name in COLUMNS)
    connection.execute(
        f"CREATE TABLE chapter_texts ({definitions}, _source_row INTEGER NOT NULL, PRIMARY KEY(chapter_id))"
    )
    chapters = connection.execute(
        "SELECT chapter_id FROM chapters ORDER BY _source_row"
    ).fetchall()
    for number, (chapter_id,) in enumerate(chapters, 1):
        media = connection.execute(
            "SELECT media_id, local_path, read_format FROM media WHERE chapter_id=? "
            "AND read_format IN ('html','markdown') ORDER BY _source_row",
            (chapter_id,),
        ).fetchall()
        if len(media) != 1:
            raise ValueError(
                f"Chapter {chapter_id!r}: expected one local HTML/Markdown body, found {len(media)}"
            )
        media_id, path, source_format = media[0]
        body = Path(os.path.abspath(output / path)).read_text(encoding="utf-8-sig")
        text = readable_text(connection, body, source_format, path)
        connection.execute(
            "INSERT INTO chapter_texts VALUES (?,?,?,?,?,?,?,?)",
            (
                chapter_id,
                media_id,
                path,
                source_format,
                "markdown",
                text,
                CONVERSION,
                number,
            ),
        )
    table_info["chapter_texts"] = {
        "source_table": None,
        "columns": {
            name: {"name": name, "datatype": kind, "derived": True}
            for name, kind in COLUMNS.items()
        },
        "primary_key": "chapter_id",
        "source_metadata": {},
        "schema_metadata": {},
    }
    return len(chapters)
