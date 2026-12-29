"""Bind measurements and public reading addresses to the selected library edition."""

import json
import logging
import sqlite3
from typing import Literal

from research_literature.reading.chunks import navigation_kind

from grammosaic.platform.contracts import Model


class PublicationSection(Model):
    title: str
    section_id: str
    scope: Literal["measurement", "group", "chapter"]
    variable_ids: list[str]
    unit_id: str
    offset: int
    end_offset: int


class PublicationLink(Model):
    database: str
    version: str
    variable_id: str
    release: str
    work_id: str
    title: str
    year: str | int | None
    chapter_unit_id: str
    document_id: str
    unit_id: str
    file_sha256: str
    reading_id: str
    chapter: dict
    scope: Literal["measurement", "group", "chapter"]
    kind: Literal["chapter", "section", "table"]
    sections: list[PublicationSection]


def publication_link(service, database, version, variable, *, document_id=None, section_id=None):
    if not (database and version and variable):
        return None
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    root = service.config.literature_root
    if not (root / "current.json").is_file():
        return None
    try:
        with LiteratureKnowledgeBase(root) as library:
            item = library.measurement_source(
                database, variable, version=version, section_id=section_id
            )
    except (OSError, sqlite3.Error, ValueError, KeyError):
        # An installation failure does not prevent reading the independent dataset.
        logging.getLogger(__name__).warning("Publication unavailable for %s:%s", database, variable)
        return None
    if not item or (document_id is not None and item["source_document"] != document_id):
        return None
    return PublicationLink(
        **{k: item[k] for k in PublicationLink.model_fields if k not in {"database", "sections"}},
        database=database,
        sections=[
            PublicationSection(**{k: s[k] for k in PublicationSection.model_fields})
            for s in item["locations"]
            if s["kind"] == "section"
        ],
    )


def linked_reading(service, reading):
    """Only the selected dataset binding can identify an edition, never a similar name."""
    measurement = reading.measurement
    if measurement.research_id or measurement.derivation or len(measurement.bindings) != 1:
        return reading
    source = measurement.bindings[0]
    link = publication_link(
        service, source.source.source, source.source.version, source.selector.get("variable_id")
    )
    return reading.model_copy(update={"publication": link}) if link else reading


def linked_details(service, details, *, document_id, section_id):
    source = details.get("source", {})
    link = publication_link(
        service,
        source.get("database"),
        source.get("version"),
        details.get("variable", {}).get("variable_id"),
        document_id=document_id,
        section_id=section_id,
    )
    return {**details, "publication": link.model_dump(mode="json")} if link else details


def _unique_unit(text, units):
    """Match a complete visible excerpt, including any text spanning adjacent units."""
    from markdown_it import MarkdownIt

    tokens = MarkdownIt().parseInline(text)[0].children
    visible = []
    for token in tokens:
        if token.type in {"softbreak", "hardbreak"}:
            visible.append(" ")
        elif token.type == "text":
            visible.append(token.content)
        elif token.type not in {
            "link_open", "link_close", "em_open", "em_close", "strong_open", "strong_close",
        }:
            return None
    needle = " ".join("".join(visible).split())
    parts = [" ".join(unit["text"].split()) for unit in units]
    if not needle or not all(parts):
        return None
    section = " ".join(parts)
    start = section.find(needle)
    if start < 0 or section.find(needle, start + 1) >= 0:
        return None
    for unit, part in zip(units, parts, strict=True):
        if start < len(part):
            return unit["id"]
        start -= len(part) + 1
    return None


def section_passage(service, details, text):
    """Resolve the saved section first. Its character offsets are not library offsets."""
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    if service is None:
        return None
    try:
        link = PublicationLink.model_validate(details["publication"])
        section_id = details["section"]["section_id"]
        section, = [s for s in link.sections if s.section_id == section_id]
        if section.unit_id != link.unit_id or not 0 <= section.offset < section.end_offset:
            return None
        with LiteratureKnowledgeBase(service.config.literature_root) as library:
            current = library.measurement_source(
                link.database, link.variable_id, version=link.version, section_id=section_id,
            )
            if not current or any(current[key] != getattr(link, key) for key in (
                "release", "work_id", "document_id", "file_sha256", "reading_id",
                "chapter_unit_id", "unit_id", "chapter",
            )):
                return None
            location, = [s for s in current["locations"] if s.get("section_id") == section_id]
            if (location["offset"], location["end_offset"]) != (section.offset, section.end_offset):
                return None
            size = section.end_offset - section.offset
            units = library.contents(link.document_id, offset=section.offset, limit=size)["units"]
            if len(units) != size or units[0]["id"] != section.unit_id:
                return None
            return _unique_unit(text, units)
    except (KeyError, OSError, ValueError, sqlite3.Error):
        # The saved excerpt and its original section remain available independently.
        return None


