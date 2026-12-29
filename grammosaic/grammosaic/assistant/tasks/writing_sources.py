"""Compact writing pointers into the existing evidence index."""

from sqlalchemy import func, literal_column, or_, select

from grammosaic.assistant.workflows.literature_feedback import literature_reading
from grammosaic.research.bibliography import attribution, upload_position
from grammosaic.research.evidence_readings import (
    citation_location,
    has_source_wording,
    public_document_reading,
    reading_target,
    resolve,
    selected_source_observation,
    upload_reading,
    web_reading_metadata,
    web_reading_purpose,
    web_scope_purpose,
)
from grammosaic.research.library_readings import library_reading, library_receipt
from grammosaic.research.passages import span_location, split_span, uploaded_visual_gap
from grammosaic.storage.workspace import ArtifactRow, TaskRow

_DIRECT = {
    "literature.read",
    "literature.quote",
    "literature.contents",
    "literature.web",
    "web.fetch",
    "variables.source",
    "research.files",
}
_SEARCH = {"literature.keyword", "literature.hybrid"}


def _entry(reference, tool, reading):
    return {
        "result_ref": reference,
        "tool": tool,
        "status": "ok",
        "reading_kind": "source_text",
        "available_for_writing": True,
        **reading,
        "read": {"tool": "evidence.result", "arguments": {"result_ref": reference}},
    }


def _uploaded_reading(value, pointer):
    selected = upload_reading(value, pointer)
    if not selected or selected["source"]["purpose"] != "literature" or not selected["content"]:
        return None
    source = selected["source"]
    return {
        "source": {k: source[k] for k in ("title", "upload_id", "sha256")},
        "reading": selected["reading"],
    }


def located_writing_source(reference, load, *, literature=()):
    """Resolve a cited observation through the same source projection used to publish it."""
    from grammosaic.app.report_narrative import (
        literature_sources,
        report_evidence,
        report_source_reading,
    )

    root = reference.partition("#")[0]
    artifact, exact = citation_location(load(root), load, reference)
    if not artifact or artifact.get("status") != "ok":
        return {}
    pointer = exact.partition("#")[2]
    observed = selected_source_observation(artifact, pointer)
    if not observed or observed["scope"] in {"citation_only", "title_only", "catalogue"}:
        return {}
    selected = resolve({exact.partition("#")[0]: artifact}, exact)
    item = report_evidence(exact, artifact, selected, literature=literature)
    if not report_source_reading(item):
        return {}
    (_, bibliography), = literature_sources([item])
    location = item.value.get("location") if isinstance(item.value, dict) else None
    if artifact["tool"] == "variables.source" and isinstance(selected, dict):
        details = selected.get("source_details") or {}
        section = details.get("section") or details.get("document") or {}
        location = {
            **(location or {}),
            **{k: section[k] for k in ("section_id", "document_id", "id") if section.get(k)},
        }
    kind = "source_text"
    answers = "Previously read source wording. This location can be cited at the stated scope."
    body = (artifact.get("data") or {}).get("value") or {}
    if artifact["tool"] in {"web.fetch", "literature.web"} or (
        artifact["tool"] == "literature.read" and (body.get("source") or {}).get("kind") == "web"
    ):
        kind, answers = web_scope_purpose(observed["scope"])
    result = {
        "reading_kind": kind,
        "answers": answers,
        "available_for_writing": True,
        "citation": {
            "source_ref": exact, **observed, "bibliography": bibliography,
            **({"location": location} if location else {}),
        },
    }
    if artifact["tool"] == "research.files":
        base, _ = split_span(pointer)
        body = upload_reading(body, base) or {}
    if artifact["tool"] in {"research.files", "literature.read"} and uploaded_visual_gap(body):
        result["reading"] = {**observed, "location": location, "visual_gap": True}
    return result


def source_entries(results, *, cache=None):
    # A direct source receipt is immutable. A selected passage may acquire its
    # parent later, so resolve those receipts against the current collection.
    entries = {}
    for ref, receipt in results.items():
        if receipt["tool"] not in _DIRECT and receipt["tool"] != "evidence.result":
            continue
        if cache is None or receipt["tool"] == "evidence.result":
            projected = _source_entries(results, [(ref, receipt)])
        else:
            cached = cache.get(ref)
            if cached is None or cached[0] is not receipt:
                cached = cache[ref] = (receipt, _source_entries(results, [(ref, receipt)]))
            projected = cached[1]
        entries.update(projected)
    # Retention is a mutable research property; callers decorate their own copies.
    return {ref: dict(item) for ref, item in distinct_passages(entries).items()}


