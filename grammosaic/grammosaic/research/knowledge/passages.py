"""Resolve saved passage positions without widening them to a reader or its neighbours."""

import hashlib
import re

from grammosaic.research.evidence_readings import (
    citation_location,
    narrow_passage,
    passage_location,
    public_document_reading,
)
from grammosaic.research.library_readings import library_reading, library_receipt
from grammosaic.research.passages import split_span


def _reader_position(saved, pointer, source, origin):
    base, span = split_span(pointer)
    if pointer in {"/data", "/data/value", "/data/value/content"}:
        return origin
    source_path = origin.partition("#")[2]
    body = saved["data"]["value"].get("content") or {}
    if source["tool"] == "web.fetch":
        hit = re.fullmatch(r"/data/value/content/passages/(0|[1-9]\d*)", base)
        if not hit:
            return None
        index = int(hit[1])
        if source_path in {"", "/data/value", "/data/value/passages"}:
            origin = source["result_ref"] + f"#/data/value/passages/{index}"
        elif index != 0:
            raise ValueError("A single selected passage cannot denote a second block")
        return narrow_passage(source, origin, body["passages"][index], span)
    if base in {"/data/value/content/text", "/data/value/content/source_text"}:
        # A single literal reread of an already sliced library unit.
        path, _ = split_span(source_path)
        if path.endswith(("/text", "/source_text")):
            return narrow_passage(source, origin, body[base.rsplit("/", 1)[1]], span)
    return None


def original_passage(saved, reference, lookup):
    """Recover one *issued* original reference. Leave a multi-hit page as a page."""
    saved, reference = passage_location(saved, lookup, reference)
    if saved["tool"] == "literature.read" and (saved.get("input") or {}).get("source_ref"):
        source, origin = citation_location(saved, lookup, saved["result_ref"] + "#/data/value")
        position = _reader_position(saved, reference.partition("#")[2], source, origin)
        if position:
            return source, position
    return saved, reference


def web_passage(saved, pointer):
    """Retain the source identity and coordinates, never a private query string or the page."""
    if not pointer.startswith("/data/value/passages/"):
        return None, []
    selection = public_document_reading(saved, pointer)
    if not selection or selection["reading"]["scope"] not in {"page_read", "abstract_only"}:
        return None, []
    location = selection["reading"].get("location") or {}
    index = location.get("passage_index")
    words = selection["content"].get("passages") or []
    if index is None or len(words) != 1:
        return None, []
    page = saved["data"]["value"]
    block = page["passages"][index]
    address = {
        "type": "web",
        "source": selection["source"]["source_id"],
        "passage_index": index,
        "text_sha256": hashlib.sha256(block.encode()).hexdigest(),
    }
    if digest := page.get("sha256"):
        address["sha256"] = digest
    if location.get("page"):
        address["page"] = location["page"]
    return address, words


def library_words(saved, pointer):
    """Only a selected text unit or primary hit supplies words for a quotation."""
    if not library_receipt(saved):
        if saved["tool"] == "literature.read" and saved["data"]["value"]["source"]["kind"] == "web":
            # Selected web text has already resolved to web.fetch. This is reader metadata.
            return []
        return None
    selected = library_reading(saved, pointer)
    if not selected or selected["reading"]["scope"] in {
        "citation_only",
        "catalogue",
        "selected_source_units",
    }:
        return []
    content = selected.get("content") or {}
    unit = content.get("hit") or content
    return [unit[k] for k in ("text", "source_text") if isinstance(unit.get(k), str)]
