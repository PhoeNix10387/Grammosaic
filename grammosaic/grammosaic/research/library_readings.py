"""Locate a selected library passage in a frozen receipt, without consulting today's index."""

import re

from research_literature.reading.chunks import navigation_kind, unit_source

from grammosaic.research.passages import SEARCHES, selected_text, span_location, split_span

_ITEM = re.compile(r"/data/items/(0|[1-9][0-9]*)(/.*)?")
_UNIT = re.compile(r"/units/(0|[1-9][0-9]*)(/.*)?")
_NEIGHBOR = re.compile(r"/(adjacent_blocks|related_units|chunks)/(0|[1-9][0-9]*)(/.*)?")
_TEXT = {"/text", "/source_text"}


def library_receipt(artifact):
    tool = artifact.get("tool")
    if tool in SEARCHES or tool in {"literature.contents", "literature.quote"}:
        return True
    if tool == "literature.read":
        entry = (artifact.get("data") or {}).get("value") or {}
        return (entry.get("source") or {}).get("kind") not in {"web", "upload"}
    return False


def _wording(unit):
    return any(isinstance(unit.get(k), str) and unit[k].strip() for k in ("text", "source_text"))


def _location(source, unit):
    position = {
        k: unit[k]
        for k in (
            "unit_id", "anchor", "start", "end", "section_path", "numbered_prefix",
            "representation_sha256", "text_sha256",
        )
        if unit.get(k) is not None
    }
    identity = unit.get("id") or unit.get("unit_id") or unit.get("chunk_id")
    if identity:
        position["id"] = identity
    if chapter := source.get("chapter"):
        position["chapter"] = chapter
    if source.get("location_kind") == "chapter" or source.get("chapter"):
        if path := position.get("section_path"):
            position["section"] = path[-1]
    else:
        position.update(
            {
                k: unit[k]
                for k in ("page", "pages", "page_label", "page_start", "page_end")
                if unit.get(k) is not None
            }
        )
    if info := source.get("publication"):
        position["publication"] = {
            k: info[k] for k in ("database", "version", "scope", "variable_ids") if k in info
        }
    return position


def library_page(entry, *, overview=False):
    """Describe exactly the returned units, including gaps in physical file pages."""
    units = entry.get("units") or []
    source = entry["source"]
    if overview or not units:
        return {**entry, "reading": {"scope": "catalogue"}}
    chapters = {(u.get("chapter") or {}).get("id") for u in units}
    # A page crossing contributions has no single author. Open individual units to cite them.
    body = any(_wording(u) and not navigation_kind(u) for u in units)
    scope = "selected_source_units" if body and len(chapters) == 1 else "citation_only"
    location = {"offset": entry.get("offset", 0), "count": len(units)}
    native = source.get("chapter") or source.get("location_kind") == "chapter"
    if chapters == {None} and not native:
        pages = dict.fromkeys(u["page"] for u in units if u.get("page") is not None)
        if pages:
            location["pages"] = list(pages)
    paths = dict.fromkeys(tuple(u["section_path"]) for u in units if u.get("section_path"))
    if paths:
        location["sections"] = [list(path) for path in paths]
        if native and len(paths) == 1 and all(u.get("section_path") for u in units):
            location["section"] = location["sections"][0][-1]
    if len(chapters) == 1 and units[0].get("chapter"):
        # Opening the first unit is a navigation convenience, not a measurement selection.
        first = units[0]
        if not source.get("chapter"):
            source = {**source, "chapter": first["chapter"]}
        if first.get("id"):
            location["id"] = first["id"]
        location["chapter"] = source["chapter"]
    return {**entry, "source": source, "reading": {"scope": scope, "location": location}}


def _context_selection(context, path):
    """Bind both the compact hit and its full copy to the same original unit."""
    if neighbor := _NEIGHBOR.fullmatch(path):
        units = context.get(neighbor[1]) or []
        index = int(neighbor[2])
        if index < len(units):
            return units[index], neighbor[3] or "", True
        return None, "", True
    hit = context.get("hit")
    if hit is None:
        return context, path, False
    if path == "/hit" or path.startswith("/hit/"):
        path = path[len("/hit") :]
    elif path:
        return None, "", False
    return hit, path, False


