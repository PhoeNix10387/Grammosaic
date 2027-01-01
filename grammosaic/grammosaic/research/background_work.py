"""Read actual background work and deliver committed completions to the current mandate.

The original run rows own execution and notice markers. There is no second queue.
"""

import json

from sqlalchemy import JSON, case, func, select, text, tuple_

from grammosaic.research.code_scheduling import cancel_after_commit
from grammosaic.research.task_admission import work_ended
from grammosaic.storage.workspace import BACKGROUND_RUN, RUN_RESPONSIBILITY, CodeRunRow, TaskRow

ACTIVE = {"queued", "running"}


def responsible_turn(payload):
    """The original command stays bound to its issuer, including its exit proof."""
    return payload.get("delivery_context") or payload.get("task_context")


def responsibility_columns():
    """SQL counterpart of responsible_turn for work and notification lookups."""
    return RUN_RESPONSIBILITY


def notice_live():
    return CodeRunRow.payload["background_notice"]["retired"].as_boolean().is_not(True)


def _assigned(research_id, origins):
    identity, generation = RUN_RESPONSIBILITY
    if len(origins) == 1:
        (task_id, attempt), = origins
        responsible = (identity == task_id) & (generation == attempt)
    else:
        responsible = tuple_(identity, generation).in_(origins)
    return (
        CodeRunRow.research_id == research_id,
        BACKGROUND_RUN, notice_live(),
        responsible,
    )


def _handoff_query(session, task, *, same_task=False):
    """Select only this turn's unfinished or still promised calculations.

    Called under the writer lock before consuming a question. A reply can't
    authorize a new script or revive an already settled or cancelled run.
    """
    delegated = task.payload.get("delegation_id")
    if (
        (delegated and not (same_task and task.status == "waiting_for_input"))
        or task.payload.get("withdrawn") or work_ended(task) or task.status == "stopped"
    ):
        return select(CodeRunRow).where(False)
    # The store already verified that this task still owns the mandate. Move
    # only its own pending runs when an answer advances the task generation.
    origins = (
        {(task.id, task.generation)} if delegated
        else origin_turns(session, task.research_id, task.id, task.generation)
    )
    run = CodeRunRow.payload
    claim = run["continuation_task_id"].as_string()
    # A queued recipient has no receipt yet. Its predecessor may already
    # have attached a saved completion to it, or a sibling may just have exited.
    eligible = claim.is_(None)
    if task.status in {"queued", "running"} and inherited_background_link(task):
        eligible |= claim == task.id
    if task.status in {"succeeded", "waiting_for_input"}:
        pending = pending_delivery_ids(task)
        for task_id, _ in origins:
            if task_id != task.id:
                pending.update(outstanding_code_ids(session, session.get(TaskRow, task_id), task))
        eligible &= CodeRunRow.id.in_(pending)
    elif task.status not in {"queued", "running"}:
        # Retrying a failed answer can carry an earlier promise, but cannot
        # turn every saved intermediate calculation into a new promise.
        eligible &= run["delivery_context"]["task_id"].as_string() == task.id
    return select(CodeRunRow).where(
        *_assigned(task.research_id, origins), eligible, run["status"].as_string() != "stopped",
    )


def pending_handoff(session, task, *, same_task=False):
    return list(session.scalars(_handoff_query(session, task, same_task=same_task)))


def interrupted_handoff(session, task):
    """Carry only admitted work of this attempt, never a whole prior discussion.

    Startup has already reconciled the actual workers and exits. Preserve a
    surviving calculation when retiring its assistant generation. A second
    interruption can occur after that same calculation registered its output.
    """
    if (
        task.status not in {"queued", "running", "interrupted"}
        or task.payload.get("withdrawn") or work_ended(task)
    ):
        return []
    run = CodeRunRow.payload
    return list(session.scalars(select(CodeRunRow).where(
        *_assigned(task.research_id, {(task.id, task.generation)}),
        run["continuation_task_id"].as_string().is_(None),
        run["status"].as_string() != "stopped",
        run["status"].as_string().in_(ACTIVE)
        | (run["delivery_context"]["task_id"].as_string() == task.id),
    )))


