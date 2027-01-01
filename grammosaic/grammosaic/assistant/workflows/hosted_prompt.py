"""Append new research inputs to a provider-owned conversation."""

import hashlib
import json
from contextlib import asynccontextmanager

from grammosaic.assistant.tasks.discussion_scope import PairingReadScope, observe_judgments
from grammosaic.assistant.tasks.session import (
    ResearchPrompt,
    reference_call_input,
    reference_code_submission,
)
from grammosaic.assistant.workflows.analysis_evidence import evidence_read
from grammosaic.assistant.workflows.code_feedback import selected_output, selection_bindings
from grammosaic.assistant.workflows.conversation import ModelExchange
from grammosaic.assistant.workflows.object_facts import frozen_sample_read, large_table_position
from grammosaic.assistant.workflows.tabular_feedback import compact_table
from grammosaic.platform.model_requests import ModelResponseError


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _script_receipt(receipt, submitted, previous, state):
    """A fork can reuse a run's text shown one step ago. Reads always return text."""
    tool = receipt.get("tool")
    if tool not in {"code.read", "code.workspace"} or receipt.get("status") != "ok":
        return receipt
    value = (receipt.get("data") or {}).get("value")
    if not isinstance(value, dict) or not isinstance(value.get("text"), str):
        return receipt
    if tool == "code.read" and value.get("text_field") == "code" and value.get("run_id"):
        state.setdefault("script_reads", {})[value["run_id"]] = _digest(value["text"])
    elif (tool == "code.workspace" and isinstance(submitted, dict)
          and submitted.get("action") == "fork" and value.get("read")):
        run = value.get("source_run_id")
        if run in previous and previous[run] == _digest(value["text"]):
            fork = {k: v for k, v in value.items() if k != "text"}
            fork["text_unchanged_from_run"] = run
            return {**receipt, "data": {**receipt["data"], "value": fork}}
    return receipt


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
        if [key for key in before if key in after] + [
            key for key in new[1] if key not in before
        ] != new[1]:
            patch["order"] = [json.loads(key) for key in new[1]]
        changes.append(patch)
    else:
        changes.append({"path": path, "value": value})


def _skill_digests(snapshot):
    skills = snapshot.get("active_skills")
    if isinstance(skills, list) and skills and skills[0] == ["id", "part"]:
        return dict(zip(skills[1], skills[2], strict=True))
    return {}


def _reactivate_skills(state, snapshot, frame):
    """Keep only the latest removed version of each guide on this CLI thread."""
    previous = state.get("frame")
    if state.get("compacted"):
        return frame, {}
    inactive = dict(state.get("inactive_skills", {}))
    current = _skill_digests(snapshot)
    for key, digest in _skill_digests(previous).items():
        if key not in current:
            inactive[key] = digest
    if not inactive or not current:
        return frame, inactive
    # Only reactivation can use a pointer. Never substitute a changed guide,
    # even if an older version of it appeared earlier in this conversation.
    projected = list(frame["active_skills"])
    for index, (key, digest) in enumerate(current.items()):
        if inactive.pop(key, None) == digest:
            skill = projected[index]
            projected[index] = {
                "id": skill["id"], "part": skill["part"],
                "reactivate": (
                    "Use the last full content and method references for this id and part "
                    "in this thread."
                ),
            }
    return {**frame, "active_skills": projected}, inactive


def _selected_direction(frame, history):
    """On resume the linked parent event is absent from the state delta."""
    selection = frame.get("selected_recommendation") or {}
    suggestion = selection.get("suggestion")
    if selection.get("suggestion_from_event") is not None:
        for event in history.get("recent_conversation", ()):
            if event.get("event_id") == selection["suggestion_from_event"]:
                suggestion = event["next_steps"][selection["index"]]
                break
    if not isinstance(suggestion, dict):
        return
    # Preserve the scientific meaning even after compaction, without replaying
    # an unsent action or reattaching objects removed from the actual message.
    frame["selected_recommendation"] = {
        **{k: v for k, v in selection.items() if k != "suggestion"},
        "suggestion": {
            k: v
            for k, v in suggestion.items()
            if k in {"title", "reason", "consequence", "sketch"} and v
        },
    }