def library_reading(artifact, pointer, *, source_only=False):
    """One projection for saving, attribution, writing and reopening. Never borrow sibling text."""
    tool = artifact["tool"]
    data = artifact.get("data") or {}
    base, span = split_span(pointer)
    neighbor = False
    content = None
    literal = None
    if tool in SEARCHES:
        items = data.get("items") or []
        match = _ITEM.fullmatch(base)
        if not match or int(match[1]) >= len(items):
            return None
        entry = items[int(match[1])]
        path = match[2] or ""
        if path in {"", "/context"}:
            content = entry.get("context")
        if path.startswith("/context/") or path == "/context":
            path = path[len("/context") :]
        elif path.startswith("/hit/") and path[len("/hit/") :] in (entry.get("hit") or {}):
            literal = entry["hit"][path[len("/hit/") :]]
        elif path not in {"", "/hit"}:
            return None
        unit, path, neighbor = _context_selection(entry.get("context") or {}, path)
        scope = "selected_search_passage"
    else:
        entry = data.get("value") or {}
        if base not in {"", "/data", "/data/value"} and not base.startswith("/data/value/"):
            return None
        path = base.removeprefix("/data/value") if base.startswith("/data/value/") else ""
        block = entry.get("content") or {}
        opened_page = tool == "literature.read" and isinstance(block, dict) and "units" in block
        if opened_page:
            # An opened page and the saved contents page have the same original units.
            if path and path != "/content" and not path.startswith("/content/"):
                return None
            path = path.removeprefix("/content")
            entry = {**block, "source": entry.get("source"), "reading": entry.get("reading")}
        if tool == "literature.contents" or opened_page:
            if path in {"", "/units"} and not span and entry.get("source"):
                overview = (artifact.get("input") or {}).get("view") == "overview"
                catalogued = (entry.get("reading") or {}).get("scope") == "catalogue"
                return library_page(entry, overview=overview or catalogued)
            match = _UNIT.fullmatch(path)
            units = entry.get("units") or []
            if not match or int(match[1]) >= len(units):
                return None
            unit, path = units[int(match[1])], match[2] or ""
            # Never reuse the opening address or the scope of a whole page for one unit.
            scope = "selected_source_unit"
        elif tool == "literature.quote":
            unit = {k: v for k, v in entry.items() if k != "source"}
            scope = "located_quotation"
        elif tool == "literature.read":
            if path and path != "/content" and not path.startswith("/content/"):
                return None
            path = path.removeprefix("/content")
            if not path:
                content = block
            unit, path, neighbor = _context_selection(block, path)
            scope = "located_source_text"
        else:
            return None
    if not unit or not entry.get("source") or (path and path not in _TEXT and not source_only):
        return None
    if span and not path:
        return None
    source = unit_source(
        entry["source"], unit, chapter_measurements=entry.get("chapter_measurements")
    )
    if neighbor and not unit.get("publication"):
        source.pop("publication", None)
    if source_only:
        # A separately resolved metadata field can credit its chapter. It
        # cannot establish a reading of the unit or inherit its position.
        return {"source": source, "reading": {"scope": "citation_only"}}
    prior = {} if neighbor or scope == "selected_source_unit" else entry.get("reading") or {}
    position = {**(prior.get("location") or {}), **_location(source, unit)}
    if prior.get("scope"):
        scope = prior["scope"]
    navigation = navigation_kind(unit)
    if navigation:
        position["navigation"] = navigation
    if path:
        field = path[1:]
        text = literal if literal is not None else unit.get(field)
        if not isinstance(text, str):
            return None
        if span:
            coordinates = span_location(artifact, base, span)
            if not coordinates:
                return None
            position.update(coordinates)
        content = {field: selected_text(text, span)}
    if not _wording(unit) or navigation or (path and not _wording(content)):
        scope = "citation_only"
    if content is None:
        content = {k: v for k, v in unit.items() if k not in {"raw", "segments"}}
    return {
        "source": source,
        "reading": {"scope": scope, "location": position},
        "content": content,
    }