def has_pending_handoff(session, task):
    """Test the same delivery obligation without loading code or saved outputs."""
    return session.scalar(select(_handoff_query(session, task).exists()))


def handoff(runs, recipient):
    """Move the obligation, not the execution. The worker may already be running."""
    context = {"task_id": recipient.id, "generation": recipient.generation}
    if identity := recipient.payload.get("delegation_id"):
        context["delegation_id"] = identity
    for run in runs:
        payload = {**run.payload, "delivery_context": context}
        payload.pop("continuation_task_id", None)
        run.payload = payload


def _delegated(research_id, delegation_id):
    """Select the current mandate before loading any scripts or outputs."""
    run = CodeRunRow.payload
    # A delivery transfer replaces the entire original responsibility, including
    # its mandate. Without an explicit mandate the live task generation decides.
    current = run["delivery_context"]
    mandate = func.nullif(case(
        (current["task_id"].as_string().is_not(None), current["delegation_id"].as_string()),
        else_=run["task_context"]["delegation_id"].as_string(),
    ), "")
    delegated = select(TaskRow.id, TaskRow.generation).where(
        TaskRow.research_id == research_id,
        TaskRow.payload["delegation_id"].as_string() == delegation_id,
    )
    return (
        CodeRunRow.research_id == research_id, BACKGROUND_RUN,
        (mandate == delegation_id)
        | (mandate.is_(None) & tuple_(*RUN_RESPONSIBILITY).in_(delegated)),
    )


def _rows(session, record, delegation_id, *, status_only=False):
    run = CodeRunRow.payload
    filters = (*_delegated(record.id, delegation_id), notice_live())
    if status_only:
        # Match the read shape used by _pending_notice and describe. Actual writes
        # always select the authoritative rows under the writer lock.
        status = func.json_object(
            "status", run["status"].as_string(),
            "task_context", func.json_object(
                "generation", run["task_context"]["generation"].as_integer()
            ),
            "delivery_context", func.json_extract(run, "$.delivery_context"),
            "background_notice", func.json_extract(run, "$.background_notice"),
            "continuation_task_id", run["continuation_task_id"].as_string(),
            type_=JSON,
        )
        rows = session.execute(select(CodeRunRow.id, status.label("payload")).where(*filters))
    else:
        rows = session.scalars(select(CodeRunRow).where(*filters))
    return rows


def _generation(row):
    return (row.payload.get("task_context") or {}).get("generation")


def record_delivery(row, task_id):
    payload = {**row.payload, "continuation_task_id": task_id}
    if notice := payload.get("background_notice"):
        payload["background_notice"] = {**notice, "pending": False, "delivered_task_id": task_id}
    row.payload = payload


def _pending_notice(session, identity, row):
    if row.payload["status"] in ACTIVE | {None}:
        return False
    notice = row.payload.get("background_notice")
    if (
        not notice or notice.get("retired")
        or notice.get("delegation_id") != identity
        or notice.get("generation") != _generation(row)
    ):
        return False
    if notice.get("pending"):
        return True
    task_id = notice.get("delivered_task_id")
    delivered = session.get(TaskRow, task_id) if task_id else None
    return delivered is not None and delivered.status in {
        "stopped",
        "failed",
        "interrupted",
        "stale",
    }


def pending(session, record, delegation_id):
    return [
        {
            "kind": "code",
            "id": row.id,
            "generation": _generation(row),
            "status": row.payload["status"],
        }
        for row in _rows(session, record, delegation_id, status_only=True)
        if row.payload["status"] in ACTIVE
    ]


def background_parent(task):
    """The exact earlier turn retired when this continuation was created."""
    origin = task.payload.get("background_from") or {}
    parent_id, generation = origin.get("task_id"), origin.get("generation")
    if parent_id and parent_id == task.payload.get("parent_id") and type(generation) is int:
        return parent_id, generation
    return None


def inherited_background_link(task):
    parent = background_parent(task)
    if parent and _inherits_background(task, parent):
        return task.payload["session_context"]["continuation_from"]
    return None


