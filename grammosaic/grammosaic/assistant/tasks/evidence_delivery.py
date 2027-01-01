"""Join archived model inputs to immutable tool receipts. Never infer use or adoption."""

import csv
import io
import json
import zlib
from pathlib import PurePosixPath

from sqlalchemy import select

from grammosaic.research.artifact_csv import csv_records
from grammosaic.research.evidence_readings import original_evidence_location
from grammosaic.research.passages import returned_passages, source_units, split_span
from grammosaic.research.table_locations import upload_row_indices
from grammosaic.storage.workspace import ArtifactRow, CodeRunRow, EventRow, ModelRequestRow, TaskRow


def _object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return {}
    return value if isinstance(value, dict) else {}


def _receipts(messages, *, objects=None):
    """Only host envelopes. Never interpret JSON in user messages, tool data or cells."""
    if isinstance(messages, dict):  # Native callback
        yield from messages.get("results", ())
        messages = messages.get("updates", ())
    for message in messages or ():
        if not isinstance(message, dict):
            continue
        if message.get("type") == "function_call_output":
            yield _object(message["output"])
            continue
        content = message.get("content")
        if message.get("role") in {"developer", "user"} and isinstance(content, list):
            # ReadSegment attaches the retired tool exchanges after the user text.
            for part in content[1:]:
                for item in _object(part.get("text")).get("workbench_readings", ()):
                    if "receipt" in item:
                        yield item["receipt"]
        if message.get("role") != "developer":
            continue
        body = _object(content)
        if "result_ref" in body:
            yield body
        for key in ("original_task_operation_receipts", "completed_operations"):
            for entry in body.get(key, ()):
                yield entry["outcome"]
        frame = body.get("research_context", body.get("replace", body))
        yield from frame.get("requested_reads") or ()
        if objects is not None:
            objects.extend(frame.get("object_readings") or ())
        for patch in body.get("research_state_changes", ()):
            if patch["path"] == ["requested_reads"]:
                yield from patch.get("upsert", patch.get("value")) or ()
            if objects is not None and patch["path"] == ["object_readings"]:
                objects.extend(patch.get("upsert", patch.get("value")) or ())


def bind_receipts(emit, handles):
    """Archive the aliases used in this request before the thread can change them."""

    def record(kind, data, **kwargs):
        if kind in {"model_started", "native_feedback"} and data.get("review_id") is None:
            bindings = {}
            for entry in _receipts(data["input"]):
                alias = entry.get("result_ref") if isinstance(entry, dict) else None
                if isinstance(alias, str) and alias in handles.locations:
                    bindings[alias] = handles.locations[alias]
            if bindings:
                data = {**data, "receipt_refs": bindings}
        return emit(kind, data, **kwargs)

    return record


def _fields(obj, *keys):
    return {key: obj[key] for key in keys if obj.get(key) is not None}


def _at(value, path):
    for key in path.strip("/").split("/") if path else ():
        if isinstance(value, dict):
            value = value.get(key)
        elif isinstance(value, list) and key.isdecimal() and int(key) < len(value):
            value = value[int(key)]
        else:
            return None
    return value


def _format(name):
    suffix = PurePosixPath(name or "").suffix.lower().lstrip(".")
    return "tsv" if suffix == "tab" else suffix


def _chart_ranges(reading):
    """A whole chart can carry the plotted columns directly in the host context."""
    if reading.get("kind") != "code":
        return
    for mark in (reading.get("selected_marks") or {}).get("items", ()):
        for source in mark.get("sources", ()):
            if source.get("plotted_values"):
                # A screen-only selection omits the original row positions.
                yield dict(
                    kind="chart_values", **_fields(source, "run_id", "artifact_name", "sha256")
                )
    table = reading.get("table_read") or {}
    if table.get("tool") != "code.artifact" or not reading.get("y_range"):
        return
    args = table["arguments"]
    run, name = args["run_id"], args["name"]
    identity = dict(
        run_id=run, artifact_name=name, table_format=_format(name),
        column_count=table["column_count"], total_rows=reading["plotted_rows"],
    )
    columns = table.get("source_columns")
    if not columns:
        yield dict(identity, kind="chart_values")
        return
    y = reading["encoding"]["y"]
    yield dict(identity, kind="table_summary", column_indices=[columns.index(y)])
    plotted = reading.get("all_plotted_values")
    if plotted and len(plotted["rows"]) == reading["plotted_rows"]:
        # ResolvedCodeView preserves every source record in original order.
        yield dict(
            identity, kind="table", row_indices=list(range(len(plotted["rows"]))),
            column_indices=[columns.index(key) for key in plotted["columns"]],
        )


