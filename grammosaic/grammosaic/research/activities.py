"""Research organization over original messages, work and immutable source identities."""

import hashlib
import json
from typing import Literal
from uuid import uuid4

from pydantic import Field
from sqlalchemy import func, select

from grammosaic.app import storage as s
from grammosaic.app.relationships.published import published_result_binding
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation

SourceKind = Literal[
    "task",
    "message",
    "operation",
    "material",
    "analysis",
    "plan",
    "code",
    "visualization",
    "report",
    "preparation",
    "job",
    "result",
    "record",
    "reduction",
    "file",
    "literature",
    "revision",
    "transform",
]


class ActivitySourceRef(Model):
    kind: SourceKind
    id: str = Field(min_length=1)


class ActivityRelation(Model):
    target_id: str = Field(
        min_length=1,
        description="Existing related activity. progression: this activity builds on the target; "
        "correction: this activity revises the target; contrast: this activity compares with it.",
    )
    kind: Literal["progression", "contrast", "correction"]
    record_id: str = Field(min_length=1)


class ReviewedChange(Model):
    record_id: str | None = None
    needs_review: bool = False
    previous_title: str | None = None
    title: str
    previous: str
    current: str
    reason: str


class Activity(Model):
    id: str
    parent_id: str | None = None
    title: str
    question: str = ""
    created_at: str
    updated_at: str
    relations: list[ActivityRelation] = Field(default_factory=list)
    reviewed_change: ReviewedChange | None = None


class SaveActivity(Operation):
    id: str | None = None
    parent_id: str | None = None
    title: str = Field(min_length=1)
    question: str = ""


class AssociateSources(Operation):
    activity_id: str
    sources: list[ActivitySourceRef] = Field(min_length=1)
    primary: bool = True


class HistorySource(Model):
    ref: ActivitySourceRef
    title: str
    status: str | None = None
    created_at: str | None = None
    task_id: str | None = None
    activity_ids: list[str] = Field(default_factory=list)
    primary_activity_id: str | None = None
    read: str
    details: dict = Field(default_factory=dict)


class HistoryOverview(Model):
    research_id: str
    activities: list[Activity]
    sources: list[HistorySource]
    total: int
    ungrouped_count: int
    next_offset: int | None = None


ROW_SOURCES = {
    "code": s.CodeRunRow,
    "visualization": s.VisualizationRow,
    "report": s.ReportRow,
    "preparation": s.PreparationRow,
    "job": s.RelationshipJobRow,
    "record": s.MemoryRow,
    "reduction": s.ReductionRow,
    "revision": s.RevisionRecord,
    "transform": s.TransformRow,
}


def _activity(session, research_id, identity):
    row = session.get(s.ResearchActivityRow, identity)
    if row is None or row.research_id != research_id:
        raise NotFoundError("研究活动不存在。")
    return row


def _links(session, research_id, kind=None, source_id=None):
    query = select(s.ActivitySourceRow).where(s.ActivitySourceRow.research_id == research_id)
    if kind is not None:
        query = query.where(s.ActivitySourceRow.kind == kind)
    if source_id is not None:
        query = query.where(s.ActivitySourceRow.source_id == source_id)
    return list(session.scalars(query))


def _membership(links):
    identities = list(dict.fromkeys(row.activity_id for row in links if row.activity_id))
    primary = next((row.activity_id for row in links if row.primary and row.activity_id), None)
    return identities, primary


def task_memberships(session, research_id, *, parents=None, links=None):
    """Use explicit organization first, then current ownership of the source turn."""
    if parents is None:
        parents = dict(session.execute(
            select(s.TaskRow.id, s.TaskRow.payload["parent_id"].as_string())
            .where(s.TaskRow.research_id == research_id)
        ).all())
    if links is None:
        links = _links(session, research_id, "task")
    grouped = {}
    for row in links:
        if row.kind == "task":
            grouped.setdefault(row.source_id, []).append(row)
    memberships = {}

    def read(identity, seen):
        if identity in seen:
            return [], None
        if identity in memberships:
            return memberships[identity]
        rows = grouped.get(identity, [])
        parent = parents.get(identity)
        ids, primary = _membership(
            [row for row in rows if row.explicit or not row.primary] if parent else rows
        )
        if parent and primary is None:
            inherited, primary = read(parent, seen | {identity})
            ids = list(dict.fromkeys([*ids, *inherited]))
        memberships[identity] = (ids, primary)
        return memberships[identity]

    for identity in parents:
        read(identity, set())
    return memberships


