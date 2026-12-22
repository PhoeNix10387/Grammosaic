"""Exact workbench locations established by a successful original reading."""

import re

from grammosaic.research.objects import RecordTarget


def original_reader(target):
    """The same saved coordinates work after a view change or thread loss."""
    if (
        target["kind"] == "code"
        and target.get("artifact_name")
        and not target.get("version")
        and not target.get("column")
    ):
        return {
            "tool": "code.artifact",
            "arguments": {
                "run_id": target["id"],
                "name": target["artifact_name"],
                **{
                    k: target[k]
                    for k in ("row_indices", "selection_ids", "pointer")
                    if target.get(k)
                },
            },
        }
    return {"tool": "workspace.read", "arguments": {"part": "evidence", "target": target}}


def _under(pointer, base):
    return pointer == base or pointer.startswith(base + "/")


def _sample(sample, part, reading=None):
    from grammosaic.research.evidence_parts import SampleReading

    ref = sample.get("sample_ref")
    if not ref:
        return []
    table = sample.get("table") or {}
    focus = {"weighting": sample["weighting"]} if sample.get("weighting") else {}
    selected = sample.get("sample_reading") or reading or {}
    if not part or _under(part, "/sample_reading"):
        focus.update(selected)
        if table.get("axes"):
            focus.setdefault("axes", table["axes"])
    elif _under(part, "/selected_cell"):
        focus.update(selected)
        # Citing the whole cell is independent of the particular rate displayed.
        focus["metric"] = part.removeprefix("/selected_cell").lstrip("/") or None
    elif table.get("axes") and _under(part, "/table"):
        focus["axes"] = table["axes"]
        if loc := re.fullmatch(r"/table/cells/(\d+)(?:/([^/]+))?", part):
            point = table["cells"][int(loc[1])]
            focus.update(cell=[point["row"], point["column"]], metric=loc[2])
    elif loc := re.match(r"^/members/(\d+)(?:/(.*))?$", part):
        # A member is addressed in the full sample, never by a filtered page offset.
        if sample.get("selected_cell"):
            if not sample.get("member_indices"):
                return []
            focus["member_index"] = sample["member_indices"][int(loc[1])]
        else:
            focus["member_index"] = (sample.get("offset") or 0) + int(loc[1])
        focus["metric"] = loc[2]
    elif part in {"/count", "/language_count", "/society_count", "/total_weight"}:
        focus["metric"] = part[1:]
    return [
        RecordTarget(
            kind="common_sample", id=ref, sample_reading=SampleReading(**focus) if focus else None
        )
    ]


def _column(selection, part):
    loc = re.search(r"/selection/rows/\d+/(\d+)$", part)
    columns = selection.get("columns") or []
    return columns[int(loc[1])] if loc and int(loc[1]) < len(columns) else None


def _saved(original, pointer, kind="observation"):
    root = original.get("result_ref")
    if root and (not pointer or _under(pointer, "/data")):
        return [RecordTarget(kind=kind, id=root, pointer=pointer or "/data")]
    return []


def _definition(item, path):
    ref = item.get("measurement_ref") or {}
    if ref.get("id") and ref.get("digest"):
        return [
            RecordTarget(
                kind="measurement", id=ref["id"], version=ref["digest"], pointer=path or None
            )
        ]
    return []


def _record_content(pointer):
    if pointer in {"", "/data", "/data/value"}:
        return True
    if not pointer.startswith("/data/value/"):
        return False
    return pointer.split("/", 4)[3] in {
        "content",
        "summary",
        "text",
        "title",
        "evidence_scope",
        "qualification",
        "limitations",
        "key_comparisons",
        "judgment_kind",
        "question_uses",
    }


def selected_judgment(original, pointer):
    """Return the saved claim and, only for a selected application, its exact question."""
    data = original.get("data") or {}
    if original.get("tool") == "workspace.read":
        view = data.get("judgments")
        if view and (
            loc := re.fullmatch(
                r"/data/judgments/answers/(\d+)(?:/statement|/title|/qualification|/evidence_scope|/limitations(?:/\d+)?)?",
                pointer,
            )
        ):
            answer = view["answers"][int(loc[1])]
            return answer["record_id"], answer["question_id"]
        trace = data.get("evidence") or {}
        target = trace.get("target") or {}
        if (
            target.get("kind") == "record"
            and (trace.get("original") or {}).get("record_type") == "finding"
            and (
                pointer in {"", "/data", "/data/evidence"}
                or _under(pointer, "/data/evidence/original")
            )
        ):
            return target["id"], None
    if original.get("tool") in {"research.record.read", "research.record.save"}:
        value = data.get("value") or {}
        if value.get("record_type") == "finding" and value.get("id"):
            if loc := re.fullmatch(r"/data/value/question_uses/(\d+)(?:/.*)?", pointer):
                return value["id"], value["question_uses"][int(loc[1])]["question_id"]
            if _record_content(pointer):
                return value["id"], None
    return None, None