def _table(table, visible, target, identity, *, upload=False, detail=False):
    """Match literal cells by position, including omitted or individually deferred cells."""
    rows = table.get("rows")
    if not isinstance(rows, list):
        return
    indices = upload_row_indices(table, len(rows)) if upload else table.get("row_indices")
    if not indices or len(indices) != len(rows):
        return
    if detail:
        identity = {**identity, "column_count": len(table.get("columns") or [])}
        if fmt := table.get("format") or _format(identity.get("artifact_name")):
            identity["table_format"] = fmt
        total = (table.get("lookup") or {}).get("source_rows", table.get("total_rows"))
        if total is not None:
            identity["total_rows"] = total
    groups = {}
    for i, row in enumerate(rows):
        if not isinstance(row, list):
            continue
        row_path = f"{target}/rows/{i}"
        cells = visible(row_path)
        if isinstance(cells, list):
            positions = tuple(j for j, (x, y) in enumerate(zip(row, cells, strict=False)) if x == y)
        else:
            positions = tuple(
                j for j, x in enumerate(row) if x is not None and visible(f"{row_path}/{j}") == x
            )
        if positions:
            groups.setdefault(positions, []).append(indices[i])
    for columns, selected in groups.items():
        yield dict(identity, kind="table", row_indices=selected, column_indices=list(columns))


def _csv_projection(content, shown, identity):
    """Logical CSV records for literal whole files, never for a preview or a directory."""
    identity = {**identity, "table_format": "csv"}
    reader = csv_records(io.StringIO(content.removeprefix("\ufeff"), newline=""))
    try:
        columns = next(reader, [])
        if isinstance(shown, dict):
            # Some explicit /content reads still return an overview. A range
            # can disclose extrema without displaying a single identifiable row.
            count = shown.get("row_count")
            if shown.get("columns") == columns and type(count) is int:
                bounds = shown.get("numeric_column_ranges") or {}
                yield dict(
                    identity, kind="table_summary", column_count=len(columns), total_rows=count,
                    column_indices=[i for i, name in enumerate(columns) if name in bounds],
                )
        elif shown == content:
            count = 0
            for row in reader:
                if len(row or [""]) != len(columns):
                    return
                count += 1
            yield dict(
                identity, kind="table", full_table=True, column_count=len(columns),
                total_rows=count, row_indices=list(range(count)),
                column_indices=list(range(len(columns))),
            )
    except csv.Error:
        # A malformed CSV remains a text reading.
        return


def _project_ranges(value, visible, *, detail):
    if (
        (member := value.get("member"))
        and (text := value.get("text"))
        and (visible("/data/value/text") == text)
    ):
        identity = dict(
            project_id=value["project"]["id"],
            revision=value["project"]["revision"],
            path=member["path"],
            sha256=member["sha256"],
        )
        start = value["offset"]
        yield dict(identity, kind="project_text", start=start, end=start + len(text))
        if (
            detail and _format(member["path"]) == "csv" and value["offset"] == 0
            and value.get("next_offset") is None and len(text.encode()) == member.get("size")
        ):
            yield from _csv_projection(text, text, identity)
    for i, hit in enumerate(value.get("results", ())):
        for side in ("before", "after") if hit.get("kind") == "diff" else (None,):
            part = hit.get(side) if side else hit
            target = f"/data/value/results/{i}" + (f"/{side}" if side else "")
            if (
                part
                and part.get("text")
                and visible(target + "/text") == part["text"]
                and part["end"] - part["offset"] == len(part["text"])
            ):
                revision = "base_revision" if side == "before" else "revision"
                yield dict(
                    kind="project_text",
                    project_id=value["project_id"],
                    revision=value[revision],
                    path=hit["path"],
                    sha256=part["sha256"],
                    start=part["offset"],
                    end=part["end"],
                )


