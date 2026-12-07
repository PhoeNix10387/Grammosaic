"""Exact workbench locations established by a successful original reading."""

import re

from grammosaic.research.objects import RecordTarget


_RESULT_METADATA = {
    "input", "id", "result_id", "content_result_id", "run_id", "research_id",
    "created_at", "status", "version", "read_only", "new_calculation",
    "authorization_record_matches_input", "quantity_semantics", "changes_relationship_model",
}


def _under(pointer, base):
    return pointer == base or pointer.startswith(base + "/")


def cited_objects(original, pointer=""):
    tool = original.get("tool")
    data = original.get("data") or {}
    value = data.get("value")
    if original.get("status", "ok") != "ok" or not isinstance(value, dict):
        return []
    whole = pointer in {"", "/data", "/data/value"}
    args = original.get("input") or {}
    if tool == "analysis.result" and (whole or _under(pointer, "/data/findings")
            or _under(pointer, "/data/value") and pointer.split("/")[3] not in _RESULT_METADATA):
        bound = (data.get("binding") or {}).get("analysis_result")
        requested = args.get("result_id")
        if bound and requested and bound != requested:
            return []
        identity = bound or requested
        return [RecordTarget(kind="result", id=identity)] if identity else []
    if not whole and not _under(pointer, "/data/value"):
        return []
    part = pointer.removeprefix("/data/value") if not whole else ""
    if tool == "analysis.input" and (whole or _under(part, "/value")):
        job = value.get("job") or {}
        if job.get("id") and job["id"] == args.get("input_job_id") and job.get("kind") == "input":
            return [RecordTarget(kind="job", id=job["id"])]
        return []
    if tool in {"code.read", "code.execute"}:
        run = value.get("id")
        if not run or args.get("run_id") not in {None, run} or value.get("status") not in {None, "succeeded"}:
            return []
        if part.removeprefix("/").partition("/")[0] in {"id", "research_id", "status", "run_id"}:
            return []
        return [RecordTarget(kind="code", id=run)]
    snapshot = tool == "workspace.reference"
    if snapshot:
        kind = value.get("kind")
        address = value.get("request") or {}
        if kind == "common_sample" and (whole or _under(part, "/value")):
            sample = (value.get("value") or {}).get("sample_ref")
            return [RecordTarget(kind="common_sample", id=sample)] if sample else []
        if kind != "code":
            return []
        run, file = address.get("run_id"), address.get("artifact_name")
    elif tool == "code.artifact":
        run, file = value.get("run_id"), value.get("name")
        if args.get("run_id", run) != run or args.get("name", file) != file:
            return []
    elif tool == "exploration.sample" or (
        tool == "data.connections" and _under(part, "/summary/matched_sample")
    ):
        sample = value if tool == "exploration.sample" else value["summary"]["matched_sample"]
        ref = sample.get("sample_ref")
        return [RecordTarget(kind="common_sample", id=ref)] if ref else []
    elif tool in {"research.record.read", "research.record.save"} and (whole or part in {"/content", "/summary", "/text"}):
        return [RecordTarget.model_validate(t) for t in value.get("evidence_objects", [])]
    else:
        return []
    if not run or not file:
        return []
    marks = (value.get("visual_selection") or {}).get("items") or []
    rows = (value.get("selection") or {}).get("row_indices") or []
    target = dict(kind="code", id=run, artifact_name=file)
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
                indices = indices[i:i+1]
            if indices:
                return [RecordTarget(kind="code", id=origin["run_id"],
                                     artifact_name=origin["artifact_name"], row_indices=indices)]
        return [RecordTarget(**target, selection_ids=[m["id"] for m in selected])] if selected else []
    if rows and (whole or _under(part, "/selection")):
        loc = re.match(r"^/selection/(?:rows|row_indices)/(\d+)(?:/|$)", part)
        selected = rows[int(loc[1]) : int(loc[1]) + 1] if loc else rows
        return [RecordTarget(**target, row_indices=selected)] if selected else []
    if whole or _under(part, "/content") or _under(part, "/fields"):
        return [RecordTarget(**target)]
    return []
