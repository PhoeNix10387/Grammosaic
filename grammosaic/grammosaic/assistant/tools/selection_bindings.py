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
    value = (original.get("data") or {}).get("value")
    source, key = _source(original["tool"], value, path)
    if (
        not source.get(key)
        or file.get("run_id") != source.get("run_id")
        or file.get(filename) != source.get("artifact_name")
    ):
        raise ValueError(
            "Selection belongs to a different table or run. Copy its original reader or mount."
        )
    return {**file, "row_indices": source[key]}


def _source(tool, value, path):
    if isinstance(value, dict) and tool == "workspace.reference":
        request = value.get("request") or {}
        if request.get("kind") == "code":
            if path == "/data/value/request/row_indices":
                return request, "row_indices"
            if path in {
                "/data/value/request/member_focus/row_indices",
                "/data/value/request/member_focus/reference_rows",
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