def _after_compaction(previous, frame):
    """Refresh current science and exact readers, keeping removals visible in the delta."""
    previous = dict(previous)
    for field in (
        "current_request", "previous_subject", "references", "requested_reads", "object_readings",
        "selected_recommendation", "current_measurements", "inquiry", "pairing_scopes",
        "research_memory", "memory_reader", "memory_refresh_note", "history_reader", "on_demand",
        "source_recovery", "saved_evidence", "evidence_scopes", "source_access",
        "authorized_page_readings",
        "current_work", "completed_code_runs", "completed_work", "delegated_request", "delegation",
        "resume_original_work", "interrupted_work", "execution_recovery", "operation_scope",
        "capabilities", "tool_discovery", "active_skills",
    ):
        if field in frame:
            previous.pop(field, None)
    if isinstance(previous.get("research_state"), dict):
        # A pinned reader can point to an earlier edition. Recover the distinct
        # working copy alongside it, without replaying the full material list.
        previous["research_state"] = dict(previous["research_state"])
        # The current goal and its author can differ from the original interest
        # and from the particular question under discussion.
        for field in ("question", "goal_origin", "requirements", "revised_since_reference"):
            if field in (frame.get("research_state") or {}):
                previous["research_state"].pop(field, None)
    return previous


def _present_selections(frame):
    """Link a large selection once without changing the role of the original message."""
    current = frame.get("current_request") or {}
    screen = current.get("screen_focus_at_send")
    objects = frame.get("object_readings") or []
    if (
        screen and screen.get("kind") in {"code", "upload"} and len(objects) == 1
        and objects[0].get("source") == "screen"
    ):
        reading = objects[0]
        if reader := reading.get("request_read"):
            pointer = reader["arguments"]["result_ref"]
            frame["object_readings"] = [selection_bindings(reading, screen, pointer)]
            frame["current_request"] = {
                **current, "screen_focus_at_send": {
                    k: v for k, v in screen.items() if k not in {"row_indices", "member_focus"}
                },
            }
    originals = frame.get("requested_reads")
    if not originals:
        return
    projected = [selected_output(r) for r in originals]
    frame["requested_reads"] = projected
    linked = {
        r["result_ref"] + "#/data/value": r["data"]["value"]["request"]
        for r, shown in zip(originals, projected, strict=True) if shown is not r
    }
    # These receipts have already been summarized by selected_exploration_reading.
    # Only the exact frozen receipt linked by reference_directory can stand in for
    # a list of members. A view with no such reading must keep its whole request.
    selections = {
        r["result_ref"] + "#/data/value": r["data"]["kind"]
        for r in originals
        if r.get("tool") == "workspace.reference" and r.get("status") == "ok"
        and r.get("result_ref")
        and (r.get("data") or {}).get("kind") in {"exploration", "visualization"}
        and "selected_objects" in r["data"]
    }
    if not linked and not selections:
        return

    def directory_item(entry):
        read = entry.get("read") or {}
        ref = (read.get("arguments") or {}).get("result_ref")
        if read.get("tool") != "evidence.result":
            return entry
        if ref in linked and entry.get("request") == linked[ref]:
            return {k: v for k, v in entry.items() if k != "request"}
        request = entry.get("request") or {}
        if ref in selections and selections[ref] == entry.get("kind") == request.get("kind"):
            members = ("object_keys", "site_indices")
            if any(not compact_table(request.get(k) or []) for k in members):
                return {
                    "kind": entry["kind"], "read": read,
                    "request_read": evidence_read(ref + "/request"),
                    "selection": {k: v for k, v in request.items() if k not in members},
                }
        return entry

    if frame.get("references"):
        frame["references"] = [directory_item(r) for r in frame["references"]]
    if (delegated := frame.get("delegated_request")) and delegated.get("references"):
        frame["delegated_request"] = {
            **delegated, "references": [directory_item(r) for r in delegated["references"]],
        }


