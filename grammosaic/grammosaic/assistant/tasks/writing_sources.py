"""Compact writing pointers into the existing evidence index."""

import re

from sqlalchemy import func, select

from grammosaic.app.evidence.references import resolve, standalone_web_reading
from grammosaic.app.storage import ArtifactRow, EventRow, TaskRow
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


def _has_passage(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(map(_has_passage, value))
    if not isinstance(value, dict):
        return False
    return any(
        _has_passage(value.get(key))
        for key in ("text", "source_text", "context", "hit", "content", "passages", "snippet")
    )


def source_entries(results):
    """Only actual returned source content is supplied as a writing basis."""
    entries = {}
    for ref, receipt in results.items():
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
            if not value.get("file") or not value.get("text"):
                continue
            source = value.get("source") or {}
            if value.get("view") not in {None, "passage"}:
                continue
            entries[ref] = _entry(
                ref,
                tool,
                {
                    "source": {
                        "title": source.get("title") or value["file"]["filename"],
                        "upload_id": value["file"]["id"],
                    },
                    "reading": {
                        "scope": "uploaded_passage" if value.get("passage") else "uploaded_preview",
                        "location": {
                            key: source[key]
                            for key in ("passage_id", "page_start", "page_end")
                            if key in source
                        },
                    },
                },
            )
        elif tool == "evidence.result":
            original_ref = (receipt.get("input") or {}).get("result_ref", "")
            root, _, pointer = original_ref.partition("#")
            match = re.fullmatch(
                r"/data/items/([0-9]+)(?:/context(?:/hit(?:/(?:text|source_text))?)?)?", pointer
            )
            original = results.get(root)
            if not (
                match and original and original["tool"] in _SEARCH and original["status"] == "ok"
            ):
                continue
            item = resolve({root: original}, f"{root}#/data/items/{match[1]}")
            if not _has_passage(value):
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
            scope = (value.get("reading") or {}).get("scope")
            if scope in {"title_only", "citation_only", "search_snippet"}:
                continue
            if not (_has_passage(value) or _has_passage(value.get("units"))):
                continue
            entries[ref] = _entry(ref, tool, literature_reading(value, ref))
    return entries


def saved_source_entries(service, owner, research_id, *, task_id=None):
    """Find source receipts owned by this research across task boundaries."""
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        tool = func.json_extract(ArtifactRow.payload, "$.tool")
        upstream = func.json_extract(ArtifactRow.payload, "$.input.result_ref")
        base = (
            select(ArtifactRow.ref, ArtifactRow.payload)
            .join(TaskRow)
            .where(
                TaskRow.research_id == research_id,
                func.json_extract(ArtifactRow.payload, "$.status") == "ok",
            )
        )
        from grammosaic.assistant.tasks.branches import history_condition, is_branched_research

        if task_id and is_branched_research(session, research_id):
            visible = history_condition(session, session.get(TaskRow, task_id))
            base = base.where(select(EventRow.id).where(
                EventRow.task_id == ArtifactRow.task_id,
                EventRow.payload["data"]["result_ref"].as_string() == ArtifactRow.ref,
                visible,
            ).exists())
        receipts = dict(
            session.execute(
                base.where(
                    tool.in_(_DIRECT)
                    | ((tool == "evidence.result") & upstream.like("%#/data/items/%"))
                ).order_by(TaskRow.id)
            )
            .tuples()
            .all()
        )
        roots = {
            result["input"]["result_ref"].partition("#")[0]
            for result in receipts.values()
            if result["tool"] == "evidence.result"
        } - receipts.keys()
        if roots:
            receipts.update(
                session.execute(
                    base.where(tool.in_(_SEARCH), ArtifactRow.ref.in_(roots)).order_by(TaskRow.id)
                )
                .tuples()
                .all()
            )
    return source_entries(receipts)
