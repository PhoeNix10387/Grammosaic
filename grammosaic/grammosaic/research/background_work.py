"""Read actual background work and deliver committed completions to the current mandate.

The original job rows own execution and notice markers. There is no second queue.
"""

import json

from sqlalchemy import select, text

from grammosaic import assistant
from grammosaic.app.storage import CodeRunRow, PreparationRow, RelationshipJobRow, TaskRow
from grammosaic.assistant.tasks.interjections import work_ended

ACTIVE = {"queued", "running"}


def _diagnostic_contexts(row):
    for check, context in row.binding.get("predictive_retry_contexts", {}).items():
        yield "predictive:" + check, context
    if context := row.binding.get("ess_context"):
        yield "ess", context


def _set_diagnostic_context(row, kind, context):
    if kind == "ess":
        row.binding = {**row.binding, "ess_context": context}
    else:
        contexts = dict(row.binding["predictive_retry_contexts"])
        contexts[kind.split(":", 1)[1]] = context
        row.binding = {**row.binding, "predictive_retry_contexts": contexts}


def _rows(session, record, delegation_id):
    for model in (PreparationRow, RelationshipJobRow):
        for row in session.scalars(select(model).where(model.research_id == record.id)):
            if row.binding.get("delegation_id") == delegation_id:
                yield row.kind if model is RelationshipJobRow else "preparation", row, None
            if model is RelationshipJobRow:
                for kind, context in _diagnostic_contexts(row):
                    if context.get("delegation_id") == delegation_id:
                        yield kind, row, context
    for row in session.scalars(select(CodeRunRow).where(CodeRunRow.research_id == record.id)):
        if not row.payload.get("background"):
            continue
        context = row.payload.get("task_context") or {}
        task = session.get(TaskRow, context["task_id"]) if context.get("task_id") else None
        origin = context.get("delegation_id") or (
            task.payload.get("delegation_id") if task and task.research_id == record.id else None
        )
        if origin == delegation_id:
            if not context.get("delegation_id") and (
                task is None or task.generation != context.get("generation")
            ):
                continue
            yield "code", row, None

    if not assistant.MULTI_AGENT_ENABLED:
        return
    for row in session.scalars(select(TaskRow).where(TaskRow.research_id == record.id)):
        worker = row.payload.get("worker") or {}
        if (
            worker
            and not row.payload.get("worker_continuation_task_id")
            and worker.get("delegation_id") == delegation_id
        ):
            yield "worker", row, None


def _status(kind, row):
    if (
        kind == "worker"
        and row.status == "succeeded"
        and (row.payload.get("result") or {}).get("disposition") == "wait_background"
    ):
        return "running"
    if kind.startswith("predictive:"):
        return row.payload.get("predictive", {}).get(kind.split(":", 1)[1])
    if kind == "ess":
        return row.payload.get("ess_status")
    return row.payload["status"] if kind == "code" else row.status


def _generation(kind, row):
    return (
        (row.payload.get("task_context") or {}).get("generation")
        if kind == "code"
        else row.generation
    )


def _notice(row, context):
    if context is not None:
        return context.get("background_notice")
    storage = row.payload if isinstance(row, CodeRunRow) else row.binding
    return storage.get("background_notice")


def _unready_preparation_origins(work):
    return {
        origin
        for kind, row, _ in work
        if kind == "preparation"
        and not row.payload.get("analysis_requested")
        and (
            row.status in ACTIVE
            or (_notice(row, None) or {}).get("generation") != row.generation
        )
        and (origin := row.binding.get("preparation_overview_origin"))
    }


def _waits_for_sibling(kind, row, unready):
    return (
        kind == "preparation"
        and not row.payload.get("analysis_requested")
        and row.binding.get("preparation_overview_origin") in unready
    )


def _record_delivery(kind, row, context, task_id):
    notice = {**_notice(row, context), "pending": False, "delivered_task_id": task_id}
    if context is not None:
        _set_diagnostic_context(row, kind, {**context, "background_notice": notice})
    elif isinstance(row, CodeRunRow):
        row.payload = {
            **row.payload,
            "continuation_task_id": task_id,
            "background_notice": notice,
        }
    else:
        row.binding = {**row.binding, "background_notice": notice}


def _pending_notice(session, identity, kind, row, context):
    if kind == "worker" or _status(kind, row) in ACTIVE | {None}:
        return False
    notice = _notice(row, context)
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
        for kind, row, _ in _rows(session, record, delegation_id)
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


def _origin_turns(session, research_id, task_id, generation):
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


