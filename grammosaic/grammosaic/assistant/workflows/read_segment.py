"""Build an independent decision from completed local work."""

import json


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _context_update(item):
    if item.get("role") != "developer" or not isinstance(item.get("content"), str):
        return False
    try:
        payload = json.loads(item["content"])
    except ValueError:
        return False
    return isinstance(payload, dict) and payload.get("source") == "research_context_update"


def _observation(source, receipt, *, code_work):
    identity = source["call_id"]
    name = source.get("name")
    if isinstance(name, str):
        name = name.replace("__", ".")
    submitted = source.get("arguments")
    try:
        arguments = json.loads(submitted)
    except (ValueError, TypeError):
        arguments = submitted
    observation = {"call_id": identity, "tool": name}
    if (
        code_work
        and isinstance(arguments, dict)
        and (
            name in {"code.edit", "code.execute", "project.edit"}
            or (name == "code.workspace" and arguments.get("action") in {"create", "fork"})
        )
        and receipt.get("status") == "ok"
        and (ref := receipt.get("result_ref"))
    ):
        # These tools save the dispatched arguments as the observation input.
        observation["arguments_read"] = {
            "tool": "evidence.result",
            "arguments": {"result_ref": ref + "#/input"},
        }
    elif code_work and receipt.get("status") in {"invalid_parameters", "unknown_tool", "error"}:
        observation["arguments"] = submitted
    else:
        observation["arguments"] = arguments
    return {**observation, "receipt": receipt}


class ReadSegment:
    def __init__(self):
        self.end = 0
        self.pending = False
        self.state = None
        self.context_end = 0
        self.retired_envelope_chars = 0
        self.state_size_change = 0
        self.code_work = False

    def close(self, events, start, *, code_work=False):
        """Retire only complete local tool batches. Leave native dependencies intact."""
        if start != self.context_end:
            return
        calls = []
        replies = []
        for item in events[start:]:
            kind = item.get("type")
            if kind == "function_call":
                calls.append(item["call_id"])
            elif kind == "function_call_output":
                result = json.loads(item["output"])
                if not (code_work or self.code_work) and result.get("status", "ok") not in {"ok", "no_matches"}:
                    return
                # These receipts explicitly point to the state *before* the call.
                # They must stay next to that edition, even after an expert correction.
                if result.get("supplied_context_fields") or result.get("supplied_context_entries"):
                    return
                replies.append(item["call_id"])
            elif kind == "message":
                if any(
                    part.get("type") != "output_text" or part.get("annotations")
                    for part in item.get("content", [])
                ):
                    return
            elif kind != "reasoning":
                return
        if calls and len(set(calls)) == len(calls) and sorted(calls) == sorted(replies):
            self.code_work |= code_work
            self.end = len(events)
            self.pending = True

    def request(self, opening, events, current):
        if not self.end:
            return [*opening, *events]
        if self.pending:
            # Any delta appended while building this request is already in current.
            context_end = self.end
            while context_end < len(events) and _context_update(events[context_end]):
                context_end += 1
            if context_end != len(events):
                return [*opening, *events]
            self.retired_envelope_chars += sum(
                len(_json(event)) + 1
                for event in events[self.context_end : context_end]
                if event.get("type") != "function_call_output"
            )
            self.context_end = context_end
            first = json.loads(opening[1]["content"])
            if self.code_work:
                from grammosaic.assistant.tasks.followup import continuation_memory_frame

                current = continuation_memory_frame(current)
            if current == first:
                self.state = opening[1]
            else:
                ordered = {k: current[k] for k in first if k in current}
                ordered.update(current)
                self.state = {
                    "role": "developer",
                    "content": json.dumps(ordered, ensure_ascii=False),
                }
            self.state_size_change = len(_json(self.state)) - len(_json(opening[1]))
            self.pending = False
        calls = {}
        observations = []
        retired_chars = self.retired_envelope_chars
        for item in events[: self.end]:
            kind = item.get("type")
            if kind == "message":
                observations.extend(
                    {"assistant_statement": part["text"]}
                    for part in item["content"]
                    if part.get("text")
                )
            elif kind == "function_call":
                calls[item["call_id"]] = item
            elif kind == "function_call_output":
                # Readings may change projection after a later decision consumes them.
                retired_chars += len(_json(item)) + 1
                identity = item["call_id"]
                source = calls[identity]
                receipt = json.loads(item["output"])
                observations.append(_observation(source, receipt, code_work=self.code_work))
        # The original question remains a distinct text part. Source prose keeps
        # attachment-level authority; it must never become a developer instruction.
        researcher = opening[-1]
        attachment = {"type": "input_text", "text": _json({"workbench_readings": observations})}
        question_with_readings = {
            **researcher,
            "content": [
                {"type": "input_text", "text": researcher["content"]},
                attachment,
            ],
        }
        added_chars = (
            self.state_size_change + len(_json(question_with_readings)) - len(_json(researcher))
        )
        if added_chars >= retired_chars:
            return [*opening, *events]
        return [opening[0], self.state, question_with_readings, *events[self.context_end :]]
