"""Compact writing pointers into the existing evidence index."""

import re

from sqlalchemy import func, literal_column, or_, select

from grammosaic.app.evidence.references import (
    has_source_wording,
    original_evidence_location,
    reading_target,
    resolve,
    selected_source_observation,
    selected_upload_hit,
    standalone_web_reading,
    web_reading_metadata,
    web_reading_purpose,
    web_scope_purpose,
)
from grammosaic.app.storage import ArtifactRow, TaskRow
from grammosaic.assistant.workflows.literature_feedback import literature_reading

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


def _uploaded_reading(value, scope, hit=None):
    source = value.get("source") or {}
    location = {key: source[key] for key in ("passage_id", "page_start", "page_end") if key in source}
    if hit:
        location = {"passage_id": hit["passage_id"], "page_start": hit["page"], "page_end": hit["page"]}
    return {
        "source": {"title": source.get("title") or value["file"]["filename"],
                   "upload_id": value["file"]["id"],
                   **{k: source[k] for k in ("sha256",) if source.get(k)}},
        "reading": {"scope": scope, "location": location},
    }


def located_writing_source(reference, load):
    """Resolve a cited observation through the same source projection used to publish it."""
    from grammosaic.app.report_narrative import (
        literature_sources,
        report_evidence,
        report_source_reading,
    )

    root = reference.partition("#")[0]
    artifact, exact = original_evidence_location(load(root), load, reference)
    if not artifact or artifact.get("status") != "ok":
        return {}
    pointer = exact.partition("#")[2]
    observed = selected_source_observation(artifact, pointer)
    if not observed or observed["scope"] in {"citation_only", "title_only", "catalogue"}:
        return {}
    selected = resolve({exact.partition("#")[0]: artifact}, exact)
    item = report_evidence(exact, artifact, selected)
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
    if artifact["tool"] in {"web.search", "web.fetch", "literature.web"} or (
        artifact["tool"] == "literature.read" and (body.get("source") or {}).get("kind") == "web"
    ):
        kind, answers = web_scope_purpose(observed["scope"])
    return {
        "reading_kind": kind,
        "answers": answers,
        "available_for_writing": True,
        "citation": {
            "source_ref": exact, **observed, "bibliography": bibliography,
            **({"location": location} if location else {}),
        },
    }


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
            if (value.get("file") or {}).get("purpose") != "literature" or not value.get("text"):
                continue
            if value.get("view") not in {None, "passage"}:
                continue
            scope = "uploaded_passage" if value.get("passage") else "uploaded_preview"
            target = reading_target(receipt)
            entries[target] = _entry(target, tool, _uploaded_reading(value, scope))
        elif tool == "evidence.result":
            original_ref = reading_target(receipt)
            root, _, pointer = original_ref.partition("#")
            match = re.fullmatch(
                r"/data/items/([0-9]+)(?:/context(?:/hit(?:/(?:text|source_text))?)?)?", pointer
            )
            original = results.get(root)
            if original and original.get("tool") == "research.files" and original["status"] == "ok":
                parent = original["data"]["value"]
                hit = selected_upload_hit(parent, pointer)
                if hit and (parent.get("file") or {}).get("purpose") == "literature" and has_source_wording(value):
                    entries[original_ref] = _entry(original_ref, tool, _uploaded_reading(parent, "uploaded_passage", hit))
                continue
            if not (
                match and original and original["tool"] in _SEARCH and original["status"] == "ok"
            ):
                continue
            item = resolve({root: original}, f"{root}#/data/items/{match[1]}")
            if not has_source_wording(value):
                continue
            reading = literature_reading(
                {
                    "source": item["source"],
                    "content": item["context"],
                    "reading": {"scope": "selected_search_passage"},
                },
                original_ref,
            )
            entries[original_ref] = _entry(original_ref, tool, reading)
        elif tool in _DIRECT:
            if tool == "web.fetch":
                value = standalone_web_reading(receipt, "") or {}
            if not value.get("source"):
                continue
            reading_scope = value.get("reading") or {}
            if value["source"].get("kind") == "web":
                reading_scope = web_reading_metadata(value)
            scope = reading_scope.get("scope")
            if scope in {"title_only", "citation_only", "search_snippet"}:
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
        if reading.get("scope") != "uploaded_passage" or not all(
            (source.get("upload_id"), source.get("sha256"), location.get("passage_id"))
        ):
            continue
        key = (source["upload_id"], source["sha256"], location["passage_id"])
        duplicates.add(ref)
        rank = (entry["tool"] != "research.files", ref)
        if key not in keep or rank < keep[key]:
            keep[key] = rank
    chosen = {ref for _, ref in keep.values()}
    duplicates.difference_update(chosen)
    return {ref: entry for ref, entry in entries.items() if ref not in duplicates}


def mark_retained_sources(entries, literature):
    retained = {(item["work_id"], item.get("document_id")) for item in literature}
    for entry in entries:
        source = entry.get("source") or {}
        if entry.get("available_for_writing") and source.get("work_id"):
            entry["retained_in_workspace"] = (source["work_id"], source.get("document_id")) in retained


def saved_source_entries(service, owner, research_id):
    """Find source receipts owned by this research across task boundaries."""
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        # Match the expression index on task, tool and status. Scope both sides
        # of a cross-turn pointer to the same owned study.
        tool = func.json_extract(ArtifactRow.payload, literal_column("'$.tool'"))
        status = func.json_extract(ArtifactRow.payload, literal_column("'$.status'"))
        upstream = func.coalesce(func.json_extract(ArtifactRow.payload, "$.object_ref"),
                                 func.json_extract(ArtifactRow.payload, "$.input.result_ref"))
        owned = select(ArtifactRow.ref, ArtifactRow.payload).join(TaskRow).where(
            TaskRow.research_id == research_id, status == "ok"
        )
        receipts = dict(session.execute(owned.where(tool.in_(_DIRECT)).order_by(TaskRow.id)).all())
        # A generic row/figure/material selection can have the same JSON pointer
        # shape as a passage. Resolve its root's tool before loading either body.
        selected = session.execute(
            owned.with_only_columns(ArtifactRow.ref, upstream)
            .where(tool == "evidence.result", or_(upstream.like("%#/data/items/%"), upstream.like("%#/data/value/items/%")))
        ).all()
        parents = {ref: source.partition("#")[0] for ref, source in selected}
        if parents:
            roots = dict(session.execute(
                owned.where(tool.in_(_SEARCH), ArtifactRow.ref.in_(set(parents.values())))
                .order_by(TaskRow.id)
            ).all())
            upload_roots = {ref for ref in parents.values() if ref in receipts and receipts[ref]["tool"] == "research.files"}
            located = [ref for ref, source in parents.items() if source in roots or source in upload_roots]
            if located:
                receipts.update(session.execute(
                    owned.where(tool == "evidence.result", ArtifactRow.ref.in_(located))
                    .order_by(TaskRow.id)
                ).all())
                receipts.update(roots)
    return source_entries(receipts)