def _link(
    session,
    record,
    ref,
    activity_id=None,
    *,
    primary=False,
    task_id=None,
    details=None,
    explicit=False,
):
    from grammosaic.research.workspace import now

    if activity_id is not None:
        _activity(session, record.id, activity_id)
    key = hashlib.sha256(
        json.dumps([record.id, ref.kind, ref.id, activity_id]).encode()
    ).hexdigest()
    row = session.get(s.ActivitySourceRow, key)
    if row is not None and details is not None and row.payload != details:
        raise ConflictError("原操作身份已用于不同的研究操作。")
    links = _links(session, record.id, ref.kind, ref.id)
    if primary:
        for old in links:
            old.primary = False
    if row is None:
        row = s.ActivitySourceRow(
            id=key,
            research_id=record.id,
            activity_id=activity_id,
            kind=ref.kind,
            source_id=ref.id,
            primary=primary,
            explicit=explicit,
            task_id=task_id,
            payload=details or {},
            created_at=now(),
        )
        session.add(row)
    else:
        row.primary = row.primary or primary
        row.explicit = row.explicit or explicit
    session.flush()
    return row


def bind_task(session, research, task, activity_id=None, references=None, source_task_id=None):
    if task.research_id != research.id:
        raise NotFoundError("任务不属于本研究。")
    existing = _links(session, research.id, "task", task.id)
    own_ids, own_primary = _membership(existing)
    inherited_ids, inherited_primary = [], None
    if source_task_id and source_task_id != task.id:
        parent = session.get(s.TaskRow, source_task_id)
        if parent is None or parent.research_id != research.id:
            raise NotFoundError("接续任务不属于本研究。")
        inherited_ids, inherited_primary = task_memberships(session, research.id).get(
            parent.id, ([], None)
        )
    selected = activity_id or own_primary or inherited_primary
    ids = list(dict.fromkeys([*own_ids, *inherited_ids, *([selected] if selected else [])]))
    # An actual attachment can associate work with several activities, without
    # choosing an adopted activity or reading the user's current browser tab.
    for ref in references or []:
        request = ref.get("request", ref)
        kind = request.get("kind")
        identity = next(
            (
                request[key]
                for key in ("material_id", "plan_id", "run_id", "visualization_id", "id")
                if request.get(key)
            ),
            None,
        )
        if kind and identity:
            related, _ = _membership(_links(session, research.id, kind, identity))
            ids.extend(identity for identity in related if identity not in ids)
    for identity in ids or [None]:
        _link(
            session,
            research,
            ActivitySourceRef(kind="task", id=task.id),
            identity,
            primary=identity == selected,
            task_id=task.id,
            explicit=activity_id is not None,
        )


def bind_message(session, research, task, event_id):
    event = session.get(s.EventRow, event_id)
    if event is None or event.task_id != task.id or task.research_id != research.id:
        raise NotFoundError("消息不属于本研究任务。")
    # Membership follows the actual turn until a message is explicitly grouped.
    _link(session, research, ActivitySourceRef(kind="message", id=str(event.id)), task_id=task.id)


def _refs(values):
    """Retain object identity/adoption only, never copy observations into history."""
    refs = []
    for value in values or []:
        if not isinstance(value, dict):
            continue
        item = {
            k: value[k]
            for k in ("kind", "id", "name", "title", "artifact_name", "adoption", "measurement")
            if k in value
        }
        if "run_id" in value:
            item.update(kind="code", id=value["run_id"])
        if item and item not in refs:
            refs.append(item)
    return refs


