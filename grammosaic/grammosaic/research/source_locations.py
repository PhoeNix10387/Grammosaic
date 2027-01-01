"""Identify web sources and published passages without consulting a live library."""

import hashlib
import re
from urllib.parse import urlsplit

from pydantic import Field
from research_literature.catalog.bibliography import doi

from grammosaic.platform.contracts import Model
from grammosaic.research.library_readings import library_reading, library_receipt
from grammosaic.research.publication import publication_origin


def source_identity(kind, *parts):
    return kind + ":" + hashlib.sha256("\0".join(parts).encode()).hexdigest()


def web_source(url, title):
    """A URL identifies an acquired source. A fragment can select a place inside it."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        address = urlsplit(url)
        if (
            address.scheme not in {"https", "http"}
            or not address.hostname
            or address.username is not None
            or address.password is not None
        ):
            return None
        _ = address.port  # Validate malformed ports before publishing a link.
    except ValueError:
        return None
    return {
        "kind": "web",
        "authors": [],
        "source_id": source_identity("web", url.partition("#")[0]),
        "title": title or url,
        "url": url,
        **({"doi": doi(url)} if doi(url) else {}),
    }


class SourceReference(Model):
    result_ref: str
    release: str
    work_id: str
    document_id: str
    file_sha256: str
    reading_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    representation_sha256: str | None = Field(default=None, exclude_if=lambda v: v is None)
    numbered_prefix: str | None = Field(default=None, exclude_if=lambda v: v is None)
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
    if tool == "variables.source":
        selection = selected_publication_text(value, pointer)
    elif library_receipt(value):
        selection = library_reading(value, pointer)
    else:
        return None
    if not selection:
        return None
    source = selection["source"]
    hit = selection["reading"].get("location") or {}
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
    # A reader may open a multi-page block at its first page. That alone does
    # not locate the selected passage on that particular physical page.
    pages = set(hit.get("pages") or [])
    pages.update(hit[key] for key in ("page", "page_start", "page_end") if hit.get(key))
    return SourceReference.model_validate(
        {
            **{key: item for key, item in source.items() if key in SourceReference.model_fields},
            "result_ref": ref,
            "release": release,
            "identity": hit["id"],
            **{
                key: hit[key] for key in ("numbered_prefix", "representation_sha256")
                if hit.get(key)
            },
            "chapter": chapter,
            "section": heading if chapter and heading != chapter.get("title") else None,
            "page": next(iter(pages)) if not chapter and len(pages) == 1 else None,
        }
    ).model_dump()
