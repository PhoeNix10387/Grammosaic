"""Author concise synthetic scenarios as native Responses output items."""

import json
from copy import deepcopy
from uuid import uuid4


def _apply_field_updates(frame, update):
    frame.update(update["replace"])
    for key in update["remove"]:
        frame.pop(key, None)
    for field, delta in update.get("directory_updates", {}).items():
        keys = delta["key_fields"]
        removed = {tuple(key) for key in delta["remove"]}
        entries = {}
        for entry in frame[field]:
            identity = tuple(entry.get(key) for key in keys)
            if identity not in removed:
                entries[identity] = entry
        entries.update({tuple(entry.get(key) for key in keys): entry for entry in delta["upsert"]})
        for patch in delta.get("entry_updates", []):
            _apply_field_updates(entries[tuple(patch["key"])], patch["changes"])
        frame[field] = [entries[tuple(key)] for key in delta.get("order", entries)]


def expand_receipt_fields(update, receipts):
    directory = update.get("directory_updates", {}).get("saved_evidence", {})
    for entry in directory.get("upsert", []):
        if entry.pop("input_from_receipt", False):
            entry["input"] = receipts[entry["result_ref"]]["input"]
    memory = update.get("memory_update", {})
    for fields in (*memory.get("upsert", []),
                   *(delta["replace"] for delta in memory.get("entry_updates", {}).values())):
        if source := fields.pop("wording_from_receipt", None):
            record = receipts[source["ref"]]["data"]["value"]
            fields.update({key: record[key] for key in source["fields"]})


def user_text(messages):
    [content] = [item["content"] for item in messages if item.get("role") == "user"]
    return content[0]["text"] if isinstance(content, list) else content


def tool_receipts(messages):
    """Return the readings actually sent in either supported request representation."""
    for message in messages:
        if message.get("type") == "function_call_output":
            yield json.loads(message["output"])
        if message.get("role") == "user" and isinstance(message.get("content"), list):
            for part in message["content"][1:]:
                if part.get("type") != "input_text":
                    continue
                try:
                    payload = json.loads(part["text"])
                except json.JSONDecodeError:
                    continue
                if not isinstance(payload, dict):
                    continue
                for reading in payload.get("workbench_readings", []):
                    if "receipt" in reading:
                        yield reading["receipt"]


def current_frame(messages):
    """Read the turn opening and apply the model-visible current-state updates."""
    frame = json.loads(messages[1]["content"])
    receipts = {}
    for message in messages[2:]:
        for result in tool_receipts([message]):
            if isinstance(result, dict) and result.get("result_ref"):
                receipts[result["result_ref"]] = result
        if message.get("role") != "developer":
            continue
        update = json.loads(message["content"])
        if update.get("source") == "research_context_update":
            expand_receipt_fields(update, receipts)
            _apply_field_updates(frame, update)
            for field, delta in update.get("object_updates", {}).items():
                _apply_field_updates(frame[field], delta)
            if "expert_inputs_append" in update:
                frame["pending_expert_inputs"]["messages"].extend(update["expert_inputs_append"])
            if "memory_update" in update:
                delta = update["memory_update"]
                entries = {
                    entry["id"]: entry
                    for entry in frame["research_memory"]["entries"]
                    if entry["id"] not in delta["remove"]
                }
                entries.update({entry["id"]: entry for entry in delta["upsert"]})
                for key, fields in delta.get("entry_updates", {}).items():
                    _apply_field_updates(entries[key], fields)
                memory = frame["research_memory"]
                if "metadata" in delta:
                    metadata = delta["metadata"]
                    if "replace" in metadata and "remove" in metadata:
                        _apply_field_updates(memory, metadata)
                    else:
                        # Saved requests from before field deltas contain full metadata.
                        memory = dict(metadata)
                memory["entries"] = [entries[key] for key in delta.get("order", entries)]
                frame["research_memory"] = memory
    return frame


def expanded_memory(memory):
    """Resolve model-facing record reader and origin aliases to their exact fields."""
    memory = deepcopy(memory)
    for record in memory["entries"]:
        if record.pop("read_by_id", False):
            record["read"] = {
                "tool": "research.record.read",
                "arguments": {"record_id": record["id"]},
            }
        origin = record.get("origin")
        if origin and origin.pop("same_task", False):
            origin["task_id"] = record["source_task"]
    return memory


def response(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    step = value["step"]
    kind = step["kind"]
    if kind in {"tool", "tools", "skill", "search", "start", "finish"}:
        if kind == "tool":
            name, arguments = step["name"].replace(".", "__"), step["arguments"]
        else:
            name = kind
            if kind == "search":
                name = "search_variables"
            arguments = {key: item for key, item in step.items() if key != "kind"}
            if kind == "finish":
                arguments.setdefault("disposition", "deliver")
        output = [
            {
                "type": "function_call",
                "name": name,
                "arguments": json.dumps(arguments),
                "call_id": "call_" + uuid4().hex,
            }
        ]
    else:
        output = [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": step["text"]}],
            }
        ]
    return {"id": "resp_" + uuid4().hex, "status": "completed", "output": output}


def native_parameters(agent, name):
    functions, _, _ = agent.native_surface()
    return next(item["parameters"] for item in functions if item["name"] == name.replace(".", "__"))