def waiting_source(session, task):
    """Validate the earlier promise before assigning a sibling to a running turn."""
    link = inherited_background_link(task)
    if not link or task.payload.get("withdrawn") or work_ended(task):
        return None
    source = session.get(TaskRow, link["task_id"])
    if (
        source is None or source.research_id != task.research_id
        or source.generation != link["generation"] or source.status != "succeeded"
        or source.payload.get("withdrawn") or work_ended(source)
        or source.payload.get("delegation_id") != task.payload.get("delegation_id")
    ):
        return None
    return source


def _inherits_background(task, parent):
    """Only the original continuation attempt inherits the earlier turn's work."""
    context = task.payload.get("session_context") or {}
    link = context.get("continuation_from") or {}
    return (
        context.get("source") == "host_continuation"
        and link.get("reason") == "background_work"
        and (link.get("task_id"), link.get("generation")) == parent
    )


def latest_background_turn(session, source, *, skip=None):
    """Find the current continuation, including an explicitly stopped one."""
    seen = {source.id}
    while True:
        if work_ended(source):
            return None
        parent = (source.id, source.generation)
        successors = session.scalars(
            select(TaskRow)
            .where(
                TaskRow.research_id == source.research_id,
                TaskRow.payload["background_from"]["task_id"].as_string() == source.id,
                TaskRow.payload["background_from"]["generation"].as_integer() == source.generation,
            )
            .order_by(TaskRow.payload["created_at"].as_string().desc(), TaskRow.id.desc())
        )
        successor = next(
            (
                row
                for row in successors
                if row.id not in seen
                and background_parent(row) == parent
                and (skip is None or not skip(row))
            ),
            None,
        )
        if successor is None:
            return source
        if not _inherits_background(successor, parent):
            return None
        seen.add(successor.id)
        source = successor


def origin_turns(session, research_id, task_id, generation):
    """Inherit only the host's explicit background-work continuation relationship."""
    origins = {(task_id, generation)}
    task = session.get(TaskRow, task_id)
    while task is not None and task.research_id == research_id and task.generation == generation:
        origin = background_parent(task)
        if origin is None or not _inherits_background(task, origin):
            break
        parent_id, parent_generation = origin
        parent = session.get(TaskRow, parent_id)
        if (
            parent is None
            or parent.research_id != research_id
            or parent.generation != parent_generation
            or parent.status != "succeeded"
            or parent.payload.get("delegation_id")
        ):
            break
        if origin in origins:
            break
        origins.add(origin)
        task, generation = parent, parent.generation
    return origins


def _code_status(identity, generation, status):
    return {
        "kind": "code", "id": identity, "generation": generation, "status": status,
        "read": {"tool": "code.read", "arguments": {"run_id": identity}},
    }


def describe(row):
    """A calculation status with a direct reader for the original run."""
    return _code_status(row.id, _generation(row), row.payload["status"])


def snapshot_for_task(service, owner, research_id, task_id, generation, *, read_code=frozenset()):
    """A status or live preview never confirms receipt of a saved product."""
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        task = service.check_task(
            session, research_id, {"task_id": task_id, "generation": generation}
        )
        identity = task.payload.get("delegation_id") if task else None
        source = waiting_source(session, task)
        promised = pending_delivery_ids(source) if source else set()
        if identity:
            work, notices = [], set()
            for row in _rows(session, record, identity, status_only=True):
                state = describe(row)
                assigned = (row.payload.get("delivery_context") or {}).get("task_id")
                sibling = row.id in promised and not row.payload.get("continuation_task_id")
                if state["status"] != "stopped" and (assigned == task.id or sibling):
                    state["awaiting_delivery"] = True
                work.append(state)
                if row.id in read_code and _pending_notice(session, identity, row):
                    notices.add(("code", row.id, state["generation"], state["status"]))
            return work, notices
        work = bounded_work(session, task, promised=promised)
        return work, {
            ("code", item["id"], item["generation"], item["status"])
            for item in work
            if item["id"] in promised and item["id"] in read_code
            and item.get("awaiting_delivery") and item["status"] not in ACTIVE
        }