def _source_entries(results, receipts):
    """Only actual returned source content is supplied as a writing basis."""
    entries = {}
    for ref, receipt in receipts:
        if receipt["status"] != "ok":
            continue
        tool = receipt["tool"]
        data = receipt.get("data") or {}
        value = data.get("value") or {}
        if tool == "variables.source":
            for index, item in enumerate(data.get("items", [])):
                details = item["source_details"]
                body = details.get("section") or details.get("document") or {}
                if not body.get("text"):
                    continue
                exact = f"{ref}#/data/items/{index}"
                entries[exact] = _entry(
                    exact,
                    tool,
                    {
                        "source": {
                            **(details.get("bibliography") or {}),
                            "measurement_id": item["measurement"]["id"],
                        },
                        "reading": {
                            "scope": "published_source_text",
                            "location": {
                                key: body[key]
                                for key in ("id", "document_id", "title")
                                if key in body
                            },
                        },
                    },
                )
        elif tool == "research.files":
            if reading := _uploaded_reading(value, ""):
                target = reading_target(receipt)
                entries[target] = _entry(target, tool, reading)
        elif tool == "evidence.result":
            original_ref = reading_target(receipt)
            root, _, pointer = original_ref.partition("#")
            base, span = split_span(pointer)
            original = results.get(root)
            if original and original.get("tool") == "research.files" and original["status"] == "ok":
                parent = original["data"]["value"]
                reading = _uploaded_reading(parent, base)
                if reading and span:
                    reading["reading"]["location"].update(span_location(original, base, span) or {})
                if reading and parent.get("view") == "search" and has_source_wording(value):
                    entries[original_ref] = _entry(original_ref, tool, reading)
                continue
            if not original or original["status"] != "ok" or not library_receipt(original):
                continue
            selection = library_reading(original, pointer)
            if not selection or selection["reading"]["scope"] in {"catalogue", "citation_only"}:
                continue
            if has_source_wording(value) or data.get("document_selection") == original_ref:
                entries[original_ref] = _entry(
                    original_ref, tool, literature_reading(selection, original_ref)
                )
        elif tool in _DIRECT:
            if tool == "web.fetch":
                value = public_document_reading(receipt, "") or {}
            if not value.get("source"):
                continue
            if library_receipt(receipt):
                value = library_reading(receipt, "")
                if not value:
                    continue
            reading_scope = value.get("reading") or {}
            if value["source"].get("kind") == "web":
                reading_scope = web_reading_metadata(value)
            scope = reading_scope.get("scope")
            if scope in {"title_only", "citation_only", "catalogue", "search_snippet"}:
                continue
            if not has_source_wording(value):
                continue
            target = receipt.get("object_ref") or ref
            reading = literature_reading(value, target)
            reading["reading"].update(selected_source_observation(receipt, "") or {})
            if value["source"].get("kind") == "web":
                kind, answers = web_reading_purpose(value)
                if kind != "web_source":
                    continue
                reading.update(reading_kind=kind, answers=answers)
            entries[target] = _entry(target, tool, reading)
    return entries


def distinct_passages(entries):
    """Direct reading and a selected full PDF block can name the same published upload passage."""
    keep = {}
    duplicates = set()
    for ref, entry in entries.items():
        source = entry.get("source") or {}
        reading = entry.get("reading") or {}
        location = reading.get("location") or {}
        key = upload_position(source, location)
        if key and "character_start" in location:
            key = (key, location["character_start"], location["character_end"])
        if reading.get("scope") != "uploaded_passage" or not key:
            continue
        duplicates.add(ref)
        rank = (entry["tool"] != "research.files", ref)
        if key not in keep or rank < keep[key]:
            keep[key] = rank
    chosen = {ref for _, ref in keep.values()}
    duplicates.difference_update(chosen)
    return {ref: entry for ref, entry in entries.items() if ref not in duplicates}


def mark_retained_sources(entries, literature):
    retained = {(item["work_id"], item.get("document_id")) for item in literature
                if item.get("origin", "library") == "library"}
    for entry in entries:
        source = entry.get("source") or {}
        work = attribution(literature, entry.get("original_ref") or entry.get("result_ref"),
                           source=source, location=(entry.get("reading") or {}).get("location"))
        if work:
            entry["retained_in_workspace"] = True
            entry["work"] = work
        elif entry.get("available_for_writing") and source.get("work_id"):
            entry["retained_in_workspace"] = (source["work_id"], source.get("document_id")) in retained


def _passages(receipts):
    """Index only ranges returned with their wording, never an outline or match list."""
    for receipt in receipts.values():
        if receipt["tool"] != "evidence.find_passages" or receipt.get("status") != "ok":
            continue
        page = receipt["data"]["value"]
        if not page.get("original_text"):
            continue
        for ref, location in zip(page["matched_passages"], page["locations"], strict=True):
            if page["original_text"].get(ref):
                yield ref, location


def _native_leads(receipts):
    from grammosaic.assistant.tasks.web_sources import web_index

    seen = set()
    for receipt in receipts.values():
        if receipt["tool"] != "literature.web" or receipt.get("status") != "ok":
            continue
        entry = web_index(receipt)
        source, reading = entry["source"], entry["reading"]
        if reading["scope"] not in {"citation_only", "title_only", "search_snippet"}:
            continue
        # A new transport ID alone is not a new reading. Different excerpts
        # from the same URL must remain independently addressable.
        value = receipt["data"]["value"]
        key = (
            source["url"],
            source.get("title"),
            reading["scope"],
            tuple(sorted((value.get("content") or {}).items())),
            tuple(sorted(reading.get("text_origins", {}).items())),
        )
        if key in seen:
            continue
        seen.add(key)
        yield (
            entry["result_ref"],
            {
                "result_ref": entry["result_ref"],
                "tool": "literature.web",
                "source": {k: source[k] for k in ("url", "title") if k in source},
                "reading": {k: reading[k] for k in ("scope", "text_origins") if k in reading},
                "available_for_writing": False,
            },
        )


