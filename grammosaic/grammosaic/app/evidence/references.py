"""Located evidence and invocation-local handles; no semantic grading of generated claims."""

import hashlib
import json
import re
from urllib.parse import urlsplit


def read_saved_evidence(service, owner, research_id, reference, *, current_task_id=None):
    """Read exact evidence owned by this research, independent of its consumer."""
    from sqlalchemy import or_, select

    from grammosaic.app.storage import ArtifactRow, EventRow, TaskRow
    from grammosaic.assistant.tasks.branches import history_condition, is_branched_research, resource_timeline
    from grammosaic.errors import NotFoundError

    with service.database.session() as session:
        service.owned(session, owner, research_id)
        restriction = []
        if current_task_id and is_branched_research(session, research_id):
            whole, cutoffs = resource_timeline(session, research_id, current_task_id)
            root = reference.partition("#")[0]
            published = select(EventRow.id).where(
                    EventRow.task_id == ArtifactRow.task_id,
                    history_condition(session, session.get(TaskRow, current_task_id)),
                    EventRow.payload["data"]["result_ref"].as_string() == root,
            ).correlate(ArtifactRow).exists()
            restriction.append(or_(ArtifactRow.task_id.in_(set(whole) - cutoffs.keys()), published))
        artifact = session.scalar(
            select(ArtifactRow)
            .join(TaskRow)
            .where(
                TaskRow.research_id == research_id, ArtifactRow.ref == reference.partition("#")[0],
                *restriction,
            )
            .order_by(TaskRow.id)
            .limit(1)
        )
        if artifact is None:
            raise NotFoundError("Saved research evidence not found")
        return artifact.payload


def standalone_web_reading(artifact, pointer):
    """Project one saved search hit or page, preserving the selected passage."""
    data = artifact.get("data") or {}
    if artifact.get("status") != "ok":
        return None
    if artifact["tool"] == "web.search":
        match = re.fullmatch(r"/data/items/(0|[1-9][0-9]*)(?:/(summary|snippet|title|url))?", pointer)
        if not match or int(match[1]) >= len(data["items"]):
            return None
        row = data["items"][int(match[1])]
        fields = [match[2]] if match[2] else ["summary", "snippet"]
        content = {k: row[k] for k in fields if k in {"summary", "snippet"} and row.get(k)}
        scope = "search_snippet" if content else "citation_only"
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
    return {
        "source": {"kind": "web", "work_id": "web:" + hashlib.sha256(url.encode()).hexdigest(),
                   "title": row.get("title") or url, "url": url},
        "reading": {"scope": scope, "full_text_available": False},
        "content": content,
    }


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
        if isinstance(value, str):
            reverse = {ref: alias for alias, ref in self.locations.items()}
            return reverse.get(value, self.references.get(value, value))
        if isinstance(value, list):
            return [self.encode(v) for v in value]
        if isinstance(value, dict):
            return {k: self.encode(v) for k, v in value.items()}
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