def operation_outputs(session, record, code_owners, *, links=None):
    """Project actual saved material/plan outputs, excluding cited inputs and targets."""
    material_ids = {item["id"] for item in record.payload.get("materials", [])}
    plan_ids = {item["id"] for item in record.payload.get("plans", [])}
    if links is None:
        payload = s.ActivitySourceRow.payload
        rows = session.execute(
            select(
                s.ActivitySourceRow.task_id,
                payload["operation"].as_string(),
                payload["outputs"],
                payload["targets"],
            ).where(
                s.ActivitySourceRow.research_id == record.id,
                s.ActivitySourceRow.kind == "operation",
                payload["outcome"].as_string() == "succeeded",
                (func.json_array_length(payload, "$.outputs") > 0)
                | (payload["operation"].as_string() == "analysis_configuration_saved"),
            ).distinct()
        )
    else:
        rows = (
            (row.task_id, row.payload.get("operation"), row.payload.get("outputs"),
             row.payload.get("targets"))
            for row in links
            if row.kind == "operation" and row.payload.get("outcome") == "succeeded"
        )
    results = set()
    for task_id, operation, outputs, targets in rows:
        targets = targets or []
        if not task_id and operation == "save_code_measurement":
            # A substitute may have registered the material outside a live
            # tool call. The exact source execution retains the turn identity.
            task_id = next(
                (code_owners.get(t["id"]) for t in targets if t["kind"] == "code"), None
            )
        if not task_id:
            continue
        for output in outputs or []:
            identity = output.get("id")
            if identity in material_ids:
                results.add((task_id, "material", identity))
        if operation == "analysis_configuration_saved":
            for target in targets:
                if target["kind"] == "plan" and target["id"] in plan_ids:
                    results.add((task_id, "plan", target["id"]))
    return sorted(results)


def record_operation_sources(
    session, record, *, operation_id, operation, origin, inputs, outputs, targets, outcome
):
    if outcome not in {"succeeded", "submitted"}:
        raise InvalidInputError("只登记已完成变更或实际提交。")
    origin = origin.model_dump(mode="json") if isinstance(origin, Model) else (origin or {})
    task_id = origin.get("task_id")
    ids, primary = [], None
    if task_id:
        task = session.get(s.TaskRow, task_id)
        if task is None or task.research_id != record.id:
            raise NotFoundError("操作任务不属于本研究。")
        origin = {**origin, "generation": task.generation}
        ids, primary = task_memberships(session, record.id).get(task_id, ([], None))
    target_refs = [t.model_dump(mode="json") if isinstance(t, Model) else t for t in targets or []]
    if not task_id:
        for ref in target_refs:
            related, _ = _membership(_links(session, record.id, ref["kind"], ref["id"]))
            ids.extend(identity for identity in related if identity not in ids)
        primary = ids[0] if len(ids) == 1 else None
    details = dict(
        operation=operation,
        operation_id=operation_id,
        outcome=outcome,
        origin=origin,
        inputs=_refs(inputs),
        outputs=_refs(outputs),
        targets=target_refs,
    )
    ref = ActivitySourceRef(kind="operation", id=operation_id + ":" + operation)
    for identity in ids or [None]:
        _link(
            session,
            record,
            ref,
            identity,
            primary=identity == primary,
            task_id=task_id,
            details=details,
        )
    # Actual outputs retain their common identity. They remain distinct from
    # cited inputs and do not become stages merely because they were created.
    for item in [*_refs(outputs), *target_refs]:
        kind = item.get("kind")
        if kind in {
            "material",
            "plan",
            "analysis",
            "code",
            "visualization",
            "report",
            "preparation",
            "job",
            "result",
            "reduction",
        } and item.get("id"):
            for identity in ids or [None]:
                _link(
                    session,
                    record,
                    ActivitySourceRef(kind=kind, id=item["id"]),
                    identity,
                    primary=identity == primary,
                    task_id=task_id,
                )


def write_activity(session, record, command):
    """Shared activity mutation inside the caller's organization transaction."""
    from grammosaic.research.workspace import now

    if not command.title.strip():
        raise InvalidInputError("活动标题不能为空。")
    identity = command.id or uuid4().hex
    prior = _activity(session, record.id, identity) if command.id else None
    parent_id = (
        command.parent_id
        if prior is None or "parent_id" in command.model_fields_set
        else prior.parent_id
    )
    parent = parent_id
    seen = {identity}
    while parent:
        if parent in seen:
            raise InvalidInputError("活动归组不能形成循环。")
        seen.add(parent)
        parent = _activity(session, record.id, parent).parent_id
    stamp = now()
    value = Activity(
        id=identity,
        parent_id=parent_id,
        title=command.title.strip(),
        question=(
            command.question
            if prior is None or "question" in command.model_fields_set
            else prior.payload["question"]
        ),
        relations=prior.payload.get("relations", []) if prior else [],
        created_at=prior.payload["created_at"] if prior else stamp,
        updated_at=stamp,
    )
    if prior is None:
        session.add(
            s.ResearchActivityRow(
                id=identity,
                research_id=record.id,
                parent_id=parent_id,
                payload=value.model_dump(mode="json"),
            )
        )
    else:
        prior.parent_id = parent_id
        prior.payload = value.model_dump(mode="json")
    session.flush()
    return value


