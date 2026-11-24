"""Per-source access in the selected discussion history. Original texts stay in their receipts."""

from collections import defaultdict

from sqlalchemy import func, select

from grammosaic.app.storage import ArtifactRow


def _saved_readings(session, events):
    """Read only the original identity, reading scope and location from successful receipts."""
    refs_by_task = defaultdict(set)
    for event in events:
        data = event.payload["data"]
        if (
            event.payload["kind"] in {"tool_completed", "evidence_reused"}
            and data.get("tool")
            in {"web.fetch", "literature.read", "literature.contents", "literature.quote"}
            and data.get("status") == "ok"
            and data.get("result_ref")
        ):
            refs_by_task[event.task_id].add(data["result_ref"])
    p = ArtifactRow.payload
    paths = {
        "url": "$.data.value.url",
        "title": "$.data.value.title",
        "source_url": "$.data.value.source.url",
        "source_title": "$.data.value.source.title",
        "document_id": "$.data.value.source.document_id",
        "work_id": "$.data.value.source.work_id",
        "scope": "$.data.value.reading_scope",
        "saved_scope": "$.data.value.reading.scope",
        "view": "$.input.view",
        "offset": "$.data.value.offset",
        "identity": "$.input.identity",
        "source_ref": "$.input.source_ref",
        "release": "$.resource_versions.literature",
    }
    result = {}
    for task, refs in refs_by_task.items():
        rows = session.execute(
            select(
                ArtifactRow.ref,
                *(func.json_extract(p, path).label(name) for name, path in paths.items()),
                func.json_array_length(p, "$.data.value.units").label("unit_count"),
            ).where(ArtifactRow.task_id == task, ArtifactRow.ref.in_(refs))
        ).mappings()
        result.update({(task, row["ref"]): row for row in rows})
    return result


def project_access(session, events):
    saved = _saved_readings(session, events)
    pending = defaultdict(list)
    pages, documents, covered = {}, {}, set()
    for event in events:
        kind, data = event.payload["kind"], event.payload["data"]
        tool = data.get("tool")
        if tool not in {"web.fetch", "literature.read", "literature.contents", "literature.quote"}:
            continue
        key = event.task_id, event.generation
        if kind == "tool_started" and tool == "web.fetch":
            # Without a call identity, overlapping starts cannot be paired reliably.
            outstanding = pending[key]
            if outstanding:
                outstanding[:] = [None] * (len(outstanding) + 1)
            else:
                outstanding.append((data.get("arguments") or {}).get("url"))
            continue
        if kind not in {"tool_completed", "evidence_reused"}:
            continue
        arguments = pending[key] if tool == "web.fetch" and kind == "tool_completed" else []
        url = arguments[0] if len(arguments) == 1 else None
        if arguments:
            arguments.pop(0)
        if data.get("status") == "error" and url:
            error = data.get("error") or {}
            code = error.get("code")
            msg = error.get("message", "")
            # Earlier releases classified a fetch HTTP 404 as invalid_input.
            outcome = (
                "page_unavailable"
                if code == "page_unavailable" or "HTTP 404" in msg or "HTTP 410" in msg
                else "temporary_failure"
                if "Temporary web retrieval failure" in msg or "connection failed" in msg
                else code or "unavailable"
            )
            entry = pages.setdefault(url, {"url": url})
            state = entry.setdefault("failed_attempts", {})
            state[outcome] = state.get(outcome, 0) + 1
            entry.update(
                last_access=outcome,
                last_failure_event={"task_id": event.task_id, "event_id": event.id},
            )
            covered.add(event.id)
            continue
        row = saved.get((event.task_id, data.get("result_ref")))
        if row is None:
            continue
        url = row["url"] or row["source_url"]
        if url:
            entry = pages.setdefault(url, {"url": url})
            title = row["title"] or row["source_title"]
            if title:
                entry["title"] = title
            scope = row["scope"] or row["saved_scope"] or "saved_page_response"
            if tool == "web.fetch":
                entry["last_access"] = scope
            # A later title or failed visit cannot erase previously returned page text.
            ref = row["source_ref"] or row["ref"]
            readings = entry.setdefault("reads", {})
            if ref not in readings.values():
                readings[scope] = ref
        elif row["document_id"]:
            doc_key = row["work_id"], row["document_id"], row["release"]
            entry = documents.setdefault(
                doc_key,
                {
                    "work_id": row["work_id"],
                    "document_id": row["document_id"],
                    "title": row["source_title"],
                    "release": row["release"],
                    "reads": {},
                },
            )
            scope = row["view"] or (
                "quotation" if tool == "literature.quote" else "selected_passage"
            )
            reading = {"scope": scope, "ref": row["ref"]}
            if row["offset"] is not None:
                reading["offset"] = row["offset"]
            if row["unit_count"] is not None:
                reading["units"] = row["unit_count"]
            if row["identity"]:
                reading["identity"] = row["identity"]
            entry["reads"][row["ref"]] = reading
    if not pages and not documents:
        return None, covered
    return {
        "kind": "source_access_history",
        "historical_context_only": True,
        "web_pages": list(pages.values()),
        "library_documents": [
            {**doc, "reads": list(doc["reads"].values())} for doc in documents.values()
        ],
        "meaning": "Earlier access to these exact documents or URLs. A returned page may be a landing page "
        "or an excerpt; verify the passage for the claim. A failed address supplies no text. "
        "Open the saved reading with evidence.result. For a passage index, select the section and read the relevant original text to verify the claim. When available evidence answers part of the request, deliver it and identify "
        "which specific claim still needs unavailable original text.",
    }, covered
