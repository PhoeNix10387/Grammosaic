"""Append new research inputs to a provider-owned conversation."""

import hashlib
import json
from contextlib import asynccontextmanager

from grammosaic.assistant.tasks.session import (
    ResearchPrompt,
    reference_call_input,
    reference_code_submission,
)
from grammosaic.assistant.workflows.conversation import ModelExchange
from grammosaic.platform.model_requests import ModelResponseError


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _signature(value):
    """Remember object structure and content hashes, never prior evidence bodies."""
    if isinstance(value, dict):
        return {key: _signature(child) for key, child in value.items()}
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        for fields in (("id", "part"), ("result_ref",), ("id",), ("name",)):
            if all(all(key in item for key in fields) for item in value):
                keys = [tuple(item[key] for key in fields) for item in value]
                encoded = [_json(key) for key in keys]
                if len(set(encoded)) == len(encoded):
                    return [list(fields), encoded, [_digest(item) for item in value]]
    return _digest(value)


def _changes(old, new, value, path, changes):
    if old == new:
        return
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() - new.keys()):
            changes.append({"path": [*path, key], "remove": True})
        for key, signature in new.items():
            _changes(old.get(key), signature, value[key], [*path, key], changes)
    elif isinstance(old, list) and isinstance(new, list) and old[0] == new[0]:
        before = dict(zip(old[1], old[2], strict=True))
        after = set(new[1])
        patch = {"path": path, "key_fields": new[0]}
        if added := [item for key, digest, item in zip(new[1], new[2], value, strict=True)
                     if before.get(key) != digest]:
            patch["upsert"] = added
        if removed := [json.loads(key) for key in before if key not in after]:
            patch["remove_keys"] = removed
        if [key for key in before if key in after] + [key for key in new[1] if key not in before] != new[1]:
            patch["order"] = [json.loads(key) for key in new[1]]
        changes.append(patch)
    else:
        changes.append({"path": path, "value": value})


