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


def _after_compaction(previous, frame):
    """Refresh current science and exact readers, keeping removals visible in the delta."""
    previous = dict(previous)
    for field in (
        "current_request", "previous_subject", "references", "requested_reads", "object_readings",
        "selected_recommendation", "current_measurements", "inquiry",
        "research_memory", "memory_reader", "memory_refresh_note", "history_reader", "on_demand",
        "source_recovery", "saved_evidence", "evidence_scopes", "source_access",
        "current_work", "completed_code_runs", "completed_work", "delegated_request", "delegation",
        "resume_original_work", "interrupted_work", "execution_recovery",
        "capabilities", "tool_discovery", "active_skills",
    ):
        if field in frame:
            previous.pop(field, None)
    if "requirements" in (frame.get("research_state") or {}) and "research_state" in previous:
        previous["research_state"] = dict(previous["research_state"])
        previous["research_state"].pop("requirements", None)
    return previous


def _separate_reading_links(frame):
    """A new file in focus changes citation matches, not the underlying judgment."""
    memory = frame.get("research_memory") or {}
    records = memory.get("entries") or []
    if not records or not all(isinstance(r, dict) and r.get("id") for r in records):
        return
    if len({r["id"] for r in records}) != len(records):
        return
    contextual = ("focus_relation", "evidence_objects")
    entries, links = [], []
    for record in records:
        if any(key in record for key in contextual):
            link = {key: record[key] for key in contextual if key in record}
            links.append({"id": record["id"], **link})
            record = {key: v for key, v in record.items() if key not in contextual}
        entries.append(record)
    if links:
        frame["research_memory"] = {**memory, "entries": entries, "record_links_in_focus": links}


class HostedPrompt(ResearchPrompt):
    def __init__(self, frame, history, registry, state, handles):
        super().__init__(frame, history, registry)
        self.exchanges = []
        self.state = state
        self.question_sent = False
        # Only receipts delivered to this exact thread are already available.
        # The address book also contains host-only and historical locations.
        self.seen_refs = set() if state.get("compacted") else set(state.get("seen_refs", ()))
        self.shared_replies = set()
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
        self.shared_replies.clear()
        self.handles.register_history(history)
        self.history = self.handles.encode(history)
        # These operations have already run. A new thread has no pending native
        # calls; give it their observed outcomes as host evidence.
        outcomes = [
            {"operation": item["name"], "outcome": item["outcome"]}
            for item in self.exchanges if item.get("type") == "function_call_output"
        ]
        self.exchanges = [item for item in self.exchanges if item.get("role") == "developer"]
        if outcomes:
            self.exchanges.append(
                {"role": "developer", "content": {"completed_operations": outcomes}}
            )
        return self.messages(*self.current_projection)

    def render(self, frame, guidance, text, continuation):
        # The CLI receives one JSON envelope. State and receipts are already
        # structured. Keep the user and document strings inside it verbatim.
        frame.pop("context_update_protocol", None)
        _separate_reading_links(frame)
        if self.state.get("compacted"):
            self.shared_replies.clear()
        if self.shared_replies and (resume := frame.get("resume_original_work")):
            # The uninterrupted CLI already saw both messages. Keep exact event
            # addresses here and the full exchanges in self.frame for recovery.
            frame["resume_original_work"] = {
                **resume,
                "answered_followups": [
                    {k: v for k, v in entry.items() if k not in {"question", "reply"}}
                    if entry["task_id"] in self.shared_replies else entry
                    for entry in resume["answered_followups"]
                ],
            }
        # History belongs to reconstruction, never to the changing research view.
        history = {key: value for key in ("previous_turns", "recent_conversation")
                   if (value := frame.pop(key, None))}
        messages = []
        if self.state.get("compacted") or self.state.get("guidance") != _digest(guidance):
            messages.append({"role": "system", "content": guidance})
        snapshot = _signature(frame)
        previous = self.state.get("frame")
        if previous is None:
            interest = (frame.get("inquiry") or {}).get("original_interest")
            if interest and (not continuation and interest == text or any(
                item.get("source") in {"user_request", "initial_question"}
                and item.get("text") == interest for item in history.get("recent_conversation", [])
            )):
                # The original has already been supplied as a user message.
                # Its digest still belongs to the view for future comparisons.
                frame["inquiry"] = {k: v for k, v in frame["inquiry"].items()
                                    if k != "original_interest"}
            messages.append({"role": "developer", "content": {
                "research_context": {**frame, **history},
            }})
        else:
            changes = []
            if self.state.get("compacted"):
                previous = _after_compaction(previous, frame)
            _changes(previous, snapshot, frame, [], changes)
            if changes:
                messages.append(
                    {"role": "developer", "content": {"research_state_changes": changes}}
                )
        if not self.question_sent and text is not None:
            messages.append({
                "role": "developer" if continuation else "user",
                "content": (
                    {"source": "host_continuation", "feedback": text} if continuation else text
                ),
            })
        self.question_sent = True
        self.state = {"guidance": _digest(guidance), "frame": snapshot}
        if self.seen_refs:
            self.state["seen_refs"] = sorted(self.seen_refs)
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
                                 "output": result})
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
            self.exchanges.append({"role": "developer", "content": {
                "original_task_operation_receipts": receipts,
            }})

    def extend(self, output):
        # The CLI thread already owns the assistant output. Keep only the current
        # batch locally to join its host-issued call IDs to the returned readings.
        self.history = []
        self.exchanges = [item for item in output if item.get("type") == "function_call"]

    def append_output(self, call_id, result, *, submitted=None, is_read=True, navigation=False):
        if not call_id:
            self.exchanges.append({"role": "developer", "content": result})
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
            elif self.state.get("compacted") and not entry.get("available_for_writing"):
                directory.append({
                    key: entry[key] for key in ("result_ref", "original_ref", "tool", "artifact",
                                                "reading_kind", "status") if key in entry
                })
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
            # Remember the event even when it arrived with the terminal reply.
            # The next decision rebuilds these fields from the *then current*
            # projection, not a copy of today's claims or yesterday's selection.
            self.surface.state["compacted"] = True
            self.surface.state.pop("seen_refs", None)
            self.surface.seen_refs.clear()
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