def _distinct_readings(frame):
    """An attachment may also be in focus. Match the actual file and selected view."""
    readings = frame.get("object_readings")
    if not readings:
        return
    uploads = []
    for result in frame.get("requested_reads", ()):
        if result.get("tool") != "workspace.reference" or result.get("status") != "ok":
            continue
        value = (result.get("data") or {}).get("value")
        if isinstance(value, dict) and value.get("kind") == "upload" and value.get("complete_file"):
            uploads.append((value.get("read"), value["complete_file"]))
    if uploads:
        frame["object_readings"] = [
            item for item in readings
            if item.get("source") != "attachment" or item.get("kind") != "upload"
            or (item.get("read"), item.get("complete_file")) not in uploads
        ]


def _record_position(target, record_id):
    # Relevance matching uses the original evidence. Only the model projection
    # substitutes a reader for a large selection, after the match is known.
    if not (position := large_table_position(target)):
        return target
    return {
        "position": position,
        "record_read": {
            "tool": "research.record.read",
            "arguments": {"record_id": record_id},
        },
    }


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
        for field in ("targets", "evidence_objects"):
            if readings := record.get(field):
                record = {
                    **record,
                    field: [_record_position(t, record["id"]) for t in readings],
                }
        if any(key in record for key in contextual):
            link = {key: record[key] for key in contextual if key in record}
            links.append({"id": record["id"], **link})
            record = {key: v for key, v in record.items() if key not in contextual}
        entries.append(record)
    frame["research_memory"] = {**memory, "entries": entries}
    if links:
        frame["research_memory"]["record_links_in_focus"] = links