def source_reference(reader):
    """A public, versioned location also reachable through the source reader."""
    return "source:" + json.dumps(
        {k: reader[k] for k in ("release", "document_id", "identity")}, sort_keys=True
    )


def public_library_reading(reading, *, release=None):
    """Only the installed library's source metadata carries local file locations."""
    source = {k: v for k, v in reading["source"].items() if k not in {"source_path", "pdf_path"}}
    if release is not None:
        source["release"] = release
    return {**reading, "source": source}


def resolve_source(reference, config):
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    value = json.loads(reference.removeprefix("source:"))
    if set(value) != {"release", "document_id", "identity"} or not all(
        isinstance(v, str) and v for v in value.values()
    ):
        raise ValueError("A source reference requires a fixed readable location")
    with LiteratureKnowledgeBase(config.literature_root) as library:
        if not library.accepts_reading(value["release"], value["document_id"]):
            raise ValueError("Source release changed")
        result = library.reading_context(value["document_id"], value["identity"])
        return public_library_reading(result)


def pinned_passage(config, reference):
    """Validate an installed location and project only the passage the reader selected."""
    from grammosaic.errors import ConflictError

    try:
        item = resolve_source(source_reference(reference), config)
        source = item["source"]
        block = item["content"].get("hit", item["content"])
        if source["work_id"] != reference["work_id"] or block["id"] != reference["identity"]:
            raise ValueError("Source mismatch")
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        raise ConflictError("原文位置与当前馆藏不一致，请重新打开原文。") from exc
    fields = ("title", "year", "chapter", "authors", "doi", "doi_conflict")
    result = {
        "work": {key: source[key] for key in fields if source.get(key)},
        "location": {
            key: block[key]
            for key in ("section_path", "page", "pages", "kind", "role")
            if block.get(key)
        },
        "read": {
            "tool": "literature.read",
            "arguments": {
                "document_id": reference["document_id"],
                "identity": block["id"],
                "kind": "units" if block["id"].startswith("unit:") else "chunks",
            },
        },
    }
    if navigation := navigation_kind(block):
        result["location"]["navigation"] = navigation
    if text := block.get("source_text") or block.get("text"):
        result["text"] = text
    if info := source.get("publication"):
        result["publication"] = {
            "database": info["database"],
            "scope": info["scope"],
            "applies_to": info["variable_ids"],
            "chapter_measurements": [row["variable_id"] for row in info["measurements"]],
        }
    return result


def publication_origin(details):
    """A returned directory or variable definition alone is not a reading of its chapter."""
    link = details.get("publication")
    part = details.get("section") or details.get("document") or {}
    if not link or not part.get("text"):
        return None
    section = details.get("section")
    return {
        **{
            k: link[k]
            for k in (
                "release",
                "work_id",
                "title",
                "year",
                "file_sha256",
                "document_id",
                "chapter",
            )
        },
        **({"reading_id": link["reading_id"]} if link.get("reading_id") else {}),
        "identity": link["unit_id"] if section else link["chapter_unit_id"],
        "location_kind": "chapter",
        "source_format": "html",
    }


def native_table(unit):
    """Return simple data tables as text cells. Never render publication HTML in the app DOM."""
    raw = unit.get("raw") or {}
    if unit.get("kind") != "table" or not isinstance(raw, dict) or not raw.get("source_html"):
        return {}
    from bs4 import BeautifulSoup

    table = BeautifulSoup(raw["source_html"], "html.parser").find("table")
    if not table:
        return {}
    projection = {"native_anchor": table["id"]} if table.get("id") else {}
    if table.find(["table", "img"]) or table.select_one("[colspan], [rowspan]"):
        return projection
    rows = table.find_all("tr")
    if len(rows) < 2 or not rows[0].find("th"):
        return projection
    cells = [
        [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
        for row in rows
    ]
    if not cells[0] or any(len(row) != len(cells[0]) for row in cells):
        return projection
    caption = table.find("caption")
    projection["table"] = {
        "caption": caption.get_text(" ", strip=True) if caption else "",
        "columns": cells[0],
        "rows": cells[1:],
    }
    return projection


def publication_preview(selected):
    """Render only the selected passage(s), never the surrounding receipt or other hits."""
    if not isinstance(selected, dict):
        return []
    content = selected.get("context") or selected.get("content") or selected
    if not isinstance(content, dict):
        content = selected
    units = content.get("units") or [content.get("hit") or content]
    items = []
    for unit in units:
        if not isinstance(unit, dict):
            continue
        if table := native_table(unit).get("table"):
            items.append({"table": table})
        elif (text := unit.get("source_text") or unit.get("text")) and isinstance(text, str):
            items.append({"text": text})
    return items