def bounded_work(session, task, *, promised=frozenset()):
    """Inspect the same bounded work at finish and during atomic handover recovery."""
    research_id = task.research_id
    origins = origin_turns(session, research_id, task.id, task.generation)
    work = []
    # Do not deserialize scripts, output tables and logs to display a status.
    run = CodeRunRow.payload
    for identity, generation, status, assigned, recipient in session.execute(select(
        CodeRunRow.id, run["task_context"]["generation"].as_integer(),
        run["status"].as_string(), run["delivery_context"]["task_id"].as_string(),
        run["continuation_task_id"].as_string(),
    ).where(*_assigned(research_id, origins))):
        item = _code_status(identity, generation, status)
        sibling = identity in promised and not recipient
        if status != "stopped" and (assigned == task.id or sibling):
            item["awaiting_delivery"] = True
        work.append(item)
    return work


def status_for_task(service, owner, research_id, task_id, generation):
    return snapshot_for_task(service, owner, research_id, task_id, generation)[0]


def acknowledge(service, owner, research_id, task_id, generation, delegation_id, observed):
    """Record delivery after the model responds to a frame containing these notices."""
    from grammosaic.research.autoresearch import active_for_task

    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        task = service.check_task(
            session, research_id, {"task_id": task_id, "generation": generation}
        )
        if task.payload.get("delegation_id") != delegation_id:
            return
        ids = {
            identity for kind, identity, _, state in observed
            if kind == "code" and state in {"succeeded", "failed", "timed_out"}
        }
        if delegation_id:
            if active_for_task(record, task) is None:
                return
            filters = (*_delegated(research_id, delegation_id), notice_live())
        else:
            source = waiting_source(session, task)
            if not source:
                return
            ids &= pending_delivery_ids(source)
            filters = (
                *_assigned(research_id, origin_turns(session, research_id, task_id, generation)),
                CodeRunRow.payload["continuation_task_id"].as_string().is_(None),
            )
        for row in session.scalars(select(CodeRunRow).where(*filters, CodeRunRow.id.in_(ids))):
            if ("code", row.id, _generation(row), row.payload["status"]) in observed and (
                not delegation_id or _pending_notice(session, delegation_id, row)
            ):
                record_delivery(row, task.id)
        session.commit()


def pending_delivery_ids(source):
    """The finish receipt identifies the work promised to this discussion."""
    result = source.payload.get("result") or {}
    return {
        item["id"].removeprefix("pending:")
        for item in (result.get("delivery") or {}).get("items", [])
        if item["id"].startswith("pending:") and item["state"] == "blocked"
    }


def group_calculations(request, pending):
    """Group only runs in this receipt. An overlap joins two parts of the same decision."""
    ids = {item["id"] for item in pending if item["kind"] == "code"}
    groups = []
    for requested in ([ids] if request == "all" else request):
        group = ids.intersection(requested)
        if len(group) < 2:
            continue
        for previous in groups[:]:
            if group.intersection(previous):
                group.update(previous)
                groups.remove(previous)
        groups.append(group)
    return sorted(sorted(group) for group in groups)


def deferred_notices(session, source):
    """Keep promises on the original records until their decision is ready.

    Only successful computations can be held. A failure can change the plan.
    A user stop removes a prerequisite from the wait without generating a new
    delivery for that stopped run. Never join work across requests.
    """
    if source is None:
        return set()
    ids = pending_delivery_ids(source)
    if len(ids) < 2:
        return set()
    rows = session.execute(select(
        CodeRunRow.id,
        CodeRunRow.payload["status"].as_string(),
        CodeRunRow.payload["dependency_ids"],
    ).where(CodeRunRow.research_id == source.research_id, CodeRunRow.id.in_(ids), notice_live()))
    active, complete, parents = set(), set(), {}
    for identity, status, dependencies in rows:
        if status in ACTIVE:
            active.add(identity)
        elif status == "succeeded":
            complete.add(identity)
        parents[identity] = dependencies or ()
    if not active or not complete:
        return set()
    delivery = (source.payload.get("result") or {}).get("delivery") or {}
    covered = set(active)
    for group in delivery.get("wait_groups") or ():
        if active.intersection(group):
            covered.update(group)
    queue = list(covered)
    while queue:
        for parent in parents.get(queue.pop(), ()):
            if parent in complete and parent not in covered:
                covered.add(parent)
                queue.append(parent)
    return covered & complete


