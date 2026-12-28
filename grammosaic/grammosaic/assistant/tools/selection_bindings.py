"""Bind a long, saved row selection before normal artifact argument validation."""

from .types import ToolFailure


def allow_selection(schema, field="row_indices"):
    """Offer the same argument at the file reader, evidence reader and mounted input."""
    schema["properties"][field]["anyOf"].append(
        {
            "type": "object",
            "properties": {"selection_ref": {"type": "string"}},
            "additionalProperties": False,
            "required": ["selection_ref"],
            "description": (
                "Copy the issued evidence target without changing its scope."
                if field == "target"
                else "Copy the supplied row selection for this exact saved table."
            ),
        }
    )


def _issued(tools, ctx, selector):
    ref = selector.get("selection_ref")
    if set(selector) != {"selection_ref"} or not isinstance(ref, str):
        raise ValueError("Use an issued selection_ref or explicit zero-based row indices.")
    root, _, path = ref.partition("#")
    try:
        tools.references(ctx, [ref])
    except ToolFailure as error:
        raise ValueError(error.message) from error
    original = ctx.results[root]
    if original.get("research_id") != ctx.research_id or original.get("status") != "ok":
        raise ValueError("Use a successful selection from the current research.")
    return original, path


def resolve_basis(tools, ctx, target):
    """A complete target was issued by the host. Do not accept replacement fields."""
    if not isinstance(target, dict) or "selection_ref" not in target:
        return target
    original, path = _issued(tools, ctx, target)
    value = (original.get("data") or {}).get("value")
    if isinstance(value, dict):
        if (
            original["tool"] == "workspace.reference" and value.get("kind") == "previous_subject"
            and path == "/data/value/request"
        ):
            return value["request"]
        request = value.get("request") or {}
        if (
            original["tool"] == "workspace.reference" and value.get("kind") in {"upload", "screen"}
            and path == "/data/value/request" and request.get("kind") == "upload"
            and request.get("file_id") and request.get("sha256") and request.get("row_indices")
        ):
            return {
                "kind": "upload", "id": request["file_id"], "version": request["sha256"],
                "row_indices": request["row_indices"],
                **({"column": request["column"]} if request.get("column") is not None else {}),
            }
        if (
            original["tool"] == "code.artifact"
            and path == "/data/value/basis_read/arguments/target"
        ):
            return value["basis_read"]["arguments"]["target"]
    raise ValueError("Use the exact table target issued for workspace.read.")


def resolve_selection(tools, ctx, file, filename):
    if not isinstance(file, dict) or not isinstance(selector := file.get("row_indices"), dict):
        return file
    original, path = _issued(tools, ctx, selector)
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
                if tool == "workspace.read" or value.get("kind") == "previous_subject":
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