def describe(kind, row):
    """Small current-state reading with exact original-object readers, never source arrays."""
    payload = row.payload
    value = {
        "kind": kind,
        "id": row.id,
        "generation": _generation(kind, row),
        "status": _status(kind, row),
        "read": {
            "tool": "code.read" if kind == "code" else "analysis.job",
            "arguments": {"run_id" if kind == "code" else "job_id": row.id},
        },
    }
    if kind == "worker":
        value["title"] = payload["worker"]["title"]
        value["purpose"] = payload["worker"].get("purpose", "research")
        if value["purpose"] == "readability":
            value["references"] = [ref["request"] for ref in payload.get("references", [])]
        value["read"] = {"tool": "research.worker.read", "arguments": {"worker_id": row.id}}
        return value
    if kind == "code":
        return value
    if kind == "ess":
        handle = payload.get("result_handle")
        if handle:
            value["result_read"] = {"tool": "analysis.result", "arguments": {"result_id": handle}}
        if payload.get("ess_error"):
            value["error"] = payload["ess_error"]
        return value
    for field in ("input_job_id", "input_id", "result_handle", "content_result_id", "error"):
        if payload.get(field) is not None:
            value[field] = payload[field]
    if kind == "input":
        value["input_read"] = {"tool": "analysis.input", "arguments": {"input_job_id": row.id}}
        if payload.get("run_job_id"):
            value["run_job_id"] = payload["run_job_id"]
    if kind == "run" or kind.startswith("predictive:"):
        handle = payload.get("result_handle")
        stage = payload.get("postprocessing_stage")
        value["postprocessing_stage"] = stage
        value["fit"] = "available" if handle else "not_available"
        # Later stages mean production returned, including unsupported/not-applicable
        # outcomes. Only the saved result reader establishes actual output availability.
        value["probability_production"] = (
            "not_applicable"
            if row.binding.get("plan", {}).get("specification", {}).get("terms") == []
            else "finished"
            if handle and (stage in {"ess", "predictive"} or row.status == "succeeded")
            else "running"
            if stage == "probability" and row.status in ACTIVE
            else "not_ready"
        )
        if handle:
            value["result_read"] = {"tool": "analysis.result", "arguments": {"result_id": handle}}
        value["predictive"] = {
            check: {
                "status": status,
                "read": {
                    "tool": "analysis.predictive",
                    "arguments": {
                        "input_job_id": payload["input_job_id"],
                        "kind": check,
                        "result_id": handle if check == "posterior" else None,
                    },
                },
                **(
                    {"error": payload["predictive"]["errors"][check]}
                    if check in payload.get("predictive", {}).get("errors", {})
                    else {}
                ),
            }
            for check, status in (payload.get("predictive") or {}).items()
            if check in {"prior", "posterior"} and payload.get("input_job_id")
        }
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
            rows = list(_rows(session, record, identity))
            unready = _unready_preparation_origins(rows)
            for kind, row, context in rows:
                state = describe(kind, row)
                work.append(state)
                if not _waits_for_sibling(kind, row, unready) and _pending_notice(
                    session, identity, kind, row, context
                ):
                    notices.add((kind, row.id, state["generation"], state["status"]))
            return work, notices
        origins = _origin_turns(session, research_id, task_id, generation)
        work = []
        candidates = (
            session.scalars(select(TaskRow).where(TaskRow.research_id == research_id))
            if assistant.MULTI_AGENT_ENABLED else ()
        )
        for row in candidates:
            worker = row.payload.get("worker") or {}
            if (
                not row.payload.get("worker_continuation_task_id")
                and (worker.get("parent_task_id"), worker.get("parent_generation")) in origins
            ):
                work.append(describe("worker", row))
        for row in session.scalars(select(CodeRunRow).where(CodeRunRow.research_id == research_id)):
            context = row.payload.get("task_context") or {}
            if (
                row.payload.get("background")
                and (context.get("task_id"), context.get("generation")) in origins
            ):
                work.append(describe("code", row))
        for row in session.scalars(
            select(RelationshipJobRow).where(RelationshipJobRow.research_id == research_id)
        ):
            for kind, context in _diagnostic_contexts(row):
                origin = context.get("task_context") or {}
                if (
                    origin.get("task_id"),
                    origin.get("generation"),
                ) in origins:
                    work.append(describe(kind, row))
        return work, set()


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
        for kind, row, context in _rows(session, record, delegation_id):
            if (kind, row.id, _generation(kind, row), _status(kind, row)) in observed and (
                _pending_notice(session, delegation_id, kind, row, context)
            ):
                _record_delivery(kind, row, context, task.id)
        session.commit()


def _pending_delivery_ids(source):
    """The finish receipt identifies the work promised to this discussion."""
    result = source.payload.get("result") or {}
    return {
        item["id"].removeprefix("pending:")
        for item in (result.get("delivery") or {}).get("items", [])
        if item["id"].startswith("pending:") and item["state"] == "blocked"
    }