def outstanding_code_ids(session, origin, current):
    """Follow only receipts on this background line. A local answer covers its own notice."""
    pending = pending_delivery_ids(origin)
    line = set()
    turn = current
    while turn is not None and turn.id != origin.id:
        parent = background_parent(turn)
        if turn.id in line or parent is None or not _inherits_background(turn, parent):
            return pending_delivery_ids(origin)
        line.add(turn.id)
        if (turn.payload.get("result") or {}).get("disposition") in {"wait_background", "deliver"}:
            pending &= pending_delivery_ids(turn)
        turn = session.get(TaskRow, parent[0])
        if turn is None or turn.generation != parent[1]:
            return pending_delivery_ids(origin)
    return pending


def pending_status(work, *, unseen_code_ids=frozenset()):
    return [
        {key: item[key] for key in ("kind", "id", "generation", "status")}
        for item in work
        if item["status"] in ACTIVE or (
            # The finish response was based on a frame where this run was active.
            # Preserve its place in the receipt even if it finished in the meantime.
            item["kind"] == "code"
            and item["id"] in unseen_code_ids
            and item["status"] in {"succeeded", "failed", "timed_out"}
        )
    ]


def pending_for_task(
    service, owner, research_id, task_id, generation, *, unseen_code_ids=frozenset()
):
    return pending_status(
        status_for_task(service, owner, research_id, task_id, generation),
        unseen_code_ids=unseen_code_ids,
    )


def mark(row: CodeRunRow, delegation_id):
    """Record one pending notification on the row that produced it."""
    if not delegation_id:
        return False
    generation = _generation(row)
    previous = row.payload.get("background_notice")
    if previous and previous["generation"] == generation:
        return False
    row.payload = {
        **row.payload,
        "background_notice": {
            "delegation_id": delegation_id,
            "generation": generation,
            "pending": True,
        },
    }
    return True


def _change_query(session, owner):
    """Use the same responsibility and attempt boundaries as delivery."""
    if delegation_id := owner.payload.get("delegation_id"):
        filters = _delegated(owner.research_id, delegation_id)
    else:
        origins = origin_turns(session, owner.research_id, owner.id, owner.generation)
        filters = (
            CodeRunRow.research_id == owner.research_id, BACKGROUND_RUN,
            tuple_(*RUN_RESPONSIBILITY).in_(origins),
        )
    return select(CodeRunRow).where(
        *filters, CodeRunRow.payload["continuation_task_id"].as_string().is_(None),
    )


def interruptible_runs(session, original):
    """Show only still actionable IDs and titles, never full programs or outputs."""
    run = CodeRunRow.payload
    query = _change_query(session, original).where(
        notice_live(), run["status"].as_string() != "stopped",
    ).with_only_columns(
        CodeRunRow.id, run["title"].as_string(), run["status"].as_string(),
    )
    return [
        {"id": identity, "title": title or identity, "status": status}
        for identity, title, status in session.execute(query.order_by(CodeRunRow.id))
    ]


def change_runs(session, owner, ids, event_id):
    run = CodeRunRow.payload
    return list(session.scalars(_change_query(session, owner).where(
        CodeRunRow.id.in_(ids),
        (notice_live() & (run["status"].as_string() != "stopped"))
        | (run["background_notice"]["message_event_id"].as_integer() == event_id),
    )))


def retire(session, service, rows, *, event_id=None):
    """Stop active work and suppress late callbacks without deleting saved results."""
    from grammosaic.platform.time import utc_now_iso

    for row in rows:
        notice = row.payload.get("background_notice") or {}
        if notice.get("retired") or row.payload.get("continuation_task_id"):
            continue
        payload = dict(row.payload)
        if payload["status"] in ACTIVE:
            cancel_after_commit(session, service, row)
            payload.update(
                status="stopped", finished_at=utc_now_iso(),
                error="研究者已撤回这项计算。",
            )
        payload["background_notice"] = {
            **notice, "generation": _generation(row), "pending": False, "retired": True,
            **({"message_event_id": event_id} if event_id else {}),
        }
        row.payload = payload