def _marks(saved, visible, identity, *, detail):
    """A plotted axis can show a value while the rest of its source row stays hidden."""
    root = "/data/value/visual_selection/items"
    marks = [
        item["id"] for i, item in enumerate(saved["items"])
        if visible(f"{root}/{i}/id") == item["id"]
    ]
    if marks:
        yield dict(identity, kind="marks", selection_ids=marks)
    for i, item in enumerate(saved["items"]):
        for j, original in enumerate(item["sources"]):
            target = f"{root}/{i}/sources/{j}"
            view = visible(target) or {}
            table = original["selection"]
            columns = table["columns"]
            ref = original["reference"]
            location = dict(
                sha256=original.get("sha256"), mark=item["id"],
                **_fields(ref, "run_id", "artifact_name"),
            )
            if detail:
                location["column_count"] = len(columns)
                upload = ref.get("upload") or {}
                if upload:
                    location["upload_id"] = upload["file_id"]
                if fmt := _format(upload.get("filename") or ref.get("artifact_name")):
                    location["table_format"] = fmt
            if not (values := view.get("plotted_values")):
                # The plot offers a separate reader for the source table or a single cell.
                if detail:
                    yield from _table(table, visible, target + "/selection", location, detail=True)
                continue
            if not all(columns.count(k) == 1 for k in view["columns"]):
                continue
            indices = [columns.index(k) for k in view["columns"]]
            if values == [[row[j] for j in indices] for row in table["rows"]]:
                yield dict(
                    location, kind="table", column_indices=indices, row_indices=table["row_indices"]
                )


def _input_preview(item, visible, target):
    """Frozen-input previews index a few literal fields by position. A mount has none."""
    preview = item.get("preview") or {}
    rows = preview.get("first_rows")
    if not rows or not item.get("sha256") or item.get("format") not in {"csv", "tsv"}:
        return
    for i, row in enumerate(rows):
        indices = [
            int(key) for key, cell in row.items()
            if isinstance(cell, str) and visible(f"{target}/preview/first_rows/{i}/{key}") == cell
        ]
        if indices:
            yield dict(
                kind="table", sha256=item["sha256"], table_format=item["format"],
                column_count=preview["column_count"], row_indices=[i], column_indices=indices,
            )


