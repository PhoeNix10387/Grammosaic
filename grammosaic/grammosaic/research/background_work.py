"""Read actual background work and deliver committed completions to the current mandate.

The original run rows own execution and notice markers. There is no second queue.
"""

import json

from sqlalchemy import JSON, case, func, select, text, tuple_

from grammosaic import policy
from grammosaic.app.storage import BACKGROUND_RUN, RUN_RESPONSIBILITY, CodeRunRow, TaskRow
from grammosaic.research.code_scheduling import cancel_after_commit
from grammosaic.research.task_admission import work_ended

ACTIVE = {"queued", "running"}


def responsible_turn(payload):
    """The original command stays bound to its issuer, including its exit proof."""
    return payload.get("delivery_context") or payload.get("task_context")


def responsibility_columns():
    """SQL counterpart of responsible_turn for work and notification lookups."""
    return RUN_RESPONSIBILITY


def _assigned(research_id, origins):
    identity, generation = RUN_RESPONSIBILITY
    if len(origins) == 1:
        (task_id, attempt), = origins
        responsible = (identity == task_id) & (generation == attempt)
    else:
        responsible = tuple_(identity, generation).in_(origins)
    return (
        CodeRunRow.research_id == research_id,
        BACKGROUND_RUN,
        responsible,
    )


def _handoff_query(session, task):
    """Select only this ordinary turn's unfinished or still promised calculations.

    Called under the writer lock before consuming a question. A reply can't
    authorize a new script or revive an already settled or cancelled run.
    """
    if (
        task.payload.get("delegation_id") or task.payload.get("worker")
        or task.payload.get("withdrawn") or work_ended(task) or task.status == "stopped"
    ):
        return select(CodeRunRow).where(False)
    origins = origin_turns(session, task.research_id, task.id, task.generation)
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


def pending_handoff(session, task):
    return list(session.scalars(_handoff_query(session, task)))


def has_pending_handoff(session, task):
    """Test the same delivery obligation without loading code or saved outputs."""
    return session.scalar(select(_handoff_query(session, task).exists()))


def handoff(runs, recipient):
    """Move the obligation, not the execution. The worker may already be running."""
    for run in runs:
        payload = {
            **run.payload,
            "delivery_context": {"task_id": recipient.id, "generation": recipient.generation},
        }
        payload.pop("continuation_task_id", None)
        run.payload = payload


def _rows(session, record, delegation_id, *, status_only=False):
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
        TaskRow.research_id == record.id,
        TaskRow.payload["delegation_id"].as_string() == delegation_id,
    )
    filters = (
        CodeRunRow.research_id == record.id, BACKGROUND_RUN,
        (mandate == delegation_id)
        | (mandate.is_(None) & tuple_(*RUN_RESPONSIBILITY).in_(delegated)),
    )
    if status_only:
        # Match the read shape used by _pending_notice and describe. Actual writes
        # always select the authoritative rows under the writer lock.
        status = func.json_object(
            "status", run["status"].as_string(),
            "task_context", func.json_object(
                "generation", run["task_context"]["generation"].as_integer()
            ),
            "background_notice", func.json_extract(run, "$.background_notice"),
            type_=JSON,
        )
        rows = session.execute(select(CodeRunRow.id, status.label("payload")).where(*filters))
    else:
        rows = session.scalars(select(CodeRunRow).where(*filters))
    for row in rows:
        yield "code", row

    if not policy.MULTI_AGENT_ENABLED:
        return
    for row in session.scalars(select(TaskRow).where(TaskRow.research_id == record.id)):
        worker = row.payload.get("worker") or {}
        if (
            worker
            and not row.payload.get("worker_continuation_task_id")
            and worker.get("delegation_id") == delegation_id
        ):
            yield "worker", row


def _status(kind, row):
    if (
        kind == "worker"
        and row.status == "succeeded"
        and (row.payload.get("result") or {}).get("disposition") == "wait_background"
    ):
        return "running"
    return row.payload["status"] if kind == "code" else row.status


def _generation(kind, row):
    return (
        (row.payload.get("task_context") or {}).get("generation")
        if kind == "code"
        else row.generation
    )


def _record_delivery(row, task_id):
    notice = {**row.payload["background_notice"], "pending": False, "delivered_task_id": task_id}
    row.payload = {
        **row.payload,
        "continuation_task_id": task_id,
        "background_notice": notice,
    }


def _pending_notice(session, identity, kind, row):
    if kind == "worker" or _status(kind, row) in ACTIVE | {None}:
        return False
    notice = row.payload.get("background_notice")
    if (
        not notice
        or notice.get("delegation_id") != identity
        or notice.get("generation") != _generation(kind, row)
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
            "kind": kind,
            "id": row.id,
            "generation": row.generation
            if kind != "code"
            else (row.payload.get("task_context") or {}).get("generation"),
            "status": _status(kind, row),
        }
        for kind, row in _rows(session, record, delegation_id, status_only=True)
        if _status(kind, row) in ACTIVE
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


def describe(kind, row):
    """Small current-state reading with exact original-object readers, never source arrays."""
    payload = row.payload
    if kind == "code":
        return _code_status(row.id, _generation(kind, row), _status(kind, row))
    value = {
        "kind": kind,
        "id": row.id,
        "generation": _generation(kind, row),
        "status": _status(kind, row),
    }
    if kind == "worker":
        value["title"] = payload["worker"]["title"]
        value["purpose"] = payload["worker"].get("purpose", "research")
        if value["purpose"] == "readability":
            value["references"] = [ref["request"] for ref in payload.get("references", [])]
        value["read"] = {"tool": "research.worker.read", "arguments": {"worker_id": row.id}}
    return value