class HostedPrompt(ResearchPrompt):
    def __init__(self, frame, history, registry, state, handles):
        super().__init__(frame, history, registry)
        self.exchanges = []
        self.state = state
        self.question_sent = False
        self.seen_refs = set()
        self.handles = handles
        self.has_sources = state.get("has_sources", False)

    def messages(self, guidance, skill_materials, evidence_index):
        self.current_projection = (guidance, skill_materials, evidence_index)
        # Filter before the follow-up projection builds shared scope descriptions.
        visible = []
        for entry in evidence_index:
            native = entry.get("tool") == "literature.web"
            if entry.get("available_for_writing") or native:
                self.has_sources = True
            if (
                not native
                or entry.get("available_for_writing")
                or entry.get("retained_in_workspace")
            ):
                visible.append(entry)
        return super().messages(guidance, skill_materials, visible)

    def recover(self, history):
        self.state = {}
        self.question_sent = False
        self.seen_refs.clear()
        self.history = history
        # These operations have already run. A new thread has no pending native
        # calls; give it their observed outcomes as host evidence.
        outcomes = [
            {"operation": item["name"], "outcome": item["outcome"]}
            for item in self.exchanges if item.get("type") == "function_call_output"
        ]
        self.exchanges = [item for item in self.exchanges if item.get("role") == "developer"]
        if outcomes:
            self.exchanges.append({"role": "developer", "content": _json({"completed_operations": outcomes})})
        return self.messages(*self.current_projection)

    def render(self, frame, guidance, text, continuation):
        frame.pop("context_update_protocol", None)
        if not self.history or self.question_sent:
            frame.pop("previous_turns", None)
            frame.pop("recent_conversation", None)
        # A follow-up may have no new selection. A changed expert requirement
        # must still reach the thread with its original scope and current wording.
        requirements = (self.frame.get("research_state") or {}).get("requirements")
        if requirements is not None and isinstance(frame.get("research_state"), dict):
            scoped = {item["id"]: item for item in frame["research_state"].get("requirements", [])}
            records = {item["id"] for item in (frame.get("research_memory") or {}).get("entries", [])}
            current = []
            for item in requirements:
                projected = scoped.get(item["id"], item)
                if "text" not in projected and projected.get("record_id") not in records:
                    projected = item
                current.append(projected)
            frame["research_state"] = {**frame["research_state"], "requirements": current}
        messages = []
        if self.state.get("guidance") != _digest(guidance):
            messages.append({"role": "system", "content": guidance})
        snapshot = _signature(frame)
        previous = self.state.get("frame")
        if previous is None:
            messages.append({"role": "developer", "content": _json({"research_context": frame})})
        else:
            changes = []
            _changes(previous, snapshot, frame, [], changes)
            if changes:
                messages.append({"role": "developer", "content": _json({"research_state_changes": changes})})
        if not self.question_sent and text is not None:
            messages.append({
                "role": "developer" if continuation else "user",
                "content": _json({"source": "host_continuation", "feedback": text}) if continuation else text,
            })
        self.question_sent = True
        self.state = {"guidance": _digest(guidance), "frame": snapshot}
        if self.has_sources:
            self.state["has_sources"] = True
        for item in self.exchanges:
            if item.get("type") == "function_call_output":
                # Only a receipt adjacent to its CLI reply can refer to submitted
                # fields by call. Recovery and interjections need the effective values.
                call_id = item["call_id"]
                result = reference_code_submission(item["outcome"], call_id, self.exchanges)
                result = reference_call_input(result, call_id, item["submitted"])
                messages.append({"type": "function_call_output", "call_id": call_id,
                                 "name": item["name"], "call_position": item["call_position"],
                                 "output": _json(result)})
            elif item.get("role") == "developer":
                messages.append(item)
        return messages

    def resume_after_interjection(self):
        # Native positions refer to the most recent CLI reply, which now belongs
        # to the question. Attribute the original batch's receipts to its own calls.
        receipts = [
            {"operation": item["name"], "call_id": item["call_id"],
             "outcome": item["outcome"]}
            for item in self.exchanges if item.get("type") == "function_call_output"
        ]
        self.exchanges = [item for item in self.exchanges if item.get("role") == "developer"]
        if receipts:
            self.exchanges.append({"role": "developer", "content": _json({
                "original_task_operation_receipts": receipts,
            })})

    def extend(self, output):
        # The CLI thread already owns the assistant output. Keep only the current
        # batch locally to join its host-issued call IDs to the returned readings.
        self.history = []
        self.exchanges = [item for item in output if item.get("type") == "function_call"]

    def append_output(self, call_id, result, *, submitted=None, is_read=True, navigation=False):
        if not call_id:
            self.exchanges.append({"role": "developer", "content": _json(result)})
            return
        if result.get("result_ref"):
            self.seen_refs.add(result["result_ref"])
        calls = [item for item in self.exchanges if item.get("type") == "function_call"]
        call_position, call = next((n, item) for n, item in enumerate(calls, 1) if item["call_id"] == call_id)
        self.exchanges.append({"type": "function_call_output", "call_id": call_id,
                               "name": call["name"], "call_position": call_position,
                               "outcome": result, "submitted": submitted})

    def _locate_evidence(self, frame):
        # The actual requested view is delivered in its tool receipt. The index
        # is still needed for observations acquired by the host before the loop.
        directory = []
        for entry in frame.get("saved_evidence", []):
            if entry["result_ref"] not in self.seen_refs:
                directory.append(entry)
            elif entry.get("available_for_writing"):
                # Citation eligibility does not imply whole-work coverage. Keep the
                # acquisition scope and location without repeating source wording.
                directory.append(
                    {
                        key: entry[key]
                        for key in (
                            "result_ref",
                            "original_ref",
                            "available_for_writing",
                            "source",
                            "citation",
                            "work",
                            "reading_kind",
                            "reading",
                        )
                        if key in entry
                    }
                )
        frame["saved_evidence"] = directory
        if self.has_sources:
            frame["source_recovery"] = {
                "tool": "evidence.sources",
                "readings": (
                    "Recover saved text and exact passages offline. "
                    "Set include_leads=true for native links and excerpts."
                ),
            }

    def close_read_batch(self, start, **kwargs):
        # The next message carries the receipts themselves, without a segment handoff.
        return

    def handoff(self, batch_start, saved_work, task_id, generation):
        self.frame["completed_work"] = {"saved_work": saved_work, "task_id": task_id, "generation": generation}


class HostedConversation(ModelExchange):
    hosted = True

    async def respond(self, messages, tools, schema):
        try:
            result = await super().respond(messages, tools, schema)
        except ModelResponseError as error:
            if error.code != "conversation_not_found" or self.recovered_thread:
                raise
            self.check_active()
            if not self.restart_thread():
                raise
            self.recovered_thread = True
            result = await super().respond(self.surface.recover(self.read_branch()), tools, schema)
        response, metrics = result
        if response.get("web_calls"):
            # A terminal reply can be the first and last native search of a turn.
            self.surface.has_sources = True
            self.surface.state["has_sources"] = True
        if metrics.get("codex_context_compacted"):
            # The thread summary may have lost addresses. Reissue the directory
            # and recovery route on the next step, even across a task boundary.
            frame = self.surface.state["frame"]
            for field in ("source_recovery", "saved_evidence", "source_access"):
                frame.pop(field, None)
        self.save_state({**self.surface.state, "addresses": self.handles.thread_addresses()})
        return result


def hosted_conversation(state, save_state, handles, *, restart_thread, read_branch):
    @asynccontextmanager
    async def open_conversation(client, invocation, *, frame, history, skills, thinking, saved, check_active):
        surface = HostedPrompt(frame, history, skills, state, handles)
        conversation = HostedConversation(client, invocation.owner, surface, thinking, saved, check_active)
        conversation.save_state = save_state
        conversation.handles = handles
        conversation.recovered_thread = False
        conversation.restart_thread = restart_thread
        conversation.read_branch = read_branch
        yield conversation

    return open_conversation