class HostedPrompt(ResearchPrompt):
    def __init__(self, frame, history, registry, state, handles):
        super().__init__(frame, history, registry)
        self.exchanges = []
        self.question_sent = False
        self.shared_replies = set()
        self.handles = handles
        self.restore_cursor(state)

    def restore_cursor(self, state):
        """Use the returned thread's delivery state, including reads made by a follow-up."""
        self.state = state
        # Only receipts delivered to this exact thread are already available.
        # The address book also contains host-only and historical locations.
        self.seen_refs = set() if state.get("compacted") else set(state.get("seen_refs", ()))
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

    def reset_thread(self, history):
        """Restore the original question and its owned branch on a fresh thread."""
        self.restore_cursor({})
        self._judgment_reads.clear()
        self.question_sent = False
        self.shared_replies.clear()
        self.handles.register_history(history)
        self.history = self.handles.encode(history)

    def recover(self, history):
        self.reset_thread(history)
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
        # Projection precedes admission to the model slot. Do not checkpoint
        # this frame as delivered if a newly committed question wins admission.
        self._before_send = self.state, self.question_sent, self._judgment_reads.copy()
        # The CLI receives one JSON envelope. State and receipts are already
        # structured. Keep the user and document strings inside it verbatim.
        frame.pop("context_update_protocol", None)
        _distinct_readings(frame)
        _present_selections(frame)
        _separate_reading_links(frame)
        compacted = bool(self.state.get("compacted"))
        if compacted:
            self.shared_replies.clear()
            self._judgment_reads.clear()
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
        if self.state.get("frame") is not None:
            _selected_direction(frame, history)
        pairings = PairingReadScope(frame.get("inquiry") or {}, self.handles)
        if pairings.choices:
            # Keep changing decisions separate from immutable screen and attachment reads.
            sources = [frozen_sample_read(read) for read in frame.get("requested_reads", ())]
            sources.extend(read for read in frame.get("object_readings", ())
                           if read.get("kind") == "common_sample")
            scopes = [scope for source in sources if (scope := pairings.describe(source))]
            if scopes:
                frame["pairing_scopes"] = scopes
        messages = []
        if self.state.get("compacted") or self.state.get("guidance") != _digest(guidance):
            messages.append({"role": "system", "content": guidance})
        snapshot = _signature(frame)
        previous = self.state.get("frame")
        inactive = {}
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
            frame, inactive = _reactivate_skills(self.state, snapshot, frame)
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
        elif compacted and text is not None:
            # A quoted event, never a new user turn or developer instruction.
            request = frame.get("current_request") or {}
            origin = request.get("original_message") or {}
            if request.get("source") == "actual_user_message" and origin.get("event_id"):
                messages.append({
                    "type": "request_recovery",
                    "source": "actual_user_message",
                    "original_message": {
                        key: origin[key] for key in ("event_id", "task_id", "generation")
                        if key in origin
                    },
                    "text": text,
                    "new_authorization": False,
                })
        self.question_sent = True
        page_grants = self.state.get("page_grants")
        script_reads = {} if compacted else self.state.get("script_reads", {})
        self.state = {"guidance": _digest(guidance), "frame": snapshot}
        if page_grants:
            self.state["page_grants"] = page_grants
        if inactive:
            self.state["inactive_skills"] = inactive
        if self.seen_refs:
            self.state["seen_refs"] = sorted(self.seen_refs)
        if self.has_sources:
            self.state["has_sources"] = True

        def present(call_id, receipt):
            observe_judgments(self._judgment_reads, call_id, receipt)
            if pairings.choices and (scope := pairings.describe(frozen_sample_read(receipt))):
                return {**receipt, "pairing_scope": scope}
            return receipt

        # A changed scope is already visible next to the screen/attachment.
        # An unchanged one is absent from the delta, so relate new reads here.
        if (previous is not None
                and previous.get("pairing_scopes") == snapshot.get("pairing_scopes")):
            pairings.shown.clear()
        for item in self.exchanges:
            if item.get("type") == "function_call_output":
                # Only a receipt adjacent to its CLI reply can refer to submitted
                # fields by call. Recovery and interjections need the effective values.
                call_id = item["call_id"]
                result = selected_output(self.reference_resources(call_id, item["outcome"]))
                if not compacted:
                    result = reference_code_submission(result, call_id, self.exchanges)
                    result = reference_call_input(result, call_id, item["submitted"])
                result = _script_receipt(result, item["submitted"], script_reads, self.state)
                result = present(call_id, result)
                messages.append({"type": "function_call_output", "call_id": call_id,
                                 "name": item["name"], "call_position": item["call_position"],
                                 "output": result})
            elif item.get("role") == "developer":
                # A recovered thread receives this task's pending receipts as
                # detached operations. Earlier thread history is not a fresh read.
                content = dict(item["content"])
                for field in ("completed_operations", "original_task_operation_receipts"):
                    if field in content:
                        content[field] = [
                            {**op, "outcome": present(op.get("call_id"), op["outcome"])}
                            for op in content[field]
                        ]
                messages.append({**item, "content": content})
        return messages

    def discard_unsent(self):
        self.state, self.question_sent, self._judgment_reads = self._before_send

    def resume_after_interjection(self):
        # Native positions refer to the most recent CLI reply, which now belongs
        # to the question. Attribute the original batch's receipts to its own calls.
        self._judgment_reads.clear()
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
        call_position, call = next(
            (n, item) for n, item in enumerate(calls, 1) if item["call_id"] == call_id
        )
        self.exchanges.append({"type": "function_call_output", "call_id": call_id,
                               "name": call["name"], "call_position": call_position,
                               "outcome": result, "submitted": submitted})

    def _locate_evidence(self, frame):
        # The actual requested view is delivered in its tool receipt. The index
        # is still needed for observations acquired by the host before the loop.
        directory = []
        for entry in frame.get("saved_evidence", []):
            if entry["result_ref"] not in self.seen_refs:
                args = entry.get("input") or {}
                if (
                    entry.get("tool") == "code.artifact" and entry.get("status") == "ok"
                    and isinstance(args.get("row_indices"), list)
                    and not compact_table(args["row_indices"])
                ):
                    entry = {**entry, "records": len(args["row_indices"]), "input": {
                        **args, "row_indices": {
                            "selection_ref": (
                                entry["result_ref"] + "#/data/value/selection/row_indices"
                            )
                        },
                    }}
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
        self.frame["completed_work"] = {
            "saved_work": saved_work,
            "task_id": task_id,
            "generation": generation,
        }