def save(service, owner, research_id, command):
    from grammosaic.research.operation_receipts import read_receipt, request_digest

    command = SaveActivity.model_validate(command)
    digest = request_digest(
        "activity_save", research_id, command.id, command.model_dump(mode="json")
    )
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        receipt = read_receipt(session, owner, command.operation_id, digest)
        if receipt is not None:
            return Activity.model_validate(receipt["activity"])
        value = write_activity(session, record, command)
        session.add(
            s.ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result={"research_id": record.id, "activity": value.model_dump(mode="json")},
            )
        )
        session.commit()
    return value


def _summary(
    record, kind, identity, title, *, status=None, task_id=None, created=None, details=None
):
    from urllib.parse import quote

    endpoint = f"/api/researches/{record.id}/activities/sources"
    return HistorySource(
        ref=ActivitySourceRef(kind=kind, id=str(identity)),
        title=title,
        status=status,
        task_id=task_id,
        created_at=created,
        details=details or {},
        read=f"{endpoint}/{kind}/{quote(str(identity), safe='')}",
    )


def _task_source_rows(session, research_id):
    task = s.TaskRow
    columns = [
        task.id,
        task.status,
        task.payload["question"].as_string().label("title"),
        task.payload["created_at"].as_string().label("created"),
        task.payload["parent_id"].as_string().label("parent_id"),
        task.payload["withdrawn"].as_boolean().label("withdrawn"),
    ]
    return session.execute(select(*columns).where(task.research_id == research_id))


def _task_sources(record, tasks):
    for task in tasks:
        if task.withdrawn:
            continue
        yield _summary(
            record,
            "task",
            task.id,
            task.title or "研究工作",
            status=task.status,
            task_id=task.id,
            created=task.created,
        )


def _source_title(model):
    return func.coalesce(model.payload["title"].as_string(), model.payload["name"].as_string(),
                         model.payload["definition"]["name"].as_string())


def _source_task(model):
    return func.coalesce(model.payload["source_task"].as_string(), model.payload["source_task_id"].as_string(),
                         model.payload["origin"]["task_id"].as_string(), model.payload["execution_origin"]["task_id"].as_string(),
                         model.payload["task_context"]["task_id"].as_string())


def _result_task(job):
    return func.coalesce(job.payload["execution_origin"]["task_id"].as_string(),
                         job.payload["origin"]["task_id"].as_string())


def _stored_sources(session, record, kinds):
    from grammosaic.app.reports import visible_report

    for kind, model in kinds.items():
        identity = model.variable_id if kind == "transform" else model.id
        for row in session.execute(
            select(
                identity.label("id"),
                _source_title(model).label("title"),
                func.coalesce(
                    model.payload["created_at"].as_string(),
                    model.payload["updated_at"].as_string(),
                    model.payload["research"]["updated_at"].as_string(),
                ).label("created"),
                (
                    model.status
                    if hasattr(model, "status")
                    else model.payload["status"].as_string()
                ).label("status"),
                _source_task(model).label("task_id"),
                func.coalesce(
                    model.payload["source_task_generation"].as_integer(),
                    model.payload["task_context"]["generation"].as_integer(),
                    model.payload["origin"]["generation"].as_integer(),
                ).label("generation"),
                func.coalesce(
                    model.payload["execution_origin"]["message_event_id"].as_integer(),
                    model.payload["origin"]["message_event_id"].as_integer(),
                ).label("message_event_id"),
            ).where(
                model.research_id == record.id,
                *([visible_report()] if kind == "report" else []),
            )
        ):
            yield _summary(
                record,
                kind,
                row.id,
                row.title or kind,
                status=row.status,
                task_id=row.task_id,
                created=row.created,
                details={
                    key: value for key, value in (
                        ("generation", row.generation), ("message_event_id", row.message_event_id)
                    ) if value is not None
                },
            )


