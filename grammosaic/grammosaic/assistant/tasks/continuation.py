"""Project a resumed research turn around the work it can still act on."""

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
    plans = state.get("plans") or []
    # Indices in a shared model or adoption pointer refer to the original plan order.
    full = {
        i
        for i, p in enumerate(plans)
        if not p.get("read")
        or p.get("id") in focus
        or (p.get("preparation") or {}).get("id") in focus
        or any(
            v.get("id") in focus or v.get("material_id") in focus for v in p.get("variables", [])
        )
    }
    shared = {
        pointer.rsplit("/", 1)[0]
        for i in full
        for variable in plans[i].get("variables", [])
        for key, pointer in variable.items()
        if key.endswith("_ref") and isinstance(pointer, str) and pointer.startswith("#/plans/")
    }
    if plans:
        directory = []
        for i, plan in enumerate(plans):
            if i in full:
                directory.append(plan)
                continue
            item = {
                k: v
                for k, v in plan.items()
                if k
                not in {
                    "objective",
                    "planned_outputs",
                    "method_readiness",
                }
            }
            if "variables" in item:
                item["variables"] = [
                    v
                    if f"#/plans/{i}/variables/{j}" in shared
                    else {
                        k: v[k]
                        for k in ("id", "material_id", "role", "included_codes", "event_codes")
                        if k in v
                    }
                    for j, v in enumerate(item["variables"])
                ]
            directory.append(item)
        state["plans"] = directory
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
            "preparation_overview",
            "comparison_delivery",
            "saved_report_draft",
            "report_review_resume",
            "fit_explanation",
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
    focus.update(r[k] for r in refs for k in ("record_id", "preparation_job_id") if r.get(k))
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
                entry.get("read_by_id")
                and entry["id"].startswith("operation:")
                and entry.get("reading_role") == "context"
                and entry.get("status") == "active"
                and entry.get("applicability") in (None, "not_checked")
                and (entry.get("origin") or {}).get("actor") == "assistant"
                and entry["id"] not in focus
                and not any(t.get("id") in focus for t in entry.get("targets", []))
                and not any(
                    entry.get(k)
                    for k in (
                        "superseded_by",
                        "supersedes",
                        "pending_impacts",
                        "judgment_review",
                        "concern",
                        "limitations",
                        "qualification",
                        "review_reasons",
                        "challenges_record_ids",
                    )
                )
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
    if any(t.get("description") for t in frame.get("tools", [])):
        frame["tools"] = [
            {"name": tool["name"]} for tool in frame["tools"] if tool.get("description")
        ]
    frame["resume_readers"] = (
        "The directory keeps current objects, original user words and historical next steps. "
        "For earlier replies use research.history(task_id, after=event_id-1, limit=1). "
        "For an object's full definition use its read address or workspace.read. "
        "Saved operation reasons open with research.record.read(record_id). Additional permitted "
        "tool names are listed under tools; request contracts with tools(names=[...])."
    )
    return frame
