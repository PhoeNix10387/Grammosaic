"""Resolve chapter and passage addresses from receipts without opening a live library."""

import re

from pydantic import Field

from grammosaic.platform.contracts import Model
from grammosaic.research.publication import publication_origin


class SourceReference(Model):
    result_ref: str
    release: str
    work_id: str
    document_id: str
    file_sha256: str
    title: str | None = None
    authors: list = Field(default_factory=list)
    year: str | int | None = None
    doi: str | None = None
    classification: dict = Field(default_factory=dict)
    identity: str | None = None
    page: int | None = None
    chapter: dict | None = None
    section: str | None = None


def selected_publication_text(value, pointer):
    """A section or a chapter must have been returned, not just its bibliographic address."""
    if value.get("tool") != "variables.source" or value.get("status") != "ok":
        return None
    items = value["data"].get("items") or []
    match = re.fullmatch(
        r"/data/items/(0|[1-9][0-9]*)(?:/source_details(?:/(section|document)(?:/text)?)?)?",
        pointer,
    )
    if match and int(match[1]) < len(items):
        item = items[int(match[1])]
    elif len(items) == 1 and pointer in {"", "/data", "/data/items"}:
        item = items[0]
    else:
        return None
    details = item.get("source_details") or {}
    key = "section" if details.get("section") else "document"
    if match and match[2] and match[2] != key:
        return None
    source = publication_origin(details)
    if not source:
        return None
    part = details[key]
    location = {
        "id": source["identity"],
        "chapter": source["chapter"],
        "section_path": part.get("heading_path") or [],
    }
    return {
        "source": source,
        "content": {"text": part["text"]},
        "reading": {"scope": "published_source_text", "location": location},
    }


def located_source(value, reference=None):
    """Project a read or an explicitly selected hit onto its installed original."""
    if value.get("status") != "ok":
        return None
    tool = value["tool"]
    ref = reference or value.get("result_ref") or ""
    pointer = ref.partition("#")[2]
    data = value.get("data") or {}
    if tool == "variables.source":
        selection = selected_publication_text(value, pointer)
        if not selection:
            return None
        source = selection["source"]
        hit = selection["reading"]["location"]
    elif tool in {"literature.keyword", "literature.hybrid"}:
        items = data.get("items") or []
        match = re.match(r"^/data/items/(0|[1-9][0-9]*)(?:/|$)", pointer)
        if not match or int(match[1]) >= len(items):
            return None
        item = items[int(match[1])]
        source = item.get("source") or {}
        hit = (item.get("context") or {}).get("hit") or {}
    elif tool in {"literature.read", "literature.contents", "literature.quote"}:
        entry = data.get("value") or {}
        source = entry.get("source") or {}
        if source.get("kind") in {"web", "upload"}:
            return None
        if tool == "literature.contents":
            units = entry.get("units") or []
            match = re.match(r"^/data/value/units/(0|[1-9][0-9]*)(?:/|$)", pointer)
            if match and int(match[1]) < len(units):
                hit = units[int(match[1])]
            elif (
                source.get("chapter")
                and units
                and pointer in {"", "/data", "/data/value", "/data/value/units"}
            ):
                hit = units[0]
            else:
                return None
        elif tool == "literature.quote":
            hit = {**entry, "id": entry.get("unit_id")}
        else:
            content = entry.get("content") or {}
            hit = content.get("hit", content)
            neighbor = re.match(
                r"^/data/value/content/(adjacent_blocks|related_units)/(\d+)(?:/|$)", pointer
            )
            if neighbor and int(neighbor[2]) < len(content.get(neighbor[1], [])):
                hit = content[neighbor[1]][int(neighbor[2])]
            if not hit.get("id") and (position := (entry.get("reading") or {}).get("location")):
                hit = {**position, "id": position.get("id") or position.get("unit_id")}
    else:
        return None
    if (
        source.get("kind") in {"web", "upload"}
        or not hit.get("id")
        or not source.get("document_id")
    ):
        return None
    release = source.get("release") or (value.get("resource_versions") or {}).get("literature")
    if not release or not source.get("file_sha256") or not source.get("work_id"):
        return None
    chapter = hit.get("chapter") or source.get("chapter")
    heading = (hit.get("section_path") or [None])[-1]
    return SourceReference.model_validate(
        {
            **{key: item for key, item in source.items() if key in SourceReference.model_fields},
            "result_ref": ref,
            "release": release,
            "identity": hit["id"],
            "chapter": chapter,
            "section": heading if chapter and heading != chapter.get("title") else None,
            "page": None if chapter else hit.get("page") or (hit.get("pages") or [None])[0],
        }
    ).model_dump()