def _guidance_sources(record):
    from grammosaic.research.records import _guidance

    for entry in _guidance(record):
        yield _summary(
            record,
            "record",
            entry.id,
            entry.title or "专业指导",
            task_id=entry.source_task,
            created=entry.created_at,
            status=entry.status,
        )


def _catalog(session, record, *, links=None, messages=None, include_operations=True, work_runs=None, tasks=None):
    """Read identity projections, not code, source rows or full task receipts."""
    values = {}

    def add(item):
        values[(item.ref.kind, item.ref.id)] = item

    from grammosaic.research.analyses import owner_of

    # Both are plan sources, but a working plan and its saved numerical
    # specification have independent identities and readers. Never replace a
    # frozen specification with the current editable method.
    for plan in record.payload.get("plans", []):
        add(
            _summary(
                record,
                "plan",
                plan["id"],
                plan["title"],
                created=plan.get("created_at"),
                details={
                    "plan_type": "working",
                    "workspace_plan_id": plan["id"],
                    "analysis_id": owner_of(record, "workspace_plan_ids", plan["id"]),
                    "version": plan["version"],
                },
            )
        )
    model = s.RelationshipPlanRow
    for row in session.execute(
        select(
            model.id,
            model.revision,
            func.coalesce(
                model.payload["workspace_plan"]["title"].as_string(),
                model.payload["title"].as_string(),
            ).label("title"),
            model.payload["created_at"].as_string().label("created"),
            model.payload["workspace_plan"]["id"].as_string().label("workspace_plan_id"),
        ).where(model.research_id == record.id)
    ):
        add(
            _summary(
                record,
                "plan",
                row.id,
                row.title or "数值方案",
                created=row.created,
                details={
                    "plan_type": "numerical",
                    "workspace_plan_id": row.workspace_plan_id,
                    "analysis_id": owner_of(record, "relationship_plan_ids", row.id),
                    "revision": row.revision,
                },
            )
        )

    for item in _task_sources(record, tasks if tasks is not None else _task_source_rows(session, record.id)):
        add(item)
    if messages is None:
        messages = session.execute(
            select(
                s.EventRow.id,
                s.EventRow.task_id,
                s.EventRow.payload["kind"].as_string().label("kind"),
                s.EventRow.payload["at"].as_string().label("at"),
                s.EventRow.payload["data"]["source"].as_string().label("source"),
            )
            .join(s.TaskRow)
            .where(
                s.TaskRow.research_id == record.id,
                _discussion_events(),
            )
        )
    for event in messages:
        add(
            _summary(
                record,
                "message",
                event.id,
                "助手回复"
                if event.kind in {"reply", "result", "model_completed"}
                else "后台接续"
                if event.source == "host_continuation"
                else "用户消息",
                task_id=event.task_id,
                created=event.at,
                details={"source": event.source, "event_kind": event.kind},
            )
        )
    # The work catalog needs navigable objects, their owners and judgments.
    # A method run already supplies its job and the bound, readable result.
    stored = ROW_SOURCES if work_runs is None else {
        kind: ROW_SOURCES[kind] for kind in ("code", "visualization", "report", "preparation", "record")
    }
    for item in _stored_sources(session, record, stored):
        add(item)
    for key, kind in [
        ("materials", "material"),
        ("analyses", "analysis"),
        ("files", "file"),
        ("literature", "literature"),
    ]:
        if work_runs is not None and kind in {"file", "literature"}:
            continue
        for item in record.payload.get(key, []):
            add(
                _summary(
                    record,
                    kind,
                    item.get("id", item.get("work_id")),
                    item.get("name") or item.get("title") or kind,
                )
            )
    for item in _guidance_sources(record):
        add(item)
    if work_runs is not None:
        for row in work_runs:
            add(_summary(record, "job", row.id, row.job_title or "job", status=row.status,
                         created=row.created_at, task_id=row.task_id))
            if row.result_id:
                add(_summary(record, "result", row.result_id, "分析结果", status="saved",
                             created=row.result_created, task_id=row.result_task,
                             details={"job_id": row.id}))
    else:
        for row in session.execute(
            select(
                s.RelationshipResultRow.id,
                s.RelationshipResultRow.run_id,
                s.RelationshipResultRow.payload["created_at"].as_string().label("created"),
                _result_task(s.RelationshipJobRow).label("task_id"),
            )
            .select_from(s.RelationshipResultRow)
            .join(s.RelationshipJobRow, published_result_binding())
            .where(s.RelationshipJobRow.research_id == record.id)
        ):
            add(
                _summary(
                    record,
                    "result",
                    row.id,
                    "分析结果",
                    status="saved",
                    created=row.created,
                    task_id=row.task_id,
                    details={"job_id": row.run_id},
                )
            )
    if links is None:
        links = _links(session, record.id)
    if include_operations:
        for row in links:
            if row.kind == "operation":
                original = values.get(("record", f"operation:{record.id}:{row.source_id}"))
                add(
                    _summary(
                        record,
                        "operation",
                        row.source_id,
                        row.payload["operation"],
                        status=row.payload["outcome"],
                        task_id=row.task_id,
                        created=original.created_at
                        if original and original.created_at
                        else row.created_at,
                        details=row.payload,
                    )
                )
    products = operation_outputs(
        session,
        record,
        {identity: item.task_id for (kind, identity), item in values.items() if kind == "code"},
        links=links,
    )
    creators = {}
    for task_id, kind, identity in products:
        creators.setdefault((kind, identity), set()).add(task_id)
    for key, task_ids in creators.items():
        if key in values and len(task_ids) == 1:
            values[key].task_id = next(iter(task_ids))
    return values


