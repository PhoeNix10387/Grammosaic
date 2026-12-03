"""Located evidence and invocation-local handles; no semantic grading of generated claims."""

import hashlib
import json
import re
from urllib.parse import urlsplit


def read_saved_evidence(service, owner, research_id, reference):
    """Read exact evidence owned by this research, independent of its consumer."""
    from sqlalchemy import select

    from grammosaic.app.storage import ArtifactRow, TaskRow
    from grammosaic.errors import NotFoundError

    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        artifact = session.scalar(
            select(ArtifactRow)
            .join(TaskRow)
            .where(
                TaskRow.research_id == research_id, ArtifactRow.ref == reference.partition("#")[0]
            )
            .order_by(TaskRow.id)
            .limit(1)
        )
        if artifact is None:
            raise NotFoundError("Saved research evidence not found")
        saved = artifact.payload
    return restore_predictive_selection(service, owner, research_id, saved)


# The readers return source wording in these named fields. A title, hash,
# page number or neighboring ID can locate that wording but cannot supply it.
_TEXT_FIELDS = {"text", "source_text", "passages", "summary", "snippet", "content"}
_PASSAGE_CONTAINERS = {"hit", "context", "units", "adjacent_blocks", "related_units",
                       "fragments", "chunks"}


def has_source_wording(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(has_source_wording(item) for item in value)
    if isinstance(value, dict):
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
    if scope == "page_read":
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
    scope = web_observation(value)["scope"]
    if scope in {"citation_only", "title_only"}:
        return "source_metadata", "Bibliographic identity and address only."
    if scope == "search_snippet":
        return (
            "web_discovery",
            "Search-result evidence identifies a lead. The snippet is a search excerpt and "
            "the summary comes from the retrieval service. Direct wording or coverage "
            "requires the original passage.",
        )
    if scope == "undetermined_source_text":
        return "located_receipt", "The receipt contains wording; its acquisition is undocumented."
    return "web_source", "Text actually returned by the page reader, at its recorded scope."


def standalone_web_reading(artifact, pointer):
    """Project one saved search hit or page, preserving the selected passage."""
    data = artifact.get("data") or {}
    if artifact.get("status") != "ok":
        return None
    reading = {}
    if artifact["tool"] == "web.search":
        match = re.fullmatch(r"/data/items/(0|[1-9][0-9]*)(?:/(summary|snippet|title|url))?", pointer)
        if not match or int(match[1]) >= len(data["items"]):
            return None
        row = data["items"][int(match[1])]
        fields = [match[2]] if match[2] else ["summary", "snippet"]
        content = {k: row[k] for k in fields if k in {"summary", "snippet"} and row.get(k)}
        scope = "search_snippet" if content else "citation_only"
        origins = {"summary": "search_service_summary", "snippet": "search_result_excerpt"}
        if content:
            reading["text_origins"] = {key: origins[key] for key in content}
    elif artifact["tool"] == "web.fetch":
        match = re.fullmatch(r"(?:/data/value(?:/(title|url|content|passages)(?:/(0|[1-9][0-9]*))?)?)?", pointer)
        if not match:
            return None
        row = data["value"]
        if match[1] and match[1] not in row:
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
            content = {"passages": [passages[int(match[2])]] if match[2] else passages}
            scope = "page_read"
    else:
        return None
    url = row.get("url") or ""
    try:
        parsed = urlsplit(url)
        valid = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
    except ValueError:
        valid = False
    if not valid:
        return None
    value = {
        "source": {"kind": "web", "work_id": "web:" + hashlib.sha256(url.encode()).hexdigest(),
                   "title": row.get("title") or url, "url": url},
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
        if not locations:  # Definitions and code lists have their own structured reading.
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
    if tool == "variables.read":
        if selected_public_definition(artifact, pointer):
            return {"scope": "measurement_definition"}
        return None
    if tool in {"research.files", "variables.source"}:
        return _document_observation(artifact, pointer)
    if tool in {"web.search", "web.fetch"}:
        value = standalone_web_reading(artifact, pointer)
        if value:
            return web_observation(value)
        if tool == "web.search" and pointer in {"", "/data", "/data/items"}:
            return {"scope": "search_results"}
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
            field = token
            if field not in _TEXT_FIELDS and field not in _PASSAGE_CONTAINERS:
                return {"scope": "citation_only"}
            piece = piece[field]
        else:
            return None
    if not has_source_wording(piece):
        return {"scope": "citation_only"}
    if value["source"].get("kind") == "web":
        observation = web_observation(value)
        if path.startswith("/content/") and observation.get("text_origins"):
            observation["text_origins"] = {
                k: origin for k, origin in observation["text_origins"].items()
                if k == path.split("/")[2]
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
    match = re.fullmatch(r"/data/value/units/(0|[1-9][0-9]*)(?:/text)?", pointer)
    if not match:
        return None
    value = artifact["data"]["value"]
    index = int(match[1])
    if index >= len(value.get("units", [])):
        return None
    unit = value["units"][index]
    return {
        "source": value["source"],
        "reading": {
            "scope": "selected_source_unit",
            "location": {k: unit[k] for k in ("id", "anchor", "page", "section_path") if k in unit},
        },
        "content": {k: v for k, v in unit.items() if k not in {"raw", "segments"}},
    }


def saved_literature_context(service, owner, research_id, reference):
    """Resolve a retained source through ordinary saved-reading wrappers."""
    seen = set()
    while True:
        root, _, pointer = reference.partition("#")
        if root in seen:
            raise ValueError("Cyclic literature reference")
        seen.add(root)
        artifact = read_saved_evidence(service, owner, research_id, root)
        selected = (artifact.get("input") or {}).get(
            "source_ref" if artifact["tool"] == "literature.read" else "result_ref"
        )
        if selected and artifact["tool"] in {"evidence.result", "literature.read"}:
            if pointer and pointer != "/data/value":
                raise ValueError("Select the source reading; use evidence.result for a fragment")
            reference = selected
            continue
        if artifact["tool"] in {"web.search", "web.fetch"}:
            value = standalone_web_reading(artifact, pointer)
            if value is None:
                raise ValueError("Select one saved search hit or a fetched page or passage")
            return artifact, value
        unit = saved_library_unit(artifact, pointer)
        if unit is not None:
            return artifact, unit
        if not artifact["tool"].startswith("literature."):
            raise ValueError("Select a saved literature source")
        try:
            value = resolve({root: artifact}, reference)
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("Source location does not exist in the saved reading") from error
        if not pointer:
            value = (value.get("data") or {}).get("value")
        if not isinstance(value, dict) or not isinstance(value.get("source"), dict):
            raise ValueError("Select one source with its reading context")
        if value["source"].get("kind") == "web":
            value = {**value, "reading": web_reading_metadata(value)}
        return artifact, value


def original_evidence_location(result, lookup, reference=None):
    """Follow only the loaded receipt envelopes and their original JSON pointers."""
    reference = reference or result["result_ref"]
    visited = set()
    while result is not None and result.get("tool") == "evidence.result":
        root, _, pointer = reference.partition("#")
        if root in visited or (
            pointer not in {"", "/data", "/data/value"} and not pointer.startswith("/data/value/")
        ):
            break
        upstream = (result.get("input") or {}).get("result_ref")
        if not isinstance(upstream, str) or not upstream:
            break
        embedded = (result.get("data") or {}).get("value")
        visited.add(root)
        reference = upstream
        if pointer.startswith("/data/value/"):
            reference += ("" if "#" in upstream else "#") + pointer[len("/data/value") :]
        result = lookup(reference.partition("#")[0])
        if (
            result is None
            and "#" not in upstream
            and isinstance(embedded, dict)
            and embedded.get("result_ref") == upstream
            and isinstance(embedded.get("tool"), str)
            and "status" in embedded
            and isinstance(embedded.get("data"), dict)
        ):
            # Whole-receipt reads already carry their source envelope. Fragments
            # cannot establish an absent parent receipt's identity or read scope.
            result = embedded
    return result, reference


def original_read(reference, value):
    """Collapse whole reads of successful, identified reader receipts after authorization.

    A pointer selects an exact fragment, even when its contents resemble a receipt.
    The embedded snapshot is sufficient; resolving a broader source is unnecessary.
    """
    while (
        "#" not in reference
        and isinstance(value, dict)
        and value.get("tool") == "evidence.result"
        and value.get("result_ref") == reference
        and value.get("status") == "ok"
    ):
        reference = value["input"]["result_ref"]
        value = value["data"]["value"]
    return reference, value


def storable_selection(result, results):
    """A selected PPC array already has an immutable source; persist just its location."""
    if result.get("tool") != "evidence.result" or result.get("status") != "ok":
        return result
    root, _, pointer = result["input"]["result_ref"].partition("#")
    original = results.get(root)
    if original and original.get("tool") == "evidence.result" and (
        pointer == "/data/value" or pointer.startswith("/data/value/")
    ):
        original, location = original_evidence_location(original, results.get, result["input"]["result_ref"])
        pointer = location.partition("#")[2]
    if not original or original.get("tool") != "analysis.predictive" or not (
        pointer == "/original" or pointer.startswith("/original/")
    ):
        return result
    owned = original["data"]["value"]
    binding = {key: owned[key] for key in
               ("edition", "kind", "input_id", "input_job_id", "result_handle", "content_result_id")}
    return {**result, "data": {"predictive_selection": {**binding, "pointer": pointer}}}


def _original_value(service, owner, research_id, owned, pointer):
    original = service.relationships.predictive_review(
        owner, research_id, owned["input_job_id"], owned["input_id"], owned["kind"],
        result_handle=owned["result_handle"], content_result_id=owned["content_result_id"],
        edition=owned["edition"],
    )
    from grammosaic.assistant.tools.types import public
    return public(resolve({"source": {"status": "ok", "original": original}}, "source#" + pointer))


def restore_predictive_selection(service, owner, research_id, artifact):
    binding = (artifact.get("data") or {}).get("predictive_selection")
    if artifact.get("tool") == "evidence.result" and binding:
        if artifact["research_id"] != research_id:
            raise ValueError("Predictive selection belongs to another research")
        return {**artifact, "data": {"value": _original_value(
            service, owner, research_id, binding, binding["pointer"])}}
    return artifact


def resolve_owned(service, owner, research_id, artifact, reference):
    """Existing inline receipts keep their pointers; new PPC details pin an owned file edition."""
    root, _, pointer = reference.partition("#")
    if artifact.get("tool") == "analysis.predictive" and (
        pointer == "/original" or pointer.startswith("/original/")
    ):
        owned = artifact["data"]["value"]
        if artifact["status"] != "ok" or artifact["research_id"] != research_id or not owned.get("edition"):
            raise ValueError("Missing owned predictive edition")
        return _original_value(service, owner, research_id, owned, pointer)
    artifact = restore_predictive_selection(service, owner, research_id, artifact)
    return resolve({root: artifact}, reference)


def resolve(results, reference):
    root, _, pointer = reference.partition("#")
    if pointer and not pointer.startswith("/"):
        raise ValueError("Evidence pointer must start with a slash")
    value = results[root]
    if value.get("status") != "ok":
        raise ValueError("Result did not produce evidence")
    for key in pointer[1:].split("/") if pointer else []:
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list) and (not key.isdigit() or str(int(key)) != key):
            raise ValueError("Invalid evidence array index")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


class EvidenceHandles:
    def __init__(self):
        self.references = {}
        self.locations = {}

    def register(self, result):
        ref = result["result_ref"]
        if ref in self.references:
            return
        handle = f"E{len(self.references) + 1}"
        self.references[ref] = handle
        self.locations[handle] = ref
        value = (result.get("data") or {}).get("value", {})
        if isinstance(value, dict):
            for index, _ in enumerate(value.get("review_groups", [])):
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
            elif result.get("tool") == "analysis.result" and value.get("version") in (
                "relationship-result-view-v1",
                "relationship-result-view-v2",
                "relationship-result-view-v3",
            ):
                for index, fact in enumerate(value.get("facts", [])):
                    location = ref + "#/data/value" + fact["pointer"]
                    if resolve({ref: result}, location) != fact["value"]:
                        raise ValueError("Relationship fact does not match its saved location")
                    self.locations[f"{handle}.fact{index + 1}"] = location
        items = value.get("items", []) if isinstance(value, dict) else []
        if isinstance(value, dict) and "society" in value:
            items = [value]
        for index, item in enumerate(items):
            if not isinstance(item, dict) or "society" not in item:
                continue
            base = f"/data/value/items/{index}" if "items" in value else "/data/value"
            for suffix, path in (
                ("source", "/society"),
                ("observations", "/member/values"),
                ("languages", "/languages"),
            ):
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
                return {key: visit(entry) for key, entry in item.items()}
            return item

        return visit(value)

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
            return {k: self.decode(v) for k, v in value.items()}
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
    current = json.loads((config.literature_root / "current.json").read_text())["sha256"]
    if current != value["release"]:
        raise ValueError("Source release changed")
    with LiteratureKnowledgeBase(config.literature_root) as library:
        result = library.reading_context(value["document_id"], value["identity"])
        result["source"].pop("pdf_path", None)
        return result