def _ranges(original, shown, pointer, *, detail=False):
    tool = original["tool"]
    value = _at(original, "/data/value") or {}
    if not isinstance(value, dict):
        return
    base = "/data/value"
    path, span = split_span(pointer)

    def visible(target):
        if path == target:
            return shown
        if target.startswith(path + "/"):
            return _at(shown, target[len(path) :])
        return None

    page = visible(base) if isinstance(visible(base), dict) else {}
    source = value.get("source") if isinstance(value.get("source"), dict) else {}
    file = value.get("file") or {}
    identity = _fields(source, "work_id", "document_id", "file_sha256", "sha256", "upload_id")
    if isinstance(file, dict) and file.get("id"):
        identity.update(upload_id=file["id"], sha256=file.get("sha256"))
    if tool == "workspace.read":
        trace = _at(original, "/data/evidence") or {}
        target = trace.get("target") or {}
        record = trace.get("original") or {}
        identity = _fields(record, "sha256")
        if target.get("kind") == "code":
            identity.update(run_id=target["id"], artifact_name=target.get("artifact_name"))
        elif target.get("kind") == "upload":
            identity.update(upload_id=target["id"])
            if detail and (fmt := _format(record.get("filename"))):
                identity["table_format"] = fmt
        elif target.get("kind") == "knowledge" and detail:
            identity.update(edition_id=target["id"], table_format="csv")
        else:
            return
        yield from _table(
            record.get("table") or {}, visible, "/data/evidence/original/table", identity,
            detail=detail,
        )
    elif tool == "evidence.page" and page.get("page_image") and value.get("page_image"):
        image = value["page_image"]
        source = image["source"]
        location = {}
        if detail and source.get("kind") in {"upload", "artifact"}:
            location["sha256"] = image["version"]
            if source["kind"] == "upload":
                location["upload_id"] = source["id"]
            else:
                location.update(run_id=source["id"], artifact_name=source["artifact_name"])
        yield dict(
            kind="image",
            **location,
            **_fields(image, "source", "version", "page", "region", "permission_required"),
        )
    elif tool == "project.inspect" or tool == "research.files" and value.get("project"):
        yield from _project_ranges(value, visible, detail=detail)
    elif tool == "research.files" and "rows" in value:
        identity.update(_fields(value, "sheet"))
        yield from _table(value, visible, base, identity, upload=True, detail=detail)
        if detail and (flags := page.get("page_boolean_literals")):
            columns = value.get("columns") or []
            if value.get("format"):
                identity["table_format"] = value["format"]
            yield dict(
                identity, kind="table_summary", column_count=len(columns),
                column_indices=[i for i, name in enumerate(columns) if name in flags],
                **_fields(page, "page_rows", "total_rows"),
            )
    elif tool == "research.files" and value.get("text"):
        start, end = span or (0, len(value["text"]))
        if visible(base + "/text") == value["text"][start:end]:
            yield dict(
                identity,
                kind="text",
                pointer=base + "/text",
                start=start,
                end=end,
                **_fields({**source, **value}, "page", "passage_id"),
                **_fields(source, "line_start", "line_end"),
            )
    elif tool in {"code.artifact", "workspace.reference"}:
        if tool == "workspace.reference":
            request = value.get("request") or {}
            if value.get("kind") == "upload":
                identity.update(upload_id=request.get("file_id"), sha256=request.get("sha256"))
                if detail and (fmt := (value.get("header") or {}).get("format")):
                    identity["table_format"] = fmt
            elif value.get("kind") == "code":
                identity.update(
                    run_id=request.get("run_id"), artifact_name=request.get("artifact_name")
                )
                for item in value["value"].get("artifacts", ()):
                    if item["name"] == identity["artifact_name"]:
                        identity.update(_fields(item, "sha256"))
            else:
                return
        else:
            identity.update(_fields(value, "run_id", "sha256"), artifact_name=value.get("name"))
        table = value.get("selection") or {}
        yield from _table(table, visible, base + "/selection", identity, detail=detail)
        text = visible(base + "/content") or page.get("content_preview")
        if (
            detail and isinstance(value.get("content"), str)
            and (identity.get("artifact_name") or "").lower().endswith(".csv")
        ):
            yield from _csv_projection(value["content"], text or page, identity)
        if isinstance(text, str) and text and (value.get("content") or "").startswith(text):
            yield dict(identity, kind="text", start=0, end=len(text))
        if selection := value.get("visual_selection"):
            yield from _marks(selection, visible, identity, detail=detail)
        if detail and (directory := value.get("marks")):
            # A mark search includes literal values but omits original row positions.
            for i, mark in enumerate(directory["items"]):
                if mark["values"] and visible(f"{base}/marks/items/{i}/values") == mark["values"]:
                    yield dict(
                        kind="chart_values",
                        **_fields(directory["source"], "run_id", "artifact_name"),
                    )
                    break
    elif tool in {"code.execute", "code.read"}:
        if detail and value.get("id"):
            if value.get("input_file"):
                yield from _input_preview(value, visible, base)
            for i, item in enumerate(value.get("resolved_files") or ()):
                yield from _input_preview(item, visible, f"{base}/resolved_files/{i}")
            if value.get("status") and visible(base + "/status") == value["status"]:
                yield dict(kind="run_status", run_id=value["id"], status=value["status"])
            cases = [
                i for i, case in enumerate(value.get("case_results") or ())
                if visible(f"{base}/case_results/{i}/status") == case["status"]
            ]
            if cases:
                yield dict(kind="case_status", run_id=value["id"], case_indices=cases)
        logs = (value.get("environment") or {}).get("log_files") or {}
        for channel in ("stdout", "stderr"):
            if (
                channel not in logs and value.get("id") and value.get(channel)
                and visible(base + "/" + channel) == value[channel]
            ):
                yield dict(
                    kind="run_text", run_id=value["id"], text_field=channel,
                    characters=len(value[channel]), offset_bytes=0,
                )
        if (
            value.get("text_field")
            and value.get("text")
            and (visible(base + "/text") == value["text"])
        ):
            yield dict(
                kind="run_text",
                characters=len(value["text"]),
                **_fields(value, "run_id", "text_field", "start_line", "offset_bytes"),
            )
        for i, table in enumerate(value.get("saved_tables") or ()):
            target = base + f"/saved_tables/{i}"
            identity = dict(run_id=value["id"], artifact_name=table["name"], sha256=table["sha256"])
            if detail:
                identity["total_rows"] = len(table["rows"])
            yield from _table(table, visible, target, identity, detail=detail)
    elif tool == "evidence.find_passages":
        for index, (ref, where, text) in enumerate(returned_passages(original, pointer)):
            if visible(base + f"/passages/{index}/text") == text:
                yield dict(
                    kind="text",
                    source_ref=ref,
                    **_fields(where, "page", "page_start", "character_start", "character_end"),
                )
    else:
        for unit in source_units(original, within=path) or ():
            start, end = span or (0, len(unit.text))
            if unit.text and unit.text[start:end] == visible(unit.path):
                yield dict(
                    identity,
                    kind="text",
                    pointer=unit.path,
                    start=start,
                    end=end,
                    **_fields(unit.location, "page", "page_start", "pages", "passage_id", "id"),
                )


