"""Bind a long, saved row selection before normal artifact argument validation."""

from .types import ToolFailure


def allow_selection(schema):
    """Offer the same argument at the file reader and on a mounted input."""
    schema["properties"]["row_indices"]["anyOf"].append(
        {
            "type": "object",
            "properties": {"selection_ref": {"type": "string"}},
            "additionalProperties": False,
            "required": ["selection_ref"],
            "description": "Copy the supplied row selection for this exact saved table.",
        }
    )


def resolve_selection(tools, ctx, file, filename):
    if not isinstance(file, dict) or not isinstance(selector := file.get("row_indices"), dict):
        return file
    ref = selector.get("selection_ref")
    if set(selector) != {"selection_ref"} or not isinstance(ref, str):
        raise ValueError("Use an issued selection_ref or explicit zero-based row indices.")
    root, _, path = ref.partition("#")
    try:
        tools.references(ctx, [ref])
    except ToolFailure as error:
        raise ValueError(error.message) from error
    original = ctx.results[root]
    source, key = _source(original["tool"], original.get("data") or {}, path)
    if (
        not source.get(key)
        or file.get("run_id") != source.get("run_id")
        or file.get(filename) != source.get("artifact_name")
    ):
        raise ValueError(
            "Selection belongs to a different table or run. Copy its original reader or mount."
        )
    return {**file, "row_indices": source[key]}


def _source(tool, data, path):
    value = data.get("value")
    if tool == "code.artifact" and path == "/data/value/selection/row_indices":
        return {
            "run_id": value["run_id"], "artifact_name": value["name"],
            "row_indices": value["selection"]["row_indices"],
        }, "row_indices"
    if isinstance(value, dict) and (
        tool == "code.artifact"
        or tool == "workspace.reference" and value.get("kind") in {"code", "screen"}
    ):
        match path.split("/"):
            case ["", "data", "value", "visual_selection", "items", mark,
                  "linked_rows", link, "row_indices"] if mark.isdecimal() and link.isdecimal():
                items = (value.get("visual_selection") or {}).get("items") or []
                if int(mark) < len(items):
                    links = items[int(mark)].get("linked_rows") or []
                    if int(link) < len(links):
                        return links[int(link)], "row_indices"
    if tool in {"workspace.reference", "workspace.read"}:
        if tool == "workspace.reference":
            request = (value or {}).get("request") or {}
            base = "/data/value/request"
        else:
            trace = data.get("evidence") or {}
            request = trace.get("target") or {}
            base = "/data/evidence/target"
            match path.split("/"):
                case ["", "data", "evidence", "inputs", index, "target", "row_indices"] if (
                    index.isdecimal()
                ):
                    sources = trace.get("inputs") or []
                    if int(index) < len(sources):
                        request = sources[int(index)].get("target") or {}
                        base = f"/data/evidence/inputs/{index}/target"
        if request.get("kind") == "code":
            if path == base + "/row_indices":
                if tool == "workspace.read":
                    request = {**request, "run_id": request["id"]}
                return request, "row_indices"
            if path in {
                base + "/member_focus/row_indices",
                base + "/member_focus/reference_rows",
            }:
                return request.get("member_focus") or {}, path.rsplit("/", 1)[1]
    if isinstance(value, dict) and tool in {"code.read", "code.execute"}:
        match path.split("/"):
            case ["", "data", "value", "files", index, "row_indices"] if index.isdecimal():
                files = value.get("files") or []
                position = int(index)
                if position < len(files) and files[position].get("kind") == "artifact":
                    return files[position], "row_indices"
    raise ValueError("Choose the issued row selection for this chart or table.")