class HostedConversation(ModelExchange):
    hosted = True
    native = None

    async def _advance(self, messages, tools, schema):
        if self.native and schema is None:
            result = await self.native.advance(messages, tools)
        elif not self.replaying and (record := getattr(self.client, "respond_with_state", None)):
            request = self.request(messages, tools, schema)
            if schema is None and (pages := getattr(self.client, "pages", None)) is not None:
                loader = pages.loader(self.surface.state.get("page_grants") or {})
                if loader is not None:
                    request["image_inputs"] = loader
            return await record(self._remember, **request)
        else:
            result = await super().respond(messages, tools, schema)
        self._remember(*result)
        return result

    async def respond(self, messages, tools, schema):
        try:
            result = await self._advance(messages, tools, schema)
        except ModelResponseError as error:
            if (error.code != "conversation_not_found" or self.recovered_thread
                    or (self.native and not (error.metrics or {}).get("codex_not_sent"))):
                raise
            self.check_active()
            if not self.restart_thread():
                raise
            self.recovered_thread = True
            result = await self._advance(self.surface.recover(self.read_branch()), tools, schema)
        return result

    def _remember(self, response, metrics):
        pages = getattr(self.client, "pages", None)
        if pages is not None and (sent := pages.delivered(metrics)):
            self.surface.state["page_grants"] = {
                **self.surface.state.get("page_grants", {}), **sent,
            }
        if metrics.get("codex_interrupted"):
            # A native turn can end before the pending feedback reaches the CLI.
            # Reissue the whole active set, including an explicit empty set.
            self.surface.state.pop("inactive_skills", None)
            self.surface.state["frame"].pop("active_skills", None)
        if response.get("web_calls"):
            # A terminal reply can be the first and last native search of a turn.
            self.surface.has_sources = True
            self.surface.state["has_sources"] = True
        if metrics.get("codex_context_compacted") and not metrics.get("codex_projection_refreshed"):
            # Remember the event even when it arrived with the terminal reply.
            # The next decision rebuilds these fields from the *then current*
            # projection, not a copy of today's claims or yesterday's selection.
            self.surface.state["compacted"] = True
            self.surface._judgment_reads.clear()
            self.surface.state.pop("seen_refs", None)
            self.surface.seen_refs.clear()
        self.save_state({**self.surface.state, "addresses": self.handles.thread_addresses()})


def hosted_conversation(state, save_state, handles, *, restart_thread, read_branch, native=False):
    @asynccontextmanager
    async def open_conversation(
        client, invocation, *, frame, history, skills, thinking, saved, check_active
    ):
        surface = HostedPrompt(frame, history, skills, state, handles)
        conversation = HostedConversation(
            client, invocation.owner, surface, thinking, saved, check_active
        )
        conversation.save_state = save_state
        conversation.handles = handles
        conversation.recovered_thread = False
        conversation.restart_thread = restart_thread
        conversation.read_branch = read_branch
        if native and not conversation.replaying:
            from grammosaic.assistant.workflows.native_turn import NativeTurn

            conversation.native = NativeTurn(conversation, invocation)
            invocation.notify_question = conversation.native.notify_question
        try:
            yield conversation
        finally:
            if conversation.native:
                invocation.notify_question = None
                await conversation.native.interrupt()

    return open_conversation