_READERS = {
    "code.artifact",
    "code.read",
    "code.execute",
    "workspace.reference",
    "workspace.read",
    "project.inspect",
    "research.files",
    "evidence.page",
    "evidence.find_passages",
    "web.fetch",
    "literature.read",
    "literature.contents",
    "literature.web",
    "literature.quote",
}


def _reading(entry, refs, lookup, *, detail=False):
    if not isinstance(entry, dict) or entry.get("status") != "ok":
        return
    if entry.get("tool") not in _READERS and entry.get("tool") != "evidence.result":
        return
    alias = entry.get("result_ref")
    if not isinstance(alias, str):
        if detail:
            raise ValueError("Unidentified receipt")
        return
    ref = refs.get(alias, alias)
    saved = lookup(ref)
    if not saved or saved.get("tool") != entry.get("tool"):
        if detail:
            raise ValueError("Missing or incompatible receipt")
        return
    original, target = original_evidence_location(
        saved, lambda key: lookup(key, upstream=True), describe_saved=True
    )
    if detail and not original:
        raise ValueError("Missing source receipt")
    if not original or original.get("tool") not in _READERS:
        return
    if original["tool"] == "workspace.read" and not _at(original, "/data/evidence/original/table"):
        return
    pointer = target.partition("#")[2]
    shown = entry
    if saved["tool"] == "evidence.result":
        shown = _at(entry, "/data/value")
        if not pointer and isinstance(shown, dict) and "data" not in shown:
            pointer = "/data/value"
    return {
        "result_ref": ref,
        "tool": saved["tool"],
        "source_ref": target,
        "ranges": list(_ranges(original, shown, pointer, detail=detail)),
    }


def _status(event, reading, callback_id):
    if any(r.get("permission_required") for r in reading["ranges"]):
        return "not_sent"
    data = (event or {}).get("data", {})
    if not event or not event["kind"].endswith("_completed"):
        return data.get("outcome", "unknown")
    metrics = data.get("metrics") or {}
    if callback_id is not None:
        sent = metrics.get("codex_feedback_ids")
        if sent is not None and callback_id not in sent:
            return "not_sent"
        if sent is None:
            return "unknown"
    if metrics.get("codex_interrupted"):
        return "unknown"
    if any(r["kind"] == "image" for r in reading["ranges"]):
        ref = reading["source_ref"].partition("#")[0]
        if ref in metrics.get("codex_image_refs", ()):
            return "delivered"
        if ref in metrics.get("codex_image_omissions", {}) or metrics.get("codex_image_count") == 0:
            return "not_sent"
        return "unknown"
    return "delivered"


