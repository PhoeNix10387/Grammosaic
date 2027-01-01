"""Read saved research evidence at its exact original address, independently of caller aliases."""

import re
from dataclasses import dataclass

from research_literature.reading.chunks import navigation_kind

from grammosaic.research.library_readings import library_reading, library_receipt
from grammosaic.research.passages import (
    SEARCHES,
    returned_passages,
    selected_text,
    source_units,
    span_location,
    split_span,
    verification_only,
)
from grammosaic.research.source_locations import selected_publication_text, web_source


def read_evidence_roots(service, owner, research_id, roots):
    """Resolve a set of immutable receipt identities in one owner-scoped read."""
    from sqlalchemy import select

    from grammosaic.storage.workspace import ArtifactRow, TaskRow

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
_PASSAGE_CONTAINERS = {
    "hit",
    "context",
    "units",
    "adjacent_blocks",
    "related_units",
    "fragments",
    "chunks",
}


def has_source_wording(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(has_source_wording(item) for item in value)
    if isinstance(value, dict):
        if navigation_kind(value):
            return False
        return any(
            has_source_wording(item)
            for key, item in value.items()
            if key in _TEXT_FIELDS or key in _PASSAGE_CONTAINERS
        )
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
            key: item
            for key, item in raw.items()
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


_WEB_PASSAGE = re.compile(r"/data/value/content/passages/(0|[1-9][0-9]*)")


def _web_scope(scope, location):
    if location.get("heading"):
        return "title_only"
    if scope == "page_read" and location.get("part") == "abstract":
        return "abstract_only"
    return scope


def public_document_reading(artifact, pointer):
    """Project the selected passage of one saved public document."""
    if artifact.get("status") != "ok" or artifact["tool"] != "web.fetch":
        return None
    data = artifact.get("data") or {}
    reading = {}
    pointer, span = split_span(pointer)
    match = re.fullmatch(
        r"(?:/data/value(?:/(title|url|content|passages)(?:/(0|[1-9][0-9]*))?)?)?", pointer
    )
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
        scope = (
            "title_only"
            if len(passages) == 1
            and passages[0].strip().lstrip("#").strip() == row["title"].strip()
            else "returned_page_text"
        )
    content = {}
    if match[1] in {"url", "title"} or scope == "links_only":
        scope = "title_only"
    if match[2] and (match[1] != "passages" or int(match[2]) >= len(passages)):
        return None
    if scope != "title_only":
        content = {
            "passages": [selected_text(passages[int(match[2])], span)] if match[2] else passages
        }
        scope = "abstract_only" if scope == "abstract_only" else "page_read"
    address = web_source(row.get("url"), row.get("title"))
    if not address:
        return None
    if citation := row.get("citation"):
        address.update(citation)
    if match[2]:
        index = int(match[2])
        reading["location"] = {"passage_index": index}
        if row.get("locations"):
            reading["location"].update(row["locations"][index])
            scope = _web_scope(scope, reading["location"])
            if scope == "title_only":
                content = {}
        if span:
            reading["location"].update(span_location(artifact, pointer, span))
    elif content and row.get("locations"):
        # Reuse the original positions in memory only. The saved alias retains
        # its source address and restores this content from the original receipt.
        content["locations"] = row["locations"]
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
    if (
        item.get("passage_id")
        and item.get("page") is not None
        and has_source_wording(item.get("text"))
    ):
        return item
    return None


def upload_reading(value, pointer):
    """A file is a carrier. Only the selected block supplies its text and page."""
    file = value.get("file") or {}
    hit = selected_upload_hit(value, pointer)
    if not file or not (
        hit
        or "view" not in value
        or (value["view"] == "passage" and isinstance(value.get("passage"), dict))
    ):
        return None
    original = value.get("source") or {}
    location = {
        key: original[key]
        for key in ("page_start", "page_end", "line_start", "line_end", "passage_id")
        if key in original
    }
    if hit:
        location = {
            "page_start": hit["page"],
            "page_end": hit["page"],
            "passage_id": hit["passage_id"],
        }
    metadata = (value.get("metadata") or {}).get("fields") or {}
    source = {
        **{k: metadata[k] for k in ("authors", "year", "doi", "venue") if k in metadata},
        **({"url": original["url"]} if original.get("url") else {}),
        "kind": "upload",
        "upload_id": file["id"],
        "filename": file["filename"],
        "title": original.get("title") or metadata.get("title") or file["filename"],
        "sha256": original.get("sha256") or file["sha256"],
        "purpose": file["purpose"],
        "citation": "用户提供的文献" if file["purpose"] == "literature" else "用户提供的数据文件",
    }
    scope = "uploaded_passage" if hit or value.get("passage") else "uploaded_preview"
    text = hit["text"] if hit else value.get("text") or (value.get("passage") or {}).get("text")
    reading = {"scope": scope, "location": location}
    if (hit or value).get("visual_gap"):
        reading["visual_gap"] = True
    return {
        "source": source,
        "reading": reading,
        "content": {"text": text} if text else {},
    }


def selected_upload_text(value, pointer):
    """Test the selected bytes, independently of the file's bibliographic role."""
    if selected_upload_hit(value, pointer):
        return True
    if value.get("view") in {"contents", "search", "status"}:
        return False
    return any(
        _encloses(pointer, position) and has_source_wording(text)
        for position, text in (
            ("/data/value/text", value.get("text")),
            ("/data/value/passage/text", (value.get("passage") or {}).get("text")),
        )
    )


def _document_observation(artifact, pointer):
    """Use the selected part's relation to the source text returned in this receipt."""
    data = artifact.get("data") or {}
    if artifact["tool"] == "research.files":
        value = data.get("value") or {}
        if (value.get("file") or {}).get("purpose") != "literature":
            return None
        if (
            pointer
            and not _encloses(pointer, "/data/value")
            and not _encloses("/data/value", pointer)
        ):
            return None
        view = value.get("view")
        if selected_upload_hit(value, pointer):
            return {"scope": "uploaded_passage"}
        if view in {"contents", "search", "status"}:
            return {"scope": "search_results" if view == "search" else "catalogue"}
        scope = "uploaded_passage" if view == "passage" else "uploaded_preview"
        return {"scope": scope if selected_upload_text(value, pointer) else "citation_only"}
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
        locations = {
            f"/data/items/{index}/source_details/{key}/text": body.get("text")
            for key in ("section", "document")
            if isinstance(body := details.get(key), dict)
        }
        if not locations:  # A dataset credit in the directory is not a passage.
            if (details.get("dataset") or {}).get("citation") and details.get("variable"):
                return {"scope": "citation_only"}
            return None
        scope = "published_source_text"
    present = any(
        _encloses(pointer, location) and has_source_wording(text)
        for location, text in locations.items()
    )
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
    if (
        definition.get("id") != identity
        or definition.get("derivation")
        or definition.get("research_id")
    ):
        return None
    database, _, identifier = identity.partition(":")
    source = parameter_bibliography(
        database, {"variable_id": identifier, "name": definition.get("name")}
    )
    if not source:
        return None
    base = f"/data/items/{index}/definition"
    wording = {base + "/definition": definition.get("definition")}
    for n, category in enumerate((definition.get("value_domain") or {}).get("categories") or []):
        field = "description" if category.get("description") else "label"
        wording[f"{base}/value_domain/categories/{n}/{field}"] = category.get(field)
    if any(
        _encloses(pointer, location) and has_source_wording(text)
        for location, text in wording.items()
    ):
        return source
    return None


def catalogue_source(artifact, pointer):
    """An addressed catalogue record identifies a work, never a passage or a reading."""
    match = re.fullmatch(r"/data/items/(0|[1-9][0-9]*)(?:/metadata(?:/.*)?)?", pointer)
    if artifact["tool"] != "literature.catalogue" or not match:
        return None
    try:
        resolve({"catalogue": artifact}, "catalogue#" + pointer)
    except (KeyError, IndexError, ValueError, TypeError):
        return None
    item = artifact["data"]["items"][int(match[1])]
    if not item.get("metadata") or not item.get("work_id"):
        return None
    return {
        **item["metadata"],
        **{k: item[k] for k in ("work_id", "canonical_work_id", "doi_conflict") if k in item},
    }


def selected_source_observation(artifact, pointer):
    """Describe the text actually selected from a saved source, independent of its author."""
    tool = artifact["tool"]
    base, span = split_span(pointer)
    if span:
        position = span_location(artifact, base, span)
        if not position:
            return None
        observation = selected_source_observation(artifact, base)
        if observation and "location" in observation:
            observation["location"].update(position)
        return observation
    if tool == "literature.catalogue":
        return {"scope": "catalogue"} if catalogue_source(artifact, pointer) else None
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
    if library_receipt(artifact):
        if tool in SEARCHES and pointer in {
            "",
            "/data",
            "/data/items",
        }:
            return {"scope": "search_results"}
        selection = library_reading(artifact, pointer)
        if selection:
            return {"scope": selection["reading"]["scope"]}
        # A real metadata field can identify a source. A missing selection has no scope.
        try:
            resolve({"original": artifact}, "original#" + pointer)
        except (KeyError, IndexError, ValueError, TypeError):
            return None
        return {"scope": "citation_only"}
    if tool not in {"literature.web", "literature.read"}:
        return None
    value = (artifact.get("data") or {}).get("value")
    if pointer not in {"", "/data", "/data/value"} and not pointer.startswith("/data/value/"):
        return None
    path = pointer.removeprefix("/data/value") if pointer.startswith("/data/value/") else ""
    if not isinstance(value, dict) or not value.get("source"):
        return None
    piece = value
    field = None
    for token in path.strip("/").split("/") if path else ():
        if isinstance(piece, list):
            if not token.isdecimal() or int(token) >= len(piece):
                return None
            piece = piece[int(token)]
        elif isinstance(piece, dict) and token in piece:
            if navigation_kind(piece):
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
        if key == "passages" and (hit := _WEB_PASSAGE.fullmatch(pointer)):
            index = int(hit[1])
            entry = artifact["data"]["value"]
            places = entry["content"].get("locations") or []
            place = places[index] if places else entry.get("reading", {}).get("location", {})
            observation["scope"] = _web_scope(observation["scope"], place)
            observation["location"] = {"passage_index": index, **place}
        if key and observation.get("text_origins"):
            observation["text_origins"] = {
                k: origin for k, origin in observation["text_origins"].items() if k == key
            }
        return observation
    return {"scope": (value.get("reading") or {}).get("scope") or "located_source_text"}


def saved_library_unit(artifact, pointer):
    """A selected unit has the same identity in the trace and in the writing directory."""
    if artifact.get("tool") == "literature.contents" and pointer.startswith("/data/value/units/"):
        return library_reading(artifact, pointer)
    return None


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
        if artifact["tool"] == "literature.read" and (artifact.get("input") or {}).get(
            "source_ref"
        ):
            if pointer in {"", "/data", "/data/value"}:
                reference = artifact.get("object_ref") or artifact["input"]["source_ref"]
                continue
            if _WEB_PASSAGE.fullmatch(split_span(pointer)[0]):
                source, address = citation_location(
                    artifact,
                    lambda key: read_saved_evidence(service, owner, research_id, key),
                    reference,
                )
                if source and source["tool"] == "web.fetch":
                    artifact, reference = source, address
                    pointer = address.partition("#")[2]
            if artifact["tool"] != "web.fetch" and not library_receipt(artifact):
                raise ValueError("Select the source reading; use evidence.result for a fragment")
        if artifact["tool"] == "web.fetch":
            value = public_document_reading(artifact, pointer)
            if value is None:
                raise ValueError("Select one saved search hit or a fetched page or passage")
            return artifact, LocatedValue(reference, value)
        if library_receipt(artifact):
            selection = library_reading(artifact, pointer)
            if not selection:
                raise ValueError("Select one saved library passage or a valid reading position")
            address = reference if pointer else reference + "#/data/value"
            return artifact, LocatedValue(address, selection)
        base, span = split_span(pointer)
        if span:
            position = span_location(artifact, base, span)
            if not position:
                raise ValueError("Invalid original text range")
            _, reading = saved_literature_context(service, owner, research_id, root + "#" + base)
            value = reading.value
            content = resolve({root: artifact}, reference)
            scope = value.get("reading") or {}
            return artifact, LocatedValue(
                reference,
                {
                    **value,
                    "content": {"text": content},
                    "reading": {**scope, "location": {**(scope.get("location") or {}), **position}},
                },
            )
        if artifact["tool"] == "research.files":
            value = upload_reading(artifact["data"].get("value") or {}, pointer)
            observed = selected_source_observation(artifact, pointer)
            if (
                not value
                or not observed
                or observed["scope"] not in {"uploaded_preview", "uploaded_passage"}
            ):
                raise ValueError("Select an exact passage of an uploaded literature file.")
            return artifact, LocatedValue(reference, value)
        if artifact["tool"] == "variables.source":
            selected = selected_publication_text(artifact, pointer)
            if not selected:
                raise ValueError("Select the text of one installed publication.")
            return artifact, LocatedValue(reference, selected)
        if artifact["tool"] not in {"literature.read", "literature.web"}:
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
            if not observation or observation["scope"] in {
                "citation_only",
                "catalogue",
                "search_results",
            }:
                raise ValueError("Select one source with its reading context")
            if pointer.startswith("/data/items/"):
                item = artifact["data"]["items"][int(pointer.split("/")[3])]
            else:
                item = artifact["data"]["value"]
            if not isinstance(value, str) or not item.get("source"):
                raise ValueError("Select an exact text location or a source reading.")
            field = pointer.rsplit("/", 1)[-1]
            value = {"source": item["source"], "content": {field: value}, "reading": observation}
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
        return upstream + ("" if "#" in upstream else "#") + pointer[len("/data/value") :]
    return None


def resolve_reading_source(
    result, lookup, reference, selected=_NO_SELECTION, *, describe_saved=False
):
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
        if (
            (selected is not _NO_SELECTION or describe_saved)
            and "#" not in upstream
            and isinstance(embedded, dict)
            and embedded.get("result_ref") == upstream
            and "status" in embedded
            and isinstance(embedded.get("data"), dict)
        ):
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


def narrow_passage(source, reference, text, span):
    """Check the returned words before translating a narrower range to source offsets."""
    root = reference.partition("#")[0]
    if not source or source.get("result_ref") != root:
        raise ValueError("The cited passage is unavailable")
    if not isinstance(text, str) or resolve({root: source}, reference) != text:
        raise ValueError("The returned wording differs from the cited passage")
    if not span:
        return reference
    selected_text(text, span)  # Bounds belong to the issued excerpt, never its parent.
    base, outer = split_span(reference)
    offset = outer[0] if outer else 0
    return f"{base}/@{offset + span[0]}:{offset + span[1]}"


def passage_location(result, lookup, reference):
    """Resolve a single issued hit. Never pick a first passage for a multi-hit page."""
    artifact, address = original_evidence_location(result, lookup, reference)
    if artifact and artifact.get("tool") == "evidence.find_passages":
        pointer = address.partition("#")[2]
        # Only an individual displayed hit has its own character coordinates.
        hit = pointer.startswith("/data/value/passages/")
        base, span = split_span(pointer) if hit else (pointer, None)
        passages = returned_passages(artifact, base)
        if len(passages) == 1:
            origin, _, words = passages[0]
            source = lookup(origin.partition("#")[0])
            source, origin = original_evidence_location(source, lookup, origin)
            return source, narrow_passage(source, origin, words, span)
        if hit:
            raise ValueError("Select a returned passage with its original wording")
    return artifact, address


def citation_location(result, lookup, reference):
    """A citation of a reread uses the acquired position, not the reader's rendering."""
    artifact, address = passage_location(result, lookup, reference)
    if not artifact or artifact.get("tool") != "literature.read":
        return artifact, address
    original = (artifact.get("input") or {}).get("source_ref")
    pointer = address.partition("#")[2]
    base, span = split_span(pointer)
    hit = _WEB_PASSAGE.fullmatch(base)
    if not original or (not hit and pointer not in {"", "/data", "/data/value"}):
        return artifact, address
    origin = artifact.get("object_ref") or original
    source, origin = original_evidence_location(lookup(origin.partition("#")[0]), lookup, origin)
    if not hit:
        return source, origin
    if not source or source["tool"] != "web.fetch":
        return artifact, address
    index = int(hit[1])
    value = artifact["data"].get("value") or {}
    passages = (value.get("content") or {}).get("passages") or []
    if index >= len(passages):
        raise ValueError("Selected passage is outside the saved reading")
    if origin.partition("#")[2] in {"", "/data/value", "/data/value/passages"}:
        origin = source["result_ref"] + f"#/data/value/passages/{index}"
    elif index != 0:
        raise ValueError("A single selected passage cannot denote a second block")
    return source, narrow_passage(source, origin, passages[index], span)


def original_read(reference, value, lookup):
    """The access check has already read the requested fragment. Never widen that read."""
    _, target, selected = resolve_reading_source(
        lookup(reference.partition("#")[0]), lookup, reference, value
    )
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
    if result.get("status") != "ok" or result.get("tool") not in {
        "evidence.result",
        "literature.read",
    }:
        return result
    target = result.get("object_ref") or result["input"].get("result_ref")
    if not target:
        return result
    root, _, pointer = target.partition("#")
    original = results.get(root)
    if result["tool"] == "literature.read":
        value = result["data"]["value"]
        if (
            original
            and original["tool"] == "web.fetch"
            and (value.get("content") or {}).get("passages")
        ):
            return {
                **result,
                "data": {
                    "document_selection": target,
                    "value": {k: v for k, v in value.items() if k != "content"},
                },
            }
        return result
    if (
        original
        and original["tool"] in {"web.fetch", "literature.contents", "research.files"}
        and any(_encloses(pointer, u.path) for u in source_units(original) or ())
    ):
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


def resolve_owned(service, owner, research_id, artifact, reference, *, lookup=None):
    """Resolve an original task observation or a selected part of an owned document."""
    root, _, pointer = reference.partition("#")
    artifact = restore_saved_selection(service, owner, research_id, artifact)
    if artifact.get("tool") == "evidence.find_passages" and pointer.startswith(
        "/data/value/passages/"
    ):
        if artifact.get("research_id") not in {None, research_id} or artifact["result_ref"] != root:
            raise ValueError("The passage lookup does not belong to this study")

        # The displayed hit list is a projection of the saved text and source keys.
        # Resolve a single issued hit, without materializing the rest of that view.
        def owned(key):
            saved = lookup(key) if lookup else read_saved_evidence(service, owner, research_id, key)
            if not saved or saved.get("research_id") not in {None, research_id}:
                raise ValueError("The passage belongs to another study")
            return saved

        artifact, reference = passage_location(artifact, owned, reference)
        root = reference.partition("#")[0]
    return resolve({root: artifact}, reference)


def resolve(results, reference):
    root, _, pointer = reference.partition("#")
    if pointer and not pointer.startswith("/"):
        raise ValueError("Evidence pointer must start with a slash")
    value = results[root]
    if value.get("status") != "ok":
        raise ValueError("Result did not produce evidence")
    base, span = split_span(pointer)
    if span and any(unit.path == base for unit in source_units(value, within=base) or ()):
        return selected_text(resolve(results, root + "#" + base), span)
    for key in pointer[1:].split("/") if pointer else []:
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(value, str):
            raise ValueError("Expected a terminal source text range")
        if isinstance(value, list) and (not key.isdigit() or str(int(key)) != key):
            raise ValueError("Invalid evidence array index")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value