def _discussion_events():
    from sqlalchemy import or_

    from grammosaic.assistant.tasks.session import visible_history_events

    kind = s.EventRow.payload["kind"].as_string()
    return or_(
        kind.in_(["message", "reply", "result"]),
        (kind == "model_completed") & visible_history_events(),
    )


def _stored_activities(session, research_id):
    return {
        row.id: Activity.model_validate(row.payload)
        for row in session.scalars(select(s.ResearchActivityRow).where(
            s.ResearchActivityRow.research_id == research_id
        ))
    }


def judgment_activity_sources(entry, by_id):
    """Look for the affected activity through prior revisions, then the review itself."""
    seen = {entry.id}
    prior = by_id.get(entry.supersedes)
    while prior is not None and prior.id not in seen:
        seen.add(prior.id)
        yield "record", prior.id
        if prior.source_task:
            yield "task", prior.source_task
        prior = by_id.get(prior.supersedes)
    yield "record", entry.id
    if entry.source_task:
        yield "task", entry.source_task


def activity_readings(session, research_id, *, entries=None):
    """Project a treated review onto the activity that owns the affected interpretation."""
    activities = _stored_activities(session, research_id)
    if not activities:
        return []
    task = s.TaskRow
    reviewed = {}
    for resolution in session.scalars(select(task.payload["review_resolution"]).where(
        task.research_id == research_id,
        task.payload["review_resolution"].as_string().is_not(None),
    ).order_by(task.payload["updated_at"].as_string().desc(), task.id)):
        if resolution and any(r.get("disposition") == "revised" for r in resolution.get("responses", [])):
            for identity in resolution.get("record_ids", []):
                reviewed.setdefault(identity, resolution.get("summary") or "")

    from grammosaic.research.memory_contracts import record_reading
    from grammosaic.research.records import read_records

    if entries is None:
        entries = read_records(session, session.get(s.ResearchRecord, research_id))
    by_id = {entry.id: entry for entry in entries}
    candidates = sorted(
        (entry for entry in entries if entry.supersedes in by_id
         and record_reading(entry) != "history"
         and (record_reading(entry) in {"current", "pending"} or entry.id in reviewed)),
        key=lambda entry: (entry.created_at or "", entry.source_revision or 0, entry.id),
        reverse=True,
    )
    if candidates:
        keys = {key for entry in candidates for _, key in judgment_activity_sources(entry, by_id)}
        memberships = {}
        for link in session.execute(
            select(s.ActivitySourceRow.kind, s.ActivitySourceRow.source_id,
                   s.ActivitySourceRow.activity_id, s.ActivitySourceRow.primary, s.ActivitySourceRow.explicit)
            .where(s.ActivitySourceRow.research_id == research_id,
                   s.ActivitySourceRow.source_id.in_(keys),
                   s.ActivitySourceRow.kind.in_(("record", "task")))
        ):
            memberships.setdefault((link.kind, link.source_id), []).append(link)
        owners = {}
        for key, links in memberships.items():
            ids, primary = _membership([link for link in links if link.explicit] or links)
            owners[key] = primary or (ids[0] if len(ids) == 1 else None)
        for entry in candidates:
            prior = by_id[entry.supersedes]
            for key in judgment_activity_sources(entry, by_id):
                activity = activities.get(owners.get(key))
                if activity:
                    if activity.reviewed_change is None:
                        activity.reviewed_change = ReviewedChange(
                            record_id=entry.id, previous_title=prior.title,
                            title=entry.title or entry.summary or entry.text,
                            previous=prior.summary or prior.text, current=entry.summary or entry.text,
                            reason=entry.revision_reason or reviewed.get(entry.id) or "",
                            needs_review=record_reading(entry) == "pending",
                        )
                    break
    return list(activities.values())


