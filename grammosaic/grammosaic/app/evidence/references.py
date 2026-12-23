"""Located evidence and invocation-local handles; no semantic grading of generated claims."""

import json
import re
from dataclasses import dataclass

from grammosaic.research.bibliography import web_source
from grammosaic.research.passages import (
    selected_text,
    source_units,
    span_location,
    split_span,
    verification_only,
)


def read_evidence_roots(service, owner, research_id, roots):
    """Resolve a set of immutable receipt identities in one owner-scoped read."""
    from sqlalchemy import select

    from grammosaic.app.storage import ArtifactRow, TaskRow

    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        if not roots:
            return {}
        query = (
            select(ArtifactRow.ref, ArtifactRow.payload)
            .join(TaskRow, TaskRow.id == ArtifactRow.task_id)
            .where(TaskRow.research_id == research_id, ArtifactRow.ref.in_(roots))
            .order_by(TaskRow.id)
        )
        saved = {}
        for ref, payload in session.execute(query.limit(1) if len(roots) == 1 else query):
            saved.setdefault(ref, payload)
        return saved


def read_saved_evidence(service, owner, research_id, reference):
    """Read exact evidence owned by this research, independent of its consumer."""
    from grammosaic.errors import NotFoundError

    root = reference.partition("#")[0]
    saved = read_evidence_roots(service, owner, research_id, {root}).get(root)
    if saved is None:
        raise NotFoundError("Saved research evidence not found")
    return restore_saved_selection(service, owner, research_id, saved)


# The readers return source wording in these named fields. A title, hash,
# page number or neighboring ID can locate that wording but cannot supply it.
_TEXT_FIELDS = {"text", "source_text", "passages", "summary", "snippet", "content"}
_PASSAGE_CONTAINERS = {"hit", "context", "units", "adjacent_blocks", "related_units",
                       "fragments", "chunks"}


def _is_navigation_unit(unit):
    # The section anchor is assigned to an accepted heading. A tentative
    # heading label alone can also occur on a paragraph with substantive text.
    return unit.get("role") in ("marginal", "navigation") or (
        unit.get("kind") in ("doc_title", "paragraph_title")
        and unit.get("anchor") is not None and unit["anchor"] == unit.get("section")
    )