def snapshot_for_task(service, owner, research_id, task_id, generation):
    """Read the model's current work and the pending mandate notices it contains."""
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        task = service.check_task(
            session, research_id, {"task_id": task_id, "generation": generation}
        )
        identity = task.payload.get("delegation_id") if task else None
        if identity:
            work, notices = [], set()
            for kind, row in _rows(session, record, identity, status_only=True):
                state = describe(kind, row)
                work.append(state)
                if _pending_notice(session, identity, kind, row):
                    notices.add((kind, row.id, state["generation"], state["status"]))
            return work, notices
        return bounded_work(session, task), set()


def bounded_work(session, task):
    """Inspect the same bounded work at finish and during atomic handover recovery."""
    research_id = task.research_id
    origins = origin_turns(session, research_id, task.id, task.generation)
    work = []
    candidates = (
        session.scalars(select(TaskRow).where(TaskRow.research_id == research_id))
        if policy.MULTI_AGENT_ENABLED else ()
    )
    for row in candidates:
        worker = row.payload.get("worker") or {}
        if (
            not row.payload.get("worker_continuation_task_id")
            and (worker.get("parent_task_id"), worker.get("parent_generation")) in origins
        ):
            work.append(describe("worker", row))
    # Do not deserialize scripts, output tables and logs to display a status.
    run = CodeRunRow.payload
    for identity, generation, status, assigned in session.execute(select(
        CodeRunRow.id, run["task_context"]["generation"].as_integer(),
        run["status"].as_string(), run["delivery_context"]["task_id"].as_string(),
    ).where(*_assigned(research_id, origins))):
        item = _code_status(identity, generation, status)
        if assigned == task.id and status != "stopped":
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
        if task.payload.get("delegation_id") != delegation_id or task.payload.get("worker"):
            return
        if active_for_task(record, task) is None:
            return
        for kind, row in _rows(session, record, delegation_id):
            if (kind, row.id, _generation(kind, row), _status(kind, row)) in observed and (
                _pending_notice(session, delegation_id, kind, row)
            ):
                _record_delivery(row, task.id)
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
    ).where(CodeRunRow.research_id == source.research_id, CodeRunRow.id.in_(ids)))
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
    generation = _generation("code", row)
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
def stop(session, service, record, delegation_id):
    """Stop the actual work in the caller's existing transaction; never restart it."""
    from grammosaic.research.workspace import now

    for kind, row in list(_rows(session, record, delegation_id)):
        if _status(kind, row) not in ACTIVE:
            continue
        if kind == "worker":
            _stop_worker(session, service, record, row)
        elif kind == "code":
            cancel_after_commit(session, service, row)
            row.payload = {
                **row.payload,
                "status": "stopped",
                "error": "Research mandate stopped",
                "finished_at": now(),
            }


def stop_for_task(session, service, record, task_id, generation, *, keep=()):
    """Cancel only work authorized by this precise ordinary user turn."""
    from grammosaic.research.workspace import now

    origins = origin_turns(session, record.id, task_id, generation)
    for row in session.scalars(select(TaskRow).where(TaskRow.research_id == record.id)):
        worker = row.payload.get("worker") or {}
        if (worker.get("parent_task_id"), worker.get("parent_generation")) in origins:
            _stop_worker(session, service, record, row)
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
            "error": "Originating user turn stopped",
            "finished_at": now(),
        }
def _stop_worker(session, service, record, row):
    if _status("worker", row) not in ACTIVE | {"waiting_for_input"}:
        return
    stop_for_task(session, service, record, row.id, row.generation)
    row.status = "stopped"
    row.generation += 1
    row.payload = {**row.payload, "error": "Originating research work stopped"}
    service.actions.tasks.event(session, row, "stopped", {"reason": "parent_stopped"})
    service.actions.runtime.cancel(row.id)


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
            for kind, row in rows:
                # Failed deliveries remain visible to a user-requested continuation,
                # but must not cause an automatic provider-failure retry loop.
                if _pending_notice(session, identity, kind, row) and (
                    row.payload.get("background_notice") or {}
                ).get("pending"):
                    if kind == "code":
                        task_context = row.payload.get("task_context") or {}
                        parent = session.get(TaskRow, task_context["task_id"])
                        if (
                            parent is not None
                            and parent.generation == task_context.get("generation")
                            and parent.status == "succeeded"
                            and row.id not in outstanding_code_ids(session, parent, source)
                        ):
                            _record_delivery(row, parent.id)
                            continue
                    notices.append((kind, row))
            if notices:
                deferred = deferred_notices(session, source)
                notices = [(kind, row) for kind, row in notices if row.id not in deferred]
            if not notices:
                session.commit()
                continue
            resources = source.payload["resources"] if source is not None else fallback_resources
            message = (
                "The listed original background operations have reached these saved states. "
                "This does not say that other work, model postprocessing or predictive checks "
                "have completed. Continue the original request; read the exact products using "
                "their listed readers before interpreting them.\n"
                + "\n".join(
                    json.dumps(describe(kind, row), ensure_ascii=False) for kind, row in notices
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
            child = session.get(TaskRow, child_id)
            child.payload = {
                **child.payload,
                "background_delivery": bool(
                    source and source.payload.get("background_delivery", False)
                ),
            }
            for _, row in notices:
                _record_delivery(row, child_id)
            session.commit()
            tasks.append(child_id)
    if recovery_id:
        return
    for identity in tasks:
        runtime.submit(owner, research_id, service.actions.tasks.get(owner, research_id, identity))
