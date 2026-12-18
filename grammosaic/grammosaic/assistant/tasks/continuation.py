"""Project a resumed research turn around the work it can still act on."""

from grammosaic.research.memory_contracts import routine_operation

from .followup import focus_ids


def _history(entries, selected, refs):
    deliveries = [e for e in entries if e.get("kind") == "result" and e.get("event_id")]
    full = {ref["event_id"] for ref in refs if ref.get("event_id")}
    if deliveries:
        full.add(deliveries[-1]["event_id"])
    if selected:
        full.update(
            e["event_id"]
            for e in deliveries
            if (e.get("task_id"), e.get("generation"))
            == (selected.get("task_id"), selected.get("generation"))
        )
    projected = []
    for event in entries:
        if (
            event.get("kind") == "result"
            and event.get("source") == "assistant"
            and event.get("status") != "needs_clarification"
            and (event.get("task_id") and event.get("event_id") and event["event_id"] not in full)
        ):
            # Keep prior proposals verbatim: an edited or reiterated recommendation
            # can change the scientific question. The original answer has an event reader.
            event = {k: v for k, v in event.items() if k not in {"text", "candidates", "reply"}}
        elif event.get("kind") == "task_history_index":
            event = {k: v for k, v in event.items() if k != "tools"}
        projected.append(event)
    return projected


def _state(state, focus):
    state = dict(state)
    if "delegations" in state:
        state["delegations"] = [
            {k: v for k, v in d.items() if k in {"id", "status", "targets", "message_event_id"}}
            if d.get("status") == "completed" and d.get("id") not in focus
            else d
            for d in state["delegations"] or []
        ]
    return state


def continuation_frame(frame):
    """Only compress research work with an identifiable original mandate.

    Dedicated background result/report/review readers keep their own evidence contracts.
    """
    mandate = frame.get("delegated_request") or frame.get("delegation")
    if not mandate or any(
        frame.get(k)
        for k in (
            "review_stage",
            "worker_task",
            "background_delivery_scope",
            "saved_report_draft",
            "report_review_resume",
        )
    ):
        return frame
    frame = dict(frame)
    references = [*frame.get("references", []), *(mandate.get("references") or [])]
    refs = [r.get("request", r) for r in references]
    for reference in references:
        if reference.get("kind") == "activity":
            original = (reference.get("value") or {}).get("original_message")
            if original:
                refs.append(original)
    screen = (frame.get("current_request") or {}).get("screen_focus_at_send")
    if screen:
        refs.append(screen)
    focus = focus_ids(refs) | {r["id"] for r in refs if isinstance(r.get("id"), str)}
    focus.update(t["id"] for t in (frame.get("delegation") or {}).get("targets", []) if t.get("id"))
    focus.update(r["record_id"] for r in refs if r.get("record_id"))
    frame["recent_conversation"] = _history(
        frame.get("recent_conversation", []), frame.get("selected_recommendation"), refs
    )
    if frame.get("research_state"):
        frame["research_state"] = _state(frame["research_state"], focus)
    memory = frame.get("research_memory") or {}
    if "entries" in memory:
        entries = []
        for entry in memory["entries"]:
            if (
                routine_operation(entry)
                and entry["id"] not in focus
                and not any(t.get("id") in focus for t in entry.get("targets", []))
            ):
                # The operation's reason and links to guidance remain available
                # even if the originating action is no longer the current task.
                entry = {
                    k: v
                    for k, v in entry.items()
                    if k
                    in {
                        "id",
                        "title",
                        "summary",
                        "related_record_ids",
                        "status",
                        "read_by_id",
                        "applicability",
                        "reading_role",
                    }
                }
            entries.append(entry)
        frame["research_memory"] = {**memory, "entries": entries}
    frame["resume_readers"] = (
        "The directory keeps current objects, original user words and historical next steps. "
        "For earlier replies use research.history(task_id, after=event_id-1, limit=1). "
        "For an object's full definition use its read address or workspace.read. "
        "Saved operation reasons open with research.record.read(record_id). Additional permitted "
        "readers can be opened by capability or exact name."
    )
    return frame