def _has_judgments(session, research_id):
    record = s.MemoryRow
    return session.scalar(select(record.id).where(
        record.research_id == research_id,
        (record.payload["record_type"].as_string() == "finding")
        | record.payload["supersedes"].as_string().is_not(None),
    ).limit(1)) is not None


def _overview(
    session, record, *, activity_id=None, offset=0, limit=100, ungrouped=False,
    messages=None, include_operations=True, turn_records_only=False, entries=None, work_runs=None,
):
    if activity_id is not None:
        _activity(session, record.id, activity_id)
    tasks = _task_source_rows(session, record.id).all()
    parents = {row.id: row.parent_id for row in tasks}
    if turn_records_only:
        activities = list(_stored_activities(session, record.id).values())
        links = list(session.scalars(select(s.ActivitySourceRow).where(
            s.ActivitySourceRow.research_id == record.id,
            s.ActivitySourceRow.kind.in_(("task", "record")),
        )))
        # Only turn membership and record links select the current scientific judgments.
        sources = (*_task_sources(record, tasks),
                   *_stored_sources(session, record, {"record": s.MemoryRow}),
                   *_guidance_sources(record))
        values = {(item.ref.kind, item.ref.id): item for item in sources}
    else:
        if entries is None:
            from grammosaic.research.records import read_records

            entries = read_records(session, record) if _has_judgments(session, record.id) else []
        activities = activity_readings(session, record.id, entries=entries)
        links = _links(session, record.id)
        values = _catalog(
            session, record, links=links, messages=messages, include_operations=include_operations,
            work_runs=work_runs, tasks=tasks,
        )
    if entries is not None:
        for entry in entries:
            if source := values.get(("record", entry.id)):
                source.status = entry.status
    by_source = {}
    for row in links:
        by_source.setdefault((row.kind, row.source_id), []).append(row)
    memberships = task_memberships(session, record.id, parents=parents, links=links)

    for key, item in values.items():
        own = by_source.get(key, [])
        ids, primary = _membership([row for row in own if row.explicit] if item.task_id else own)
        if item.task_id:
            inherited, task_primary = memberships.get(item.task_id, ([], None))
            ids = list(dict.fromkeys([*ids, *inherited]))
            primary = primary or task_primary
        if item.ref.kind == "result":
            inherited, job_primary = _membership(by_source.get(("job", item.details["job_id"]), []))
            ids = list(dict.fromkeys([*ids, *inherited]))
            primary = primary or job_primary
        item.activity_ids, item.primary_activity_id = ids, primary
    ungrouped_count = sum(item.primary_activity_id is None for item in values.values())
    selected = [
        item
        for item in values.values()
        if (activity_id is None or activity_id in item.activity_ids)
        and (not ungrouped or item.primary_activity_id is None)
    ]
    selected.sort(key=lambda item: (item.created_at or "", item.ref.kind, item.ref.id))
    if limit is None:
        limit = len(selected) or 1
    return HistoryOverview(
        research_id=record.id,
        activities=activities,
        sources=selected[offset : offset + limit],
        total=len(selected),
        ungrouped_count=ungrouped_count,
        next_offset=offset + limit if offset + limit < len(selected) else None,
    )