def outstanding_code_ids(session, origin, current):
    """Follow only receipts on this background line. A local answer covers its own notice."""
    pending = _pending_delivery_ids(origin)
    line = set()
    turn = current
    while turn is not None and turn.id != origin.id:
        parent = background_parent(turn)
        if turn.id in line or parent is None or not _inherits_background(turn, parent):
            return _pending_delivery_ids(origin)
        line.add(turn.id)
        if (turn.payload.get("result") or {}).get("disposition") in {"wait_background", "deliver"}:
            pending &= _pending_delivery_ids(turn)
        turn = session.get(TaskRow, parent[0])
        if turn is None or turn.generation != parent[1]:
            return _pending_delivery_ids(origin)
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


def mark_ess(row):
    """Mark an ESS completion in the same transaction as its saved terminal status."""
    context = row.binding.get("ess_context") or {}
    if context.get("task_context"):
        _set_diagnostic_context(
            row,
            "ess",
            {
                **context,
                "background_notice": {
                    "delegation_id": context.get("delegation_id"),
                    "generation": row.generation,
                    "pending": True,
                },
            },
        )


def mark(row, delegation_id, *, predictive_kind=None):
    if not delegation_id and not predictive_kind:
        return False
    notice = {
        "delegation_id": delegation_id,
        "generation": row.generation
        if not isinstance(row, CodeRunRow)
        else (row.payload.get("task_context") or {}).get("generation"),
        "pending": True,
    }
    if predictive_kind:
        context = row.binding["predictive_retry_contexts"][predictive_kind]
        _set_diagnostic_context(
            row, "predictive:" + predictive_kind, {**context, "background_notice": notice}
        )
    else:
        storage = row.payload if isinstance(row, CodeRunRow) else row.binding
        previous = storage.get("background_notice")
        if previous and previous.get("generation") == notice["generation"]:
            return False
        if isinstance(row, CodeRunRow):
            row.payload = {**row.payload, "background_notice": notice}
        else:
            row.binding = {**row.binding, "background_notice": notice}

    return True


def stop(session, service, record, delegation_id):
    """Stop the actual work in the caller's existing transaction; never restart it."""
    from grammosaic.app.preparations.contracts import StopPreparation
    from grammosaic.app.relationships.contracts import StopJob
    from grammosaic.research.workspace import now

    for kind, row, _ in list(_rows(session, record, delegation_id)):
        if _status(kind, row) not in ACTIVE:
            continue
        if kind == "worker":
            _stop_worker(session, service, record, row)
        elif kind == "code":
            row.payload = {
                **row.payload,
                "status": "stopped",
                "error": "Research mandate stopped",
                "finished_at": now(),
            }
        elif kind == "preparation":
            service.preparations.stop_in_session(
                session,
                record.owner_id,
                record.id,
                row.id,
                StopPreparation(
                    operation_id="mandate-stop-" + row.id, expected_generation=row.generation
                ),
            )
        else:
            service.relationships.stop_in_session(
                session,
                record.owner_id,
                record.id,
                row.id,
                StopJob(
                    operation_id="mandate-stop-" + row.id + ":" + kind,
                    expected_generation=row.generation,
                ),
            )