def cited_objects(original, pointer=""):
    tool = original.get("tool")
    data = original.get("data") or {}
    value = data.get("value") if isinstance(data, dict) else None
    if original.get("status", "ok") != "ok" or not isinstance(data, dict):
        return []
    if (
        tool == "workspace.read"
        and data.get("evidence")
        and (
            pointer in {"", "/data", "/data/evidence"} or _under(pointer, "/data/evidence/original")
        )
    ):
        return [RecordTarget.model_validate(data["evidence"]["target"])]
    if tool == "workspace.read" and data.get("judgments"):
        identity, _ = selected_judgment(original, pointer)
        if identity:
            return [RecordTarget(kind="record", id=identity)]
        return _saved(original, pointer)
    if tool == "workspace.read" and data.get("inquiry"):
        inquiry = data["inquiry"]
        if pointer in {"/data/inquiry/interest", "/data/inquiry/interest/text"}:
            event = (inquiry.get("interest") or {}).get("message_event_id")
            if event:
                return [RecordTarget(kind="message", id=str(event))]
        if loc := re.fullmatch(
            r"/data/inquiry/items/(\d+)(?:/content(?:/text|/definition)?)?", pointer
        ):
            item = inquiry["items"][int(loc[1])]
            return [RecordTarget(kind="inquiry", id=item["id"], version=str(item["version"]))]
        return _saved(original, pointer)
    if tool in {"variables.read", "variables.source", "measurement.read"}:
        if loc := re.fullmatch(r"/data/items/(\d+)/definition(/.*)?", pointer):
            found = _definition(data["items"][int(loc[1])], loc[2])
            if found:
                return found
        if isinstance(value, dict) and _under(pointer, "/data/value/definition"):
            found = _definition(value, pointer.removeprefix("/data/value/definition"))
            if found:
                return found
        return _saved(original, pointer, "measurement")
    if (tool or "").startswith(("literature.", "web.")) or tool == "research.files":
        return _saved(original, pointer, "passage")
    if not isinstance(value, dict):
        return []
    whole = pointer in {"", "/data", "/data/value"}
    args = original.get("input") or {}
    if not whole and not _under(pointer, "/data/value"):
        return []
    part = pointer.removeprefix("/data/value") if not whole else ""
    if tool in {"code.read", "code.execute"}:
        run = value.get("id")
        if (
            not run
            or args.get("run_id") not in {None, run}
            or value.get("status") not in {None, "succeeded"}
        ):
            return []
        if value.get("input_file") and (whole or part.startswith("/preview")):
            return [RecordTarget(kind="input", id=run, artifact_name=value["input_file"])]
        if part.removeprefix("/").partition("/")[0] in {"id", "research_id", "status", "run_id"}:
            return []
        return [RecordTarget(kind="code", id=run, pointer=part if part == "/stdout" else None)]
    snapshot = tool == "workspace.reference"
    if snapshot:
        kind = value.get("kind")
        address = value.get("request") or {}
        if kind == "common_sample" and (whole or _under(part, "/value")):
            return _sample(
                value.get("value") or {}, part.removeprefix("/value"), address.get("sample_reading")
            )
        if kind == "material" and part == "/measurement_reading/measurement":
            ref = (value.get("measurement_reading") or {}).get("measurement")
            if ref and ref.get("digest"):
                return [RecordTarget(kind="measurement", id=ref["id"], version=ref["digest"])]
        if kind in {"variable", "material", "literature"}:
            return _saved(
                original,
                pointer,
                "passage"
                if kind == "literature"
                else "measurement",
            )
        if kind != "code":
            return []
        run, file = address.get("run_id"), address.get("artifact_name")
    elif tool == "code.artifact":
        run, file = value.get("run_id"), value.get("name")
        if args.get("run_id", run) != run or args.get("name", file) != file:
            return []
    elif tool == "exploration.read" and _under(part, "/descriptive"):
        sample = value.get("descriptive") or {}
        if part == "/descriptive" or part in {"/descriptive/count", "/descriptive/sample_ref"}:
            return _sample(sample, part.removeprefix("/descriptive"))
        return _saved(original, pointer)
    elif tool == "exploration.sample" or (
        tool == "data.connections" and _under(part, "/summary/matched_sample")
    ):
        sample = value if tool == "exploration.sample" else value["summary"]["matched_sample"]
        if part.startswith(("/formation", "/levels", "/columns")):
            return _saved(original, pointer)
        return _sample(sample, part.removeprefix("/summary/matched_sample")) or _saved(
            original, pointer
        )
    elif tool in {"research.record.read", "research.record.save"}:
        if value.get("id") and (match := re.match(r"^/key_comparisons/(\d+)(?:/|$)", part)):
            return [RecordTarget(
                kind="record", id=value["id"], pointer="/key_comparisons/" + match[1]
            )]
        if _under(part, "/quantity_readings"):
            from grammosaic.research.quantity_readings import cited_quantities

            # A numeric fragment retains its own manifest position even when the
            # judgment cites several runs or reports the same value twice.
            return [
                RecordTarget.model_validate(q.context["target"])
                for q in cited_quantities("", original, pointer)
            ]
        if _record_content(pointer):
            targets = [RecordTarget.model_validate(t) for t in value.get("evidence_objects", [])]
            if value.get("id"):
                targets.insert(0, RecordTarget(kind="record", id=value["id"]))
            return targets
        return []
    elif tool == "research.history":
        if loc := re.fullmatch(r"/items/(\d+)(?:/text)?", part):
            event = value["items"][int(loc[1])]
            if event.get("kind") in {"message", "result"} and event.get("event_id"):
                return [RecordTarget(kind="message", id=str(event["event_id"]))]
        return _saved(original, pointer)
    elif tool in {"exploration.read", "data.read", "data.connections", "workspace.read"}:
        if (
            tool == "workspace.read"
            and value.get("evidence", {}).get("target")
            and (not part or _under(part, "/evidence/original"))
        ):
            return [RecordTarget.model_validate(value["evidence"]["target"])]
        return _saved(original, pointer)
    else:
        return []
    if not run or not file:
        return []
    target = dict(kind="code", id=run, artifact_name=file)
    if value.get("comparison") and _under(part, "/comparison"):
        # One aligned change concerns two items, potentially at different
        # original positions. A field of a specific side can name just one.
        change = re.match(r"^/comparison/shared/(\d+)(?:/|$)", part)
        if not change:
            return _saved(original, pointer)
        rows = value["comparison"]["shared"]
        index = int(change[1])
        if index >= len(rows):
            return []
        names = ("before_target", "after_target")
        if match := re.fullmatch(
            r"/comparison/shared/\d+/(?:values_changed|definitions_changed)/[^/]+/(before|after)(?:/.*)?",
            part,
        ):
            names = (match[1] + "_target",)
        return [RecordTarget.model_validate(rows[index][key]) for key in names]
    if value.get("results") and (whole or _under(part, "/results")):
        items = value["results"].get("items") or []
        loc = re.match(r"^/results/items/(\d+)(?:/|$)", part)
        if loc:
            items = items[int(loc[1]) : int(loc[1]) + 1]
        # The page may be a reordered subset. Its local index is not a file index.
        if loc or (not part or part in {"/results", "/results/items"}):
            addressed = [
                RecordTarget.model_validate(row["record_target"])
                for row in items
                if row.get("record_target") and (loc or "values" in row)
            ]
            if addressed:
                return addressed
        return [RecordTarget(**target)]
    if "part" in value and value.get("pointer") and (whole or _under(part, "/part")):
        return [RecordTarget(**target, pointer=value["pointer"] + part.removeprefix("/part"))]
    marks = (value.get("visual_selection") or {}).get("items") or []
    rows = (value.get("selection") or {}).get("row_indices") or []
    if marks and (whole or _under(part, "/visual_selection")):
        loc = re.match(r"^/visual_selection/items/(\d+)(?:/|$)", part)
        selected = marks[int(loc[1]) : int(loc[1]) + 1] if loc else marks
        source_at = re.match(r"^/visual_selection/items/\d+/sources/(\d+)(?:/|$)", part)
        if source_at and selected:
            sources = selected[0].get("sources", [])
            n = int(source_at[1])
            if n >= len(sources):
                return []
            origin = sources[n]["reference"]
            indices = origin.get("row_indices") or []
            row_at = re.search(r"/selection/(?:rows|row_indices)/(\d+)(?:/|$)", part)
            if row_at:
                i = int(row_at[1])
                indices = indices[i : i + 1]
            if indices:
                return [
                    RecordTarget(
                        kind="code",
                        id=origin["run_id"],
                        artifact_name=origin["artifact_name"],
                        row_indices=indices,
                        column=_column(sources[n].get("selection") or {}, part),
                    )
                ]
        return (
            [RecordTarget(**target, selection_ids=[m["id"] for m in selected])] if selected else []
        )
    if rows and (whole or _under(part, "/selection")):
        loc = re.match(r"^/selection/(?:rows|row_indices)/(\d+)(?:/|$)", part)
        selected = rows[int(loc[1]) : int(loc[1]) + 1] if loc else rows
        return (
            [RecordTarget(**target, row_indices=selected, column=_column(value["selection"], part))]
            if selected
            else []
        )
    if whole or _under(part, "/content") or _under(part, "/fields"):
        return [RecordTarget(**target)]
    return []