def has_source_wording(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(has_source_wording(item) for item in value)
    if isinstance(value, dict):
        if _is_navigation_unit(value):
            return False
        return any(has_source_wording(item) for key, item in value.items()
                   if key in _TEXT_FIELDS or key in _PASSAGE_CONTAINERS)
    return False


def web_observation(value):
    reading = value.get("reading") or {}
    scope = reading.get("scope")
    content = value.get("content") or {}
    if scope in {"citation_only", "title_only"} or not has_source_wording(content):
        return {"scope": "title_only" if scope == "title_only" else "citation_only"}
    if scope == "search_snippet":
        origins = reading.get("text_origins") or {}
        return {"scope": scope, **({"text_origins": origins} if origins else {})}
    if scope in {"page_read", "abstract_only"}:
        title = (value.get("source") or {}).get("title")
        wording = []
        if isinstance(content, dict):
            for field in ("text", "snippet", "content", "passages"):
                part = content.get(field)
                parts = part if isinstance(part, list) else [part]
                wording.extend(
                    text.strip() for text in parts if isinstance(text, str) and text.strip()
                )
        if title and wording and all(text.lstrip("#").strip() == title.strip() for text in wording):
            return {"scope": "title_only"}
        return {"scope": scope}
    # A saved source can contain text even when the acquisition was not recorded.
    return {"scope": "undetermined_source_text"}


def web_reading_metadata(value):
    """Describe received wording separately from completeness of the publication."""
    raw = value.get("reading") or {}
    reading = {
        **{
            key: item for key, item in raw.items()
            if key not in {"full_text_available", "work_coverage"}
        },
        **web_observation(value),
    }
    if reading["scope"] == "page_read":
        reading["work_coverage"] = "unverified"
    return reading


def web_reading_purpose(value):
    """The acquisition determines what a web reading establishes across entry points."""
    return web_scope_purpose(web_observation(value)["scope"])


def web_scope_purpose(scope):
    """Use the observed scope even when only the citation will be carried forward."""
    if scope in {"citation_only", "title_only"}:
        return "source_metadata", "Bibliographic identity and address only."
    if scope == "search_snippet":
        return (
            "web_discovery",
            "Search-result evidence identifies a lead. The snippet is a search excerpt and "
            "the summary comes from the retrieval service. Direct wording or coverage "
            "requires the original passage.",
        )
    if scope == "abstract_only":
        return "web_source", "Abstract wording only. No methods or results beyond that abstract."
    if scope == "undetermined_source_text":
        return "located_receipt", "The receipt contains wording; its acquisition is undocumented."
    return "web_source", "Text actually returned by the page reader, at its recorded scope."


def public_document_reading(artifact, pointer):
    """Project the selected passage of one saved public document."""
    if artifact.get("status") != "ok" or artifact["tool"] != "web.fetch":
        return None
    data = artifact.get("data") or {}
    reading = {}
    pointer, span = split_span(pointer)
    match = re.fullmatch(r"(?:/data/value(?:/(title|url|content|passages)(?:/(0|[1-9][0-9]*))?)?)?", pointer)
    if not match:
        return None
    row = data["value"]
    if verification_only(row):
        return None
    if match[1] and match[1] not in row:
        return None
    if span and not match[2]:
        return None
    passages = row["passages"]
    scope = row.get("reading_scope")
    if not scope:
        scope = "title_only" if len(passages) == 1 and passages[0].strip().lstrip("#").strip() == row["title"].strip() else "returned_page_text"
    content = {}
    if match[1] in {"url", "title"}:
        scope = "title_only"
    if match[2] and (match[1] != "passages" or int(match[2]) >= len(passages)):
        return None
    if scope != "title_only":
        content = {"passages": [selected_text(passages[int(match[2])], span)] if match[2] else passages}
        scope = "abstract_only" if scope == "abstract_only" else "page_read"
    address = web_source(row.get("url"), row.get("title"))
    if not address:
        return None
    if match[2]:
        index = int(match[2])
        reading["location"] = {"passage_index": index}
        if row.get("locations"):
            reading["location"].update(row["locations"][index])
            if scope == "page_read" and reading["location"].get("part") == "abstract":
                scope = "abstract_only"
        if span:
            reading["location"].update(span_location(artifact, pointer, span))
    value = {
        "source": address,
        "reading": {"scope": scope, **reading},
        "content": content,
    }
    return {**value, "reading": web_reading_metadata(value)}


def _encloses(pointer, position):
    return position == pointer or position.startswith(pointer + "/")


def selected_upload_hit(value, pointer):
    """An exact selection in literal PDF search can already contain a whole original block."""
    if value.get("view") != "search":
        return None
    match = re.fullmatch(r"/data/value/items/(0|[1-9][0-9]*)(?:/text)?", pointer)
    items = value.get("items") or []
    if not match or int(match[1]) >= len(items):
        return None
    item = items[int(match[1])]
    if item.get("passage_id") and item.get("page") is not None and has_source_wording(item.get("text")):
        return item
    return None


def upload_reading(value, pointer):
    """A file is a carrier. Only the selected block supplies its text and page."""
    file = value.get("file") or {}
    hit = selected_upload_hit(value, pointer)
    if not file or not (hit or "view" not in value or (
        value["view"] == "passage" and isinstance(value.get("passage"), dict)
    )):
        return None
    original = value.get("source") or {}
    location = {key: original[key] for key in (
        "page_start", "page_end", "line_start", "line_end", "passage_id"
    ) if key in original}
    if hit:
        location = {"page_start": hit["page"], "page_end": hit["page"],
                    "passage_id": hit["passage_id"]}
    metadata = (value.get("metadata") or {}).get("fields") or {}
    source = {
        **{k: metadata[k] for k in ("authors", "year", "doi", "venue") if k in metadata},
        **({"url": original["url"]} if original.get("url") else {}),
        "kind": "upload", "upload_id": file["id"], "filename": file["filename"],
        "title": original.get("title") or metadata.get("title") or file["filename"],
        "sha256": original.get("sha256") or file["sha256"], "purpose": file["purpose"],
        "citation": "用户提供的文献" if file["purpose"] == "literature" else "用户提供的数据文件",
    }
    scope = "uploaded_passage" if hit or value.get("passage") else "uploaded_preview"
    text = hit["text"] if hit else value.get("text") or (value.get("passage") or {}).get("text")
    return {"source": source, "reading": {"scope": scope, "location": location},
            "content": {"text": text} if text else {}}


def _document_observation(artifact, pointer):
    """Use the selected part's relation to the source text returned in this receipt."""
    data = artifact.get("data") or {}
    if artifact["tool"] == "research.files":
        value = data.get("value") or {}
        if (value.get("file") or {}).get("purpose") != "literature":
            return None
        if pointer and not _encloses(pointer, "/data/value") and not _encloses("/data/value", pointer):
            return None
        view = value.get("view")
        if selected_upload_hit(value, pointer):
            return {"scope": "uploaded_passage"}
        if view in {"contents", "search", "status"}:
            return {"scope": "search_results" if view == "search" else "catalogue"}
        locations = {"/data/value/text": value.get("text"),
                     "/data/value/passage/text": (value.get("passage") or {}).get("text")}
        scope = "uploaded_passage" if view == "passage" else "uploaded_preview"
    else:
        items = data.get("items") or []
        match = re.match(r"^/data/items/(0|[1-9][0-9]*)(?:/|$)", pointer)
        if match and int(match[1]) < len(items):
            index = int(match[1])
        elif len(items) == 1 and pointer in {"", "/data", "/data/items"}:
            index = 0
        else:
            return None
        details = items[index].get("source_details") or {}
        locations = {f"/data/items/{index}/source_details/{key}/text": body.get("text")
                     for key in ("section", "document") if isinstance(body := details.get(key), dict)}
        if not locations:  # A dataset credit in the directory is not a passage.
            if (details.get("dataset") or {}).get("citation") and details.get("variable"):
                return {"scope": "citation_only"}
            return None
        scope = "published_source_text"
    present = any(_encloses(pointer, location) and has_source_wording(text)
                  for location, text in locations.items())
    return {"scope": scope if present else "citation_only"}


def selected_public_definition(artifact, pointer):
    """Resolve wording in a single source measurement, separately from its interpretation."""
    from grammosaic.data.sources.foundation import parameter_bibliography

    items = (artifact.get("data") or {}).get("items") or []
    match = re.match(r"^/data/items/(0|[1-9][0-9]*)(?:/|$)", pointer)
    if match and int(match[1]) < len(items):
        index = int(match[1])
    elif len(items) == 1 and pointer in {"", "/data", "/data/items"}:
        index = 0
    else:
        return None
    item = items[index]
    definition = item.get("definition") or {}
    identity = (item.get("measurement") or {}).get("id") or ""
    if definition.get("id") != identity or definition.get("derivation") or definition.get("research_id"):
        return None
    database, _, identifier = identity.partition(":")
    source = parameter_bibliography(database, {"variable_id": identifier, "name": definition.get("name")})
    if not source:
        return None
    base = f"/data/items/{index}/definition"
    wording = {base + "/definition": definition.get("definition")}
    for n, category in enumerate((definition.get("value_domain") or {}).get("categories") or []):
        field = "description" if category.get("description") else "label"
        wording[f"{base}/value_domain/categories/{n}/{field}"] = category.get(field)
    if any(_encloses(pointer, location) and has_source_wording(text) for location, text in wording.items()):
        return source
    return None


def selected_source_observation(artifact, pointer):
    """Describe the text actually selected from a saved source, independent of its author."""
    tool = artifact["tool"]
    base, span = split_span(pointer)
    if span:
        if not span_location(artifact, base, span):
            return None
        return selected_source_observation(artifact, base)
    if tool == "variables.read":
        if selected_public_definition(artifact, pointer):
            return {"scope": "measurement_definition"}
        return None
    if tool in {"research.files", "variables.source"}:
        return _document_observation(artifact, pointer)
    if tool == "web.fetch":
        value = public_document_reading(artifact, pointer)
        if value:
            return web_observation(value)
        return None
    local_search = tool in {"literature.keyword", "literature.hybrid", "literature.search"}
    if not local_search and tool not in {"literature.web", "literature.read", "literature.quote",
                                         "literature.contents"}:
        return None
    data = artifact.get("data") or {}
    if local_search:
        match = re.fullmatch(r"/data/items/(0|[1-9][0-9]*)(/.*)?", pointer)
        if not match or int(match[1]) >= len(data.get("items", [])):
            return {"scope": "search_results"} if pointer in {"", "/data", "/data/items"} else None
        value = data["items"][int(match[1])]
        path = match[2] or ""
    else:
        value = data.get("value")
        if pointer not in {"", "/data", "/data/value"} and not pointer.startswith("/data/value/"):
            return None
        path = pointer.removeprefix("/data/value") if pointer.startswith("/data/value/") else ""
    if not isinstance(value, dict) or not value.get("source"):
        return None
    if tool == "literature.contents" and (artifact.get("input") or {}).get("view") == "overview":
        return {"scope": "catalogue"}
    piece = value
    field = None
    for token in path.strip("/").split("/") if path else ():
        if isinstance(piece, list):
            if not token.isdecimal() or int(token) >= len(piece):
                return None
            piece = piece[int(token)]
        elif isinstance(piece, dict) and token in piece:
            if _is_navigation_unit(piece):
                return {"scope": "citation_only"}
            field = token
            if field not in _TEXT_FIELDS and field not in _PASSAGE_CONTAINERS:
                return {"scope": "citation_only"}
            piece = piece[field]
        else:
            return None
    if not has_source_wording(piece):
        return {"scope": "citation_only"}
    if value["source"].get("kind") == "web":
        # Judge the selected passage, not the other text returned by the same fetch.
        key = path.split("/")[2] if path.startswith("/content/") else None
        if key:
            value = {**value, "content": {key: piece}}
        observation = web_observation(value)
        if key and observation.get("text_origins"):
            observation["text_origins"] = {
                k: origin for k, origin in observation["text_origins"].items() if k == key
            }
        return observation
    if local_search:
        scope = "selected_search_passage"
    elif tool == "literature.contents":
        scope = "selected_source_unit" if path.startswith("/units/") else "selected_source_units"
    elif tool == "literature.quote":
        scope = "located_quotation"
    else:
        scope = (value.get("reading") or {}).get("scope") or "located_source_text"
    return {"scope": scope}


def saved_library_unit(artifact, pointer):
    """Keep an exact unit or its text citable against the original document."""
    if artifact.get("tool") != "literature.contents":
        return None
    base, span = split_span(pointer)
    match = re.fullmatch(r"/data/value/units/(0|[1-9][0-9]*)(?:/text)?", base)
    if not match:
        return None
    value = artifact["data"]["value"]
    index = int(match[1])
    if index >= len(value.get("units", [])):
        return None
    unit = value["units"][index]
    source = value["source"]
    if unit.get("chapter"):
        source = {**source, "chapter": unit["chapter"]}
    fields = ("id", "anchor", "page", "chapter", "section_path")
    location = {k: unit[k] for k in fields if k in unit}
    if span:
        position = span_location(artifact, base, span)
        if not position:
            return None
        location.update(position)
        content = {"text": selected_text(unit["text"], span)}
    else:
        content = {k: v for k, v in unit.items() if k not in {"raw", "segments"}}
    return {
        "source": source,
        "reading": {
            "scope": "selected_source_unit" if has_source_wording(unit) else "citation_only",
            "location": location,
        },
        "content": content,
    }


@dataclass(frozen=True)
class LocatedValue:
    """A domain reading and the immutable source selection it was read from."""
    object_ref: str
    value: object


def saved_literature_context(service, owner, research_id, reference):
    """Resolve a retained source through ordinary saved-reading wrappers."""
    seen = set()
    while True:
        root, _, pointer = reference.partition("#")
        if root in seen:
            raise ValueError("Cyclic literature reference")
        seen.add(root)
        artifact = read_saved_evidence(service, owner, research_id, root)
        if artifact.get("status") != "ok":
            raise ValueError("A failed operation is not a saved source.")
        if artifact["tool"] == "evidence.result":
            reference = _reader_target(artifact, reference)
            if reference is None:
                raise ValueError("Select a saved literature passage")
            continue
        if artifact["tool"] == "literature.read" and (artifact.get("input") or {}).get("source_ref"):
            if pointer and pointer != "/data/value":
                raise ValueError("Select the source reading; use evidence.result for a fragment")
            reference = artifact.get("object_ref") or artifact["input"]["source_ref"]
            continue
        if artifact["tool"] == "web.fetch":
            value = public_document_reading(artifact, pointer)
            if value is None:
                raise ValueError("Select one saved search hit or a fetched page or passage")
            return artifact, LocatedValue(reference, value)
        base, span = split_span(pointer)
        if span:
            position = span_location(artifact, base, span)
            if not position:
                raise ValueError("Invalid original text range")
            _, reading = saved_literature_context(service, owner, research_id, root + "#" + base)
            value = reading.value
            content = resolve({root: artifact}, reference)
            scope = value.get("reading") or {}
            return artifact, LocatedValue(reference, {**value, "content": {"text": content},
                "reading": {**scope, "location": {**(scope.get("location") or {}), **position}}})
        if artifact["tool"] == "research.files":
            value = upload_reading(artifact["data"].get("value") or {}, pointer)
            observed = selected_source_observation(artifact, pointer)
            if not value or not observed or observed["scope"] not in {"uploaded_preview", "uploaded_passage"}:
                raise ValueError("Select an exact passage of an uploaded literature file.")
            return artifact, LocatedValue(reference, value)
        if artifact["tool"] == "variables.source":
            from grammosaic.research.source_locations import selected_publication_text

            selected = selected_publication_text(artifact, pointer)
            if not selected:
                raise ValueError("Select the text of one installed publication.")
            return artifact, LocatedValue(reference, selected)
        unit = saved_library_unit(artifact, pointer)
        if unit is not None:
            return artifact, LocatedValue(reference, unit)
        if artifact["tool"] not in {
            "literature.read", "literature.quote", "literature.contents", "literature.web",
            "literature.keyword", "literature.hybrid",
        }:
            raise ValueError("Select a saved literature source")
        try:
            value = resolve({root: artifact}, reference)
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("Source location does not exist in the saved reading") from error
        if not pointer:
            value = (value.get("data") or {}).get("value")
        if not isinstance(value, dict) or not isinstance(value.get("source"), dict):
            # A projection of a single literal field must not expose its siblings.
            observation = selected_source_observation(artifact, pointer)
            if not observation or observation["scope"] in {"citation_only", "catalogue", "search_results"}:
                raise ValueError("Select one source with its reading context")
            if pointer.startswith("/data/items/"):
                item = artifact["data"]["items"][int(pointer.split("/")[3])]
            else:
                item = artifact["data"]["value"]
            if not isinstance(value, str) or not item.get("source"):
                raise ValueError("Select an exact text location or a source reading.")
            field = pointer.rsplit("/", 1)[-1]
            value = {"source": item["source"], "content": {field: value}, "reading": observation}
        if artifact["tool"] == "literature.contents" and value["source"].get("chapter") and value.get("units"):
            first = value["units"][0]
            location = {k: first[k] for k in ("id", "chapter", "section_path", "anchor") if k in first}
            value = {**value, "reading": {**(value.get("reading") or {}), "location": location}}
        if value["source"].get("kind") == "web":
            value = {**value, "reading": web_reading_metadata(value)}
        return artifact, LocatedValue(reference if pointer else reference + "#/data/value", value)


_NO_SELECTION = object()


def _reader_target(result, reference):
    """Map a reader's content selection to the corresponding source selection."""
    if result.get("tool") != "evidence.result" or result.get("status", "ok") != "ok":
        return None
    upstream = result.get("object_ref") or (result.get("input") or {}).get("result_ref")
    if not upstream:
        return None
    return content_location(upstream, reference.partition("#")[2])


def content_location(upstream, pointer):
    """Translate a selection within a transparent reader; metadata belongs to the operation."""
    if pointer in {"", "/data", "/data/value"}:
        return upstream
    if pointer.startswith("/data/value/"):
        return upstream + ("" if "#" in upstream else "#") + pointer[len("/data/value"):]
    return None


def resolve_reading_source(result, lookup, reference, selected=_NO_SELECTION, *, describe_saved=False):
    """Resolve the address and, when supplied, the already-authorized selected value together."""
    visited = set()
    while result is not None and (target := _reader_target(result, reference)):
        root, _, pointer = reference.partition("#")
        if root in visited:
            raise ValueError("Cyclic evidence reader reference")
        visited.add(root)
        # Only a known reader's transport envelope has these two interchangeable
        # spellings. A source field called "value" is always part of the object.
        if selected is not _NO_SELECTION:
            if not pointer:
                selected = selected["data"]["value"]
            elif pointer == "/data":
                selected = selected["value"]
        upstream = result.get("object_ref") or result["input"]["result_ref"]
        embedded = (result.get("data") or {}).get("value")
        reference = target
        if ((selected is not _NO_SELECTION or describe_saved) and "#" not in upstream and isinstance(embedded, dict)
                and embedded.get("result_ref") == upstream and "status" in embedded
                and isinstance(embedded.get("data"), dict)):
            result = embedded
        else:
            result = lookup(reference.partition("#")[0]) if lookup is not None else None
    return result, reference, selected


def original_evidence_location(result, lookup, reference=None, *, describe_saved=False):
    """Identify the original snapshot and exact selection without reading its contents."""
    original, target, _ = resolve_reading_source(
        result, lookup, reference or result["result_ref"], describe_saved=describe_saved
    )
    return original, target


def citation_location(result, lookup, reference):
    """A citation of a reread uses the acquired position, not the reader's rendering."""
    artifact, address = original_evidence_location(result, lookup, reference)
    if (artifact and artifact.get("tool") == "literature.read"
            and (artifact.get("input") or {}).get("source_ref")
            and address.partition("#")[2] in {"", "/data", "/data/value"}):
        origin = artifact.get("object_ref") or artifact["input"]["source_ref"]
        return original_evidence_location(lookup(origin.partition("#")[0]), lookup, origin)
    return artifact, address


def original_read(reference, value, lookup):
    """The access check has already read the requested fragment. Never widen that read."""
    _, target, selected = resolve_reading_source(lookup(reference.partition("#")[0]), lookup, reference, value)
    return LocatedValue(target, selected)


def reading_target(receipt, submitted=None):
    """Address of the saved observation, independent of an invocation or its displayed view."""
    if target := receipt.get("object_ref"):
        return target
    if receipt.get("tool") == "evidence.result":
        for locator in (receipt.get("input"), receipt.get("input_overrides"), submitted):
            if locator and (target := locator.get("result_ref")):
                return target
    return snapshot_location(receipt["result_ref"], receipt.get("data"))


def snapshot_location(root, data):
    """Keep sibling bindings, units and findings when they form part of the reading."""
    if isinstance(data, dict):
        for key in ("value", "items"):
            if data.keys() == {key}:
                return root + "#/data/" + key
        if data:
            return root + "#/data"
    return root


def storable_selection(result, results):
    """Keep a receipt for a re-read without copying its immutable document."""
    if result.get("status") != "ok" or result.get("tool") not in {"evidence.result", "literature.read"}:
        return result
    target = result.get("object_ref") or result["input"].get("result_ref")
    if not target:
        return result
    root, _, pointer = target.partition("#")
    original = results.get(root)
    if result["tool"] == "literature.read":
        value = result["data"]["value"]
        if (original and original["tool"] == "web.fetch" and
                (value.get("content") or {}).get("passages")):
            return {**result, "data": {
                "document_selection": target,
                "value": {k: v for k, v in value.items() if k != "content"},
            }}
        return result
    if original and original["tool"] in {"web.fetch", "literature.contents", "research.files"}:
        if any(_encloses(pointer, u.path) for u in source_units(original) or ()):
            return {**result, "data": {"document_selection": target}}
    return result


def restore_saved_selection(service, owner, research_id, artifact):
    data = artifact.get("data") or {}
    if reference := data.get("document_selection"):
        root, _, pointer = reference.partition("#")
        if artifact["research_id"] != research_id or root == artifact["result_ref"]:
            raise ValueError("Invalid document selection")
        source = read_saved_evidence(service, owner, research_id, root)
        if artifact["tool"] == "literature.read":
            reading = public_document_reading(source, pointer)
            if not reading:
                raise ValueError("Missing saved web reading")
            value = {**data["value"], "content": reading["content"]}
        else:
            value = resolve({root: source}, reference)
        return {**artifact, "data": {"value": value}}
    return artifact


def resolve_owned(service, owner, research_id, artifact, reference):
    """Resolve an original task observation or a selected part of an owned document."""
    root = reference.partition("#")[0]
    artifact = restore_saved_selection(service, owner, research_id, artifact)
    return resolve({root: artifact}, reference)


def resolve(results, reference):
    root, _, pointer = reference.partition("#")
    if pointer and not pointer.startswith("/"):
        raise ValueError("Evidence pointer must start with a slash")
    value = results[root]
    if value.get("status") != "ok":
        raise ValueError("Result did not produce evidence")
    base, span = split_span(pointer)
    if span and any(unit.path == base for unit in source_units(value) or ()):
        return selected_text(resolve(results, root + "#" + base), span)
    for key in pointer[1:].split("/") if pointer else []:
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(value, str):
            raise ValueError("Expected a terminal source text range")
        if isinstance(value, list) and (not key.isdigit() or str(int(key)) != key):
            raise ValueError("Invalid evidence array index")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


_OBJECT_REFS = {
    "sample_ref": ("sample:", "sample"),
    "scenario_ref": ("pairing-scenario:", "pairing"),
    "design_ref": ("design:", "design"),
    "preview_id": ("sample-preview:", "preview"),
}


def _object_ref_field(key, value):
    if key == "id" and value.get("kind") == "common_sample":
        return "sample_ref"
    return key


class EvidenceHandles:
    def __init__(self):
        self.references = {}
        self.locations = {}
        self.object_handles = {key: {} for key in _OBJECT_REFS}
        self.object_addresses = {key: {} for key in _OBJECT_REFS}

    def register(self, result):
        ref = result["result_ref"]
        if ref in self.references:
            return
        handle = f"E{len(self.references) + 1}"
        self.references[ref] = handle
        self.locations[handle] = ref
        value = (result.get("data") or {}).get("value", {})
        if isinstance(value, dict):
            for index, _ in enumerate(
                value["review_groups"] if isinstance(value.get("review_groups"), list) else ()
            ):
                ref_field = ref + f"#/data/value/review_groups/{index}"
                self.locations[f"{handle}.group{index + 1}"] = ref_field
            if result.get("tool") == "data.context":
                for index, _ in enumerate(value.get("objects", [])):
                    for field in ("record", "periods", "states", "candidates", "facts"):
                        self.locations[f"{handle}.object{index + 1}.{field}"] = (
                            ref + f"#/data/value/objects/{index}/{field}"
                        )
                self.locations[f"{handle}.observations"] = ref + "#/data/value/observations"
            elif result.get("tool") in {"data.page", "data.lookup"}:
                for index, _ in enumerate(value.get("rows", [])):
                    self.locations[f"{handle}.row{index + 1}"] = ref + f"#/data/value/rows/{index}"
            elif result.get("tool") == "code.artifact":
                for index, _ in enumerate((value.get("comparison") or {}).get("shared") or []):
                    self.locations[f"{handle}.change{index + 1}"] = (
                        ref + f"#/data/value/comparison/shared/{index}"
                    )
                for index, item in enumerate((value.get("results") or {}).get("items") or []):
                    if item.get("record_target") and "values" in item:
                        self.locations[f"{handle}.item{index + 1}"] = (
                            ref + f"#/data/value/results/items/{index}"
                        )
        if not isinstance(value, dict):
            return
        direct = isinstance(value.get("society"), dict)
        items = [value] if direct else value.get("items")
        if not isinstance(items, list):
            return
        for index, item in enumerate(items):
            if not isinstance(item, dict) or not isinstance(item.get("society"), dict):
                continue
            base = "/data/value" if direct else f"/data/value/items/{index}"
            for suffix, path, present in (
                ("source", "/society", True),
                (
                    "observations",
                    "/member/values",
                    isinstance(item.get("member"), dict) and "values" in item["member"],
                ),
                ("languages", "/languages", "languages" in item),
            ):
                if present:
                    self.locations[f"{handle}.m{index + 1}.{suffix}"] = ref + "#" + base + path

    def encode(self, value):
        # One snapshot per payload preserves alias precedence even when a new
        # source alias was issued since the previous model request.
        reverse = {ref: alias for alias, ref in self.locations.items()}

        def visit(item):
            if isinstance(item, str):
                alias = reverse.get(item) or self.references.get(item)
                if alias is not None:
                    return alias
                # The same root handle can address every JSON pointer, including
                # a selected source fragment lacking a dedicated named alias.
                if "#/" in item:
                    root, _, fragment = item.partition("#")
                    if root in self.references and fragment.startswith("/"):
                        return self.references[root] + "#" + fragment
                return item
            if isinstance(item, list):
                return [visit(entry) for entry in item]
            if isinstance(item, dict):
                output = {}
                for key, entry in item.items():
                    field = _object_ref_field(key, item)
                    if field in _OBJECT_REFS and isinstance(entry, str) and entry.startswith(_OBJECT_REFS[field][0]):
                        handle = self.object_handles[field].get(entry)
                        if handle is None:
                            handle = f"{_OBJECT_REFS[field][1]}.{len(self.object_handles[field]) + 1}"
                            self.object_handles[field][entry] = handle
                            self.object_addresses[field][handle] = entry
                        output[key] = handle
                    else:
                        output[key] = visit(entry)
                return output
            return item

        return visit(value)

    def decode_object(self, parent, key, value):
        field = _object_ref_field(key, parent)
        if field in self.object_addresses and isinstance(value, str):
            return self.object_addresses[field].get(value, value)
        return value

    def decode(self, value):
        if isinstance(value, str):
            if value in self.locations:
                return self.locations[value]
            handle, marker, pointer = value.partition("#")
            reference = self.locations.get(handle)
            if marker and reference is not None and "#" not in reference:
                return reference + marker + pointer
            return value
        if isinstance(value, list):
            return [self.decode(v) for v in value]
        if isinstance(value, dict):
            output = {}
            for key, item in value.items():
                if _object_ref_field(key, value) in self.object_addresses and isinstance(item, str):
                    output[key] = self.decode_object(value, key, item)
                else:
                    output[key] = self.decode(item)
            return output
        return value

    def catalogue(self, result):
        self.register(result)
        handle = self.references[result["result_ref"]]
        return {
            h: {"pointer": r.partition("#")[2], "result": handle}
            for h, r in self.locations.items()
            if h.startswith(handle + ".")
        }


def source_reference(reader):
    """A public, versioned location also reachable through the source reader."""
    return "source:" + json.dumps(
        {k: reader[k] for k in ("release", "document_id", "identity")}, sort_keys=True
    )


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
        result["source"].pop("pdf_path", None)
        result["source"].pop("source_path", None)
        return result