def saved_source_entries(service, owner, research_id, *, current=None, include_leads=False):
    """Find source receipts owned by this research across task boundaries."""
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        # Match the expression index on task, tool and status. Scope both sides
        # of a cross-turn pointer to the same owned study.
        tool = func.json_extract(ArtifactRow.payload, literal_column("'$.tool'"))
        status = func.json_extract(ArtifactRow.payload, literal_column("'$.status'"))
        upstream = func.coalesce(
            func.json_extract(ArtifactRow.payload, "$.object_ref"),
            func.json_extract(ArtifactRow.payload, "$.input.result_ref"),
        )
        owned = (
            select(ArtifactRow.ref, ArtifactRow.payload)
            .join(TaskRow)
            .where(TaskRow.research_id == research_id, status == "ok")
        )
        # Range lookups may repeat entire chapters. Only their exact addresses
        # and coordinates are needed. The original receipt owns the wording.
        receipts = dict(session.execute(owned.where(tool.in_(_DIRECT)).order_by(TaskRow.id)).all())
        page = ArtifactRow.payload["data"]["value"]
        saved_ranges = session.execute(
            owned.with_only_columns(page["matched_passages"], page["locations"]).where(
                tool == "evidence.find_passages",
                func.json_type(ArtifactRow.payload, "$.data.value.original_text") == "object",
            )
        )
        selected_text = {
            ref: location
            for refs, locations in saved_ranges
            for ref, location in zip(refs, locations, strict=True)
        }
        receipts.update(
            {
                ref: receipt
                for ref, receipt in (current or {}).items()
                if receipt.get("status") == "ok"
                and receipt["tool"] in _DIRECT | _SEARCH | {"evidence.result"}
            }
        )
        selected_text.update(_passages(current or {}))
        # A generic row/figure/material selection can have the same JSON pointer
        # shape as a passage. Resolve its root's tool before loading either body.
        selected = session.execute(
            owned.with_only_columns(ArtifactRow.ref, upstream).where(
                tool == "evidence.result",
                or_(
                    upstream.like("%#/data/items/%"),
                    upstream.like("%#/data/value/items/%"),
                    upstream.like("%#/data/value/content/%"),
                    upstream.like("%#/data/value/units/%"),
                ),
            )
        ).all()
        parents = {ref: source.partition("#")[0] for ref, source in selected}
        selected_roots = {ref.partition("#")[0] for ref in selected_text}
        if parents or selected_roots:
            roots = dict(
                session.execute(
                    owned.where(
                        tool.in_(_SEARCH),
                        ArtifactRow.ref.in_(set(parents.values()) | selected_roots),
                    ).order_by(TaskRow.id)
                ).all()
            )
            located = [
                ref for ref, source in parents.items()
                if source in roots or (
                    source in receipts and (
                        receipts[source]["tool"] == "research.files" or library_receipt(receipts[source])
                    )
                )
            ]
            if located:
                receipts.update(
                    session.execute(
                        owned.where(
                            tool == "evidence.result", ArtifactRow.ref.in_(located)
                        ).order_by(TaskRow.id)
                    ).all()
                )
            receipts.update(roots)
    entries = source_entries(receipts)
    for ref, location in selected_text.items():
        parent = receipts.get(ref.partition("#")[0])
        if parent is None:
            continue
        # Use the publication resolver for attribution and scope. Preserve the
        # line/section coordinates of the lookup alongside the original address.
        basis = located_writing_source(ref, receipts.get)
        if not basis:
            continue
        citation = basis["citation"]
        reading = {
            **basis.get("reading", {}),
            "scope": citation["scope"],
            "location": {**location, **citation.get("location", {})},
        }
        source = (entries.get(parent.get("object_ref") or parent["result_ref"]) or {}).get("source")
        if library_receipt(parent):
            item = library_reading(parent, ref.partition("#")[2])
            if item:
                source = literature_reading(item, ref).get("source")
        elif parent["tool"] == "research.files":
            reading["location"].pop("visual_gap", None)
            base, _ = split_span(ref.partition("#")[2])
            upload = _uploaded_reading(parent["data"]["value"], base)
            if upload:
                source = upload["source"]
                reading["location"].update(upload["reading"]["location"])
        entries[ref] = _entry(
            ref,
            parent["tool"],
            {
                "reading": reading,
                "reading_kind": basis["reading_kind"],
                "passage_returned": True,
                **({"source": source} if source else {"citation": citation}),
            },
        )
    if include_leads:
        entries.update(_native_leads(receipts))
    return distinct_passages(entries)