def stop(session, service, record, delegation_id):
    """Retire the mandate's work in the caller's existing transaction."""
    retire(session, service, list(_rows(session, record, delegation_id)))


def stop_for_task(session, service, record, task_id, generation, *, keep=()):
    """Cancel only work authorized by this precise ordinary user turn."""
    from grammosaic.platform.time import utc_now_iso

    origins = origin_turns(session, record.id, task_id, generation)
    for row in session.scalars(select(CodeRunRow).where(
        CodeRunRow.research_id == record.id,
        tuple_(*responsibility_columns()).in_(origins),
        CodeRunRow.payload["status"].as_string().in_(ACTIVE),
    )):
        if row.id in keep:
            continue
        cancel_after_commit(session, service, row)
        row.payload = {
            **row.payload,
            "status": "stopped",
            "error": "原任务已停止，计算也已停止。",
            "finished_at": utc_now_iso(),
        }


def deliver(service, owner, research_id, *, task_id=None, recovery_id=None):
    """Try once after a committed completion or turn; defer while a user turn is live."""
    tasks = []
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        identities = [
            d["id"]
            for d in record.payload.get("delegations", [])
            if (not recovery_id or d["id"] == recovery_id)
            and d["status"] in {"active", "waiting", "delivering", "failed"}
        ]
        missing_source = any(
            not d.get("task_id")
            for d in record.payload.get("delegations", [])
            if d["id"] in identities
        )
    if not identities:
        return
    runtime = service.actions.runtime
    if getattr(runtime, "closing", False):
        return
    fallback_resources = service.actions.tasks.resources() if missing_source else None
    for identity in identities:
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = service.owned(session, owner, research_id)
            from grammosaic.research.delegations import find

            value = find(record, identity)
            if value["status"] not in {"active", "waiting", "delivering", "failed"}:
                continue
            source = session.get(TaskRow, value["task_id"]) if value.get("task_id") else None
            if source is not None and (
                work_ended(source) or source.status not in {"succeeded", "stopped", "failed"}
            ):
                continue
            # A newer live user turn in this research must finish before delivery.
            if (
                session.scalar(
                    select(TaskRow.id)
                    .where(
                        TaskRow.research_id == research_id,
                        TaskRow.status.in_(["queued", "running", "waiting_for_input"]),
                        TaskRow.payload["created_at"].as_string()
                        >= (
                            source.payload.get("created_at", value["created_at"])
                            if source is not None
                            else value["created_at"]
                        ),
                    )
                    .limit(1)
                )
                is not None
            ):
                continue
            notices = []
            rows = list(_rows(session, record, identity))
            for row in rows:
                # Failed deliveries remain visible to a user-requested continuation,
                # but must not cause an automatic provider-failure retry loop.
                if _pending_notice(session, identity, row) and (
                    row.payload.get("background_notice") or {}
                ).get("pending"):
                    task_context = responsible_turn(row.payload) or {}
                    parent = session.get(TaskRow, task_context["task_id"])
                    if (
                        parent is not None
                        and parent.generation == task_context.get("generation")
                        and parent.status == "succeeded"
                        and row.id not in outstanding_code_ids(session, parent, source)
                    ):
                        record_delivery(row, parent.id)
                        continue
                    notices.append(row)
            if notices:
                deferred = deferred_notices(session, source)
                notices = [row for row in notices if row.id not in deferred]
            if not notices:
                session.commit()
                continue
            resources = source.payload["resources"] if source is not None else fallback_resources
            message = (
                "The listed original background operations have reached these saved states. "
                "This does not say that other work, model postprocessing or predictive checks "
                "have completed. Follow the current mandate including later restrictions. Read "
                "the listed products with their readers before interpreting them.\n"
                + "\n".join(
                    json.dumps(describe(row), ensure_ascii=False) for row in notices
                )
            )
            child_id = service.actions._continue(
                session,
                record,
                source,
                owner,
                message,
                resources=resources,
                delegation=value,
                continuation_reason="background_work",
            )
            for row in notices:
                record_delivery(row, child_id)
            session.commit()
            tasks.append(child_id)
    if recovery_id:
        return tasks
    for identity in tasks:
        runtime.submit(owner, research_id, service.actions.tasks.get(owner, research_id, identity))