def read(service, owner, research_id, activity_id=None, *, offset=0, limit=100, ungrouped=False):
    if offset < 0 or not 1 <= limit <= 1000:
        raise InvalidInputError("读取分页参数无效。")
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        return _overview(
            session,
            record,
            activity_id=activity_id,
            offset=offset,
            limit=limit,
            ungrouped=ungrouped,
        )


def associate(service, owner, research_id, command):
    from grammosaic.research.operation_receipts import read_receipt, request_digest

    command = AssociateSources.model_validate(command)
    digest = request_digest(
        "activity_associate", research_id, command.activity_id, command.model_dump(mode="json")
    )
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        prior = read_receipt(session, owner, command.operation_id, digest)
        if prior is None:
            _activity(session, record.id, command.activity_id)
            catalog = _catalog(session, record)
            for ref in command.sources:
                source = catalog.get((ref.kind, ref.id))
                if source is None:
                    raise NotFoundError(f"关联来源不存在或不属于本研究：{ref.kind}/{ref.id}。")
                _link(
                    session,
                    record,
                    ref,
                    command.activity_id,
                    primary=command.primary,
                    task_id=source.task_id,
                    explicit=True,
                )
            session.add(
                s.ReceiptRecord(
                    owner_id=owner,
                    operation_id=command.operation_id,
                    request_hash=digest,
                    result={"research_id": record.id, "activity_id": command.activity_id},
                )
            )
            session.commit()
        return _overview(session, record, activity_id=command.activity_id)


def read_source(service, owner, research_id, kind, identity):
    if kind == "record":
        from grammosaic.research.records import read

        return read(service, owner, research_id, identity).model_dump(mode="json")
    with service.database.session() as session:
        if kind in ROW_SOURCES or kind in {"task", "operation", "result"}:
            service.require_owner(session, owner, research_id)
        else:
            record = service.owned(session, owner, research_id)
        missing = NotFoundError(f"研究来源不存在或不属于本研究：{kind}/{identity}。")
        if kind == "message":
            from grammosaic.research.history_reading import _read_message

            try:
                message = _read_message(session, record, identity)
            except NotFoundError as error:
                raise missing from error
            return message
        if kind == "task":
            from grammosaic.assistant.tasks.session import HistoryRead, read_history

            task = s.TaskRow
            if session.scalar(select(task.id).where(
                task.research_id == research_id, task.id == identity,
                func.coalesce(task.payload["withdrawn"].as_boolean(), False).is_(False),
            )) is None:
                raise missing
            return {
                "task_id": identity,
                "discussion": read_history(
                    service,
                    owner,
                    research_id,
                    HistoryRead(task_id=identity, limit=50, include_later=True),
                ),
            }
        if kind == "operation":
            links = _links(session, research_id, kind, identity)
            if not links:
                raise missing
            return links[0].payload
        if kind == "result":
            result = s.RelationshipResultRow
            payload = session.scalar(select(result.payload)
                .select_from(result).join(s.RelationshipJobRow, published_result_binding())
                .where(s.RelationshipJobRow.research_id == research_id, result.id == identity))
            if payload is None:
                raise missing
            return payload
        if kind == "plan" or kind in ROW_SOURCES:
            from grammosaic.app.reports import visible_report

            model = s.RelationshipPlanRow if kind == "plan" else ROW_SOURCES[kind]
            key = model.variable_id if kind == "transform" else model.id
            payload = session.scalar(select(model.payload).where(
                model.research_id == research_id, key == identity,
                *([visible_report()] if kind == "report" else []),
            ))
            if payload is not None:
                return payload
            if kind == "plan":
                try:
                    return service.plan_from_record(record, identity)
                except NotFoundError as error:
                    raise missing from error
            raise missing
        collection = {"material": "materials", "analysis": "analyses",
                      "file": "files", "literature": "literature"}.get(kind)
        item = next((item for item in record.payload.get(collection, [])
                     if item.get("id", item.get("work_id")) == identity), None)
        if item is None:
            raise missing
        if kind == "literature" and item.get("origin") in {"web", "upload"} and item.get("source_ref"):
            from grammosaic.app.evidence.references import saved_literature_context

            try:
                _, selection = saved_literature_context(
                    service, owner, research_id, item["source_ref"]
                )
                reading = selection.value
            except (NotFoundError, ValueError):
                return item
            return {
                **item,
                "reading_scope": reading["reading"]["scope"],
                "saved_reading": reading["content"],
            }
        return item
