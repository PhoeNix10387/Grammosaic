"""The stable CLI tool is a transport. Research permissions live in the dispatcher."""

import json
from pathlib import Path

from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.platform.request_scope import SCOPE_SCHEMA


def _object(**fields):
    return {
        "type": "object",
        "properties": fields,
        "additionalProperties": False,
        "required": list(fields),
    }


_DEFINITIONS = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["name", "parameters"],
        "properties": {"name": {"type": "string"}, "parameters": {"type": "object"}},
    },
}

WORKBENCH = {
    "type": "function",
    "name": "workbench",
    "description": (
        "Run available research operations. Consult the current catalog for each exact name "
        "and arguments object. Group independent operations in calls. Use results in order "
        "and apply the returned updates and tools to the current view."
    ),
    "inputSchema": {
        **_object(
            calls={
                "type": "array",
                "minItems": 1,
                "items": _object(
                    name={"type": "string"},
                    arguments={
                        "type": "object",
                        "additionalProperties": True,
                    },
                ),
            },
            work_intent={"type": "string"},
            request_scope=SCOPE_SCHEMA,
        ),
        "required": ["calls"],
    },
    "outputSchema": _object(
        results={
            "type": "array",
            "items": {"type": "object", "additionalProperties": True},
            "description": (
                "One receipt per call. Use the returned fields and references. "
                "Reading a location returns that selected value in data.value."
            ),
        },
        updates={
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"role": {"type": "string"}, "content": {}},
            },
        },
        tools={
            "anyOf": [
                {"type": "null"},
                _DEFINITIONS,
                {
                    "type": "object",
                    "properties": {
                        "upsert": _DEFINITIONS,
                        "remove": {"type": "array", "items": {"type": "string"}},
                        "restore": {"type": "array", "items": {}},
                    },
                },
            ]
        },
    ),
}


def verify_registration(thread, env, enabled):
    """Resume cannot install tools. Inspect the CLI's persisted session header only."""
    if not thread.get("path") and not enabled:
        return
    try:
        path = Path(thread["path"]).resolve(strict=True)
        root = (Path(env["CODEX_HOME"]) / "sessions").resolve(strict=True)
        if path.is_relative_to(root) and path.is_file():
            with path.open("rb") as stream:
                header = json.loads(stream.readline())
            meta = header.get("payload") or {}
            if (
                header.get("type") == "session_meta"
                and meta.get("id") == thread["id"]
                and (meta.get("dynamic_tools") or []) == ([WORKBENCH] if enabled else [])
            ):
                return
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    raise ModelResponseError(
        "Codex tool registration unavailable or changed", code="conversation_not_found"
    )


def valid_invocation(params):
    """Only validate the envelope here. The real tools validate their own inputs."""
    args = params.get("arguments")
    return (
        params.get("tool") == WORKBENCH["name"]
        and params.get("namespace") is None
        and params.get("supportedResultFormat") == "structuredContent"
        and isinstance(args, dict)
        and args.keys() <= {"calls", "work_intent", "request_scope"}
        and isinstance(args.get("work_intent", ""), str)
        and isinstance(args.get("calls"), list)
        and bool(args["calls"])
        and all(
            isinstance(op, dict)
            and op.keys() == {"name", "arguments"}
            and isinstance(op["name"], str)
            and op["name"].strip()
            and isinstance(op["arguments"], dict)
            for op in args["calls"]
        )
    )


def declined(params):
    message = "No operation was dispatched. Use the current workbench contract and active turn."
    if params.get("supportedResultFormat") == "structuredContent":
        return {"success": False, "errorMessage": message}
    return {"success": False, "contentItems": [{"type": "inputText", "text": message}]}