def audit(session, research_id, task_id, *, through_event_id=None, gaps=None):
    """A successful request confirms the projected receipt only, never the saved body.

    A decision may occur inside a native turn. Its final transport record can
    confirm earlier feedback, but cannot introduce any later inputs.
    """
    starts = {"model_started", "native_feedback"}
    ends = {"model_completed", "model_failed", "late_model_completed", "late_model_failed"}
    detail = through_event_id is not None
    kind = EventRow.payload["kind"].as_string()
    inputs = kind.in_(starts | {"evidence_inherited"})
    if detail:
        inputs &= EventRow.id <= through_event_id
    events = session.execute(
        select(EventRow.id, EventRow.generation, EventRow.payload)
        .where(
            EventRow.task_id == task_id, inputs | kind.in_(ends),
            # The original review request is archived separately from evidence
            # delivered to the assistant on this branch.
            EventRow.payload["data"]["review_id"].as_string().is_(None),
        )
        .order_by(EventRow.id)
    ).all()
    outcomes = {
        (generation, event["data"]["call_id"]): (event_id, event)
        for event_id, generation, event in events
        if event["kind"] in ends and event["data"].get("call_id")
    }

    inherited = {}
    digests = {}

    def identify_outputs(ranges):
        # A host-rendered chart can give only the immutable output address.
        # A later replacement has its own address. Never read its current bytes.
        for part in ranges:
            if part.get("sha256") or not (name := part.get("artifact_name")):
                continue
            run = part.get("run_id")
            if run not in digests:
                artifacts = session.scalar(select(CodeRunRow.payload["artifacts"]).where(
                    CodeRunRow.id == run, CodeRunRow.research_id == research_id,
                ))
                digests[run] = {
                    a["name"]: a.get("sha256") for a in artifacts or () if a.get("name")
                }
            if sha := digests[run].get(name):
                part["sha256"] = sha

    def gap(reason):
        if gaps is not None:
            gaps.append({"event_id": event_id, "reason": reason})

    def lookup(ref, *, upstream=False):
        row = session.get(ArtifactRow, (task_id, ref))
        if not row and (origin := inherited.get((generation, ref))):
            row = session.get(ArtifactRow, (origin, ref))
        if not row and upstream and detail:
            # evidence.result can reopen an older original by immutable address
            # outside the task's inherited reads. Only the new projection counts.
            row = session.scalar(
                select(ArtifactRow)
                .join(TaskRow, TaskRow.id == ArtifactRow.task_id)
                .join(EventRow, EventRow.task_id == TaskRow.id)
                .where(
                    TaskRow.research_id == research_id,
                    TaskRow.payload["withdrawn"].as_boolean().is_not(True),
                    ArtifactRow.ref == ref,
                    EventRow.id < event_id,
                    EventRow.payload["kind"].as_string() == "tool_completed",
                    EventRow.payload["data"]["result_ref"].as_string() == ref,
                )
                .limit(1)
            )
        return row.payload if row else None

    results = []
    for event_id, generation, event in events:
        if event["kind"] == "evidence_inherited":
            # A parent can supply a frozen original for a new read. Its requests
            # never count as delivery on this branch.
            origin = session.get(TaskRow, event["data"]["from_task"])
            if origin and origin.research_id == research_id and not origin.payload.get("withdrawn"):
                for ref in event["data"]["result_refs"]:
                    inherited[generation, ref] = origin.id
            continue
        if event["kind"] not in starts:
            continue
        data = event["data"]
        call = data.get("call_id")
        end_id, end = outcomes.get((generation, call), (None, None))
        try:
            request = data
            if data.get("request_archive") == "zlib-json-v1":
                archive = session.get(ModelRequestRow, event_id)
                if not archive:
                    gap("missing_request")
                    continue
                request = json.loads(zlib.decompress(archive.compressed))
            if not isinstance(request.get("input"), (dict, list)):
                gap("missing_request")
                continue
            objects = []
            entries = list(_receipts(request["input"], objects=objects if detail else None))
        except (zlib.error, ValueError, KeyError, AttributeError, TypeError, RecursionError):
            gap("invalid_request")
            continue
        readings = []
        for obj in objects:
            try:
                if ranges := list(_chart_ranges(obj)):
                    readings.append({"source": "object_readings", "ranges": ranges})
            except (ValueError, KeyError, AttributeError, TypeError):
                gap("unresolved_chart")
        for entry in entries:
            try:
                reading = _reading(entry, request.get("receipt_refs", {}), lookup, detail=detail)
            except (ValueError, KeyError, AttributeError, TypeError, IndexError, RecursionError):
                gap("unresolved_receipt")
                continue
            if reading:
                readings.append(reading)
        for reading in readings:
            if detail:
                identify_outputs(reading["ranges"])
            results.append(
                {
                    "event_id": event_id,
                    "generation": generation,
                    "call_id": call,
                    "outcome_event_id": end_id,
                    **_fields(data, "callback_id", "source"),
                    **reading,
                    "status": _status(end, reading, data.get("callback_id")),
                }
            )
    return results