def stop_for_task(session, service, record, task_id, generation):
    """Cancel only work authorized by this precise ordinary user turn."""
    from grammosaic.app.relationships.contracts import StopJob
    from grammosaic.research.workspace import now

    origins = _origin_turns(session, record.id, task_id, generation)
    for row in session.scalars(select(TaskRow).where(TaskRow.research_id == record.id)):
        worker = row.payload.get("worker") or {}
        if (worker.get("parent_task_id"), worker.get("parent_generation")) in origins:
            _stop_worker(session, service, record, row)
    for row in session.scalars(select(CodeRunRow).where(CodeRunRow.research_id == record.id)):
        context = row.payload.get("task_context") or {}
        if (context.get("task_id"), context.get("generation")) in origins and row.payload.get(
            "status"
        ) in ACTIVE:
            row.payload = {
                **row.payload,
                "status": "stopped",
                "error": "Originating user turn stopped",
                "finished_at": now(),
            }
    for row in session.scalars(
        select(RelationshipJobRow).where(RelationshipJobRow.research_id == record.id)
    ):
        for kind, context in _diagnostic_contexts(row):
            origin = context.get("task_context") or {}
            if (origin.get("task_id"), origin.get("generation")) in origins and _status(
                kind, row
            ) in ACTIVE:
                service.relationships.stop_in_session(
                    session,
                    record.owner_id,
                    record.id,
                    row.id,
                    StopJob(
                        operation_id=f"turn-stop-{task_id}-{generation}-{row.id}",
                        expected_generation=row.generation,
                    ),
                )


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
    runtime = service.actions.runtime
    if getattr(runtime, "closing", False):
        return
    tasks = []
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        identities = [
            d["id"]
            for d in record.payload.get("delegations", [])
            if d["deliverable"] == "research"
            and (not recovery_id or d["id"] == recovery_id)
            and d["status"] in {"active", "waiting", "delivering", "failed"}
        ]
        missing_source = any(
            not d.get("task_id")
            for d in record.payload.get("delegations", [])
            if d["id"] in identities
        )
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
            if source is not None and source.status not in {"succeeded", "stopped", "failed"}:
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
            unready = _unready_preparation_origins(rows)
            nonstopped_preparation_origins = {
                row.binding.get("preparation_overview_origin")
                for kind, row, _ in rows
                if kind == "preparation" and row.status != "stopped"
            }
            for kind, row, context in rows:
                # Failed deliveries remain visible to a user-requested continuation,
                # but must not cause an automatic provider-failure retry loop.
                if not _waits_for_sibling(kind, row, unready) and _pending_notice(
                    session, identity, kind, row, context
                ) and (
                    _notice(row, context) or {}
                ).get("pending"):
                    origin = (
                        row.binding.get("preparation_overview_origin")
                        if kind == "preparation" else None
                    )
                    if kind == "code":
                        task_context = row.payload.get("task_context") or {}
                        parent = session.get(TaskRow, task_context["task_id"])
                        if (
                            parent is not None
                            and parent.generation == task_context.get("generation")
                            and parent.status == "succeeded"
                            and row.id not in outstanding_code_ids(session, parent, source)
                        ):
                            _record_delivery(kind, row, context, parent.id)
                            continue
                    if origin and row.status == "stopped" and (
                        origin not in nonstopped_preparation_origins
                    ):
                        _record_delivery(kind, row, context, None)
                    else:
                        notices.append((kind, row, context))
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
                    json.dumps(describe(kind, row), ensure_ascii=False) for kind, row, _ in notices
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
            if value.get("comparison_delivery") and any(
                kind == "preparation" and row.id == value.get("preparation_job_id")
                for kind, row, _ in notices
            ):
                child.payload = {
                    **child.payload, "comparison_delivery": value["comparison_delivery"]
                }
            for kind, row, context in notices:
                _record_delivery(kind, row, context, child_id)
            session.commit()
            tasks.append(child_id)
    if recovery_id:
        return
    for identity in tasks:
        runtime.submit(owner, research_id, service.actions.tasks.get(owner, research_id, identity))
    _deliver_task_diagnostics(service, owner, research_id)


def _deliver_task_diagnostics(service, owner, research_id):
    """A user turn can own a calculation without creating a research mandate."""
    runtime = service.actions.runtime
    children = []
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        grouped = {}
        for row in session.scalars(
            select(RelationshipJobRow).where(RelationshipJobRow.research_id == research_id)
        ):
            for kind, context in _diagnostic_contexts(row):
                notice = context.get("background_notice") or {}
                if context.get("delegation_id") or not notice.get("pending"):
                    continue
                origin = context.get("task_context") or {}
                source = (
                    session.get(TaskRow, origin.get("task_id")) if origin.get("task_id") else None
                )
                if (
                    source is None
                    or source.research_id != research_id
                    or source.generation != origin.get("generation")
                    or source.status != "succeeded"
                ):
                    continue
                if notice.get("generation") != row.generation or _status(kind, row) in ACTIVE:
                    continue
                current = latest_background_turn(session, source)
                if current is None or current.status != "succeeded":
                    continue
                grouped.setdefault(current.id, (current, []))[1].append((row, kind, context))
        for source, notices in grouped.values():
            newer = session.scalar(
                select(TaskRow.id)
                .where(
                    TaskRow.research_id == research_id,
                    TaskRow.status.in_(["queued", "running", "waiting_for_input"]),
                    TaskRow.payload["created_at"].as_string() >= source.payload["created_at"],
                )
                .limit(1)
            )
            if newer is not None:
                continue
            message = (
                "The authorized diagnostic work has finished. Read its exact saved products "
                "and continue the original user request.\n"
                + "\n".join(
                    json.dumps(describe(kind, row), ensure_ascii=False) for row, kind, _ in notices
                )
            )
            child = service.actions._continue(
                session,
                record,
                source,
                owner,
                message,
                resources=source.payload["resources"],
                continuation_reason="background_work",
            )
            for row, kind, context in notices:
                _set_diagnostic_context(
                    row,
                    kind,
                    {
                        **context,
                        "background_notice": {
                            **context["background_notice"],
                            "pending": False,
                            "delivered_task_id": child,
                        },
                    },
                )
            children.append(child)
        session.commit()
    for child in children:
        runtime.submit(owner, research_id, service.actions.tasks.get(owner, research_id, child))
