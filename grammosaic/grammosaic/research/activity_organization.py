"""Organize actual research work without duplicating its scientific memory."""

from collections import Counter
from typing import Literal

from pydantic import Field
from sqlalchemy import text

from grammosaic.app import storage as s
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import activities as a
from grammosaic.research.objects import Operation


class ActivityParent(Model):
    id: str | None = None


class ActivityUpdate(Model):
    id: str | None = None
    title: str | None = Field(default=None, min_length=1)
    question: str | None = None
    parent: ActivityParent | None = Field(
        default=None,
        description="Null preserves the parent; {id:null} moves the activity to the root.",
    )
    sources: list[a.ActivitySourceRef] = Field(
        default_factory=list,
        description="Exact saved sources. Use the activity_source identities returned by "
        "the tool that retained, adopted or saved the work.",
    )
    primary: bool = True
    current_turn: Literal["primary", "related", "none"] = Field(
        default="primary",
        description="Associate this actual turn with the activity, "
        "or leave its grouping unchanged.",
    )
    relations: list[a.ActivityRelation] | None = Field(
        default=None,
        description="Null preserves outgoing relations; a list replaces them. Each relation "
        "uses an existing scientific finding, reason or expert-guidance record as its basis. "
        "Use record_id from activity_relation_basis in the saved record receipt.",
    )


class UpdateActivity(Operation, ActivityUpdate):
    pass


class ActivityRead(Model):
    activity_id: str | None = None
    sources: bool = False
    ungrouped: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=1000)


class ActivitySourceRead(Model):
    kind: a.SourceKind
    id: str = Field(min_length=1)


def update(service, owner, research_id, command, *, task_context=None):
    """One atomic organization change with the existing host operation identity."""
    from grammosaic.research.operation_receipts import read_receipt, request_digest

    command = UpdateActivity.model_validate(command)
    digest = request_digest(
        "activity_update", research_id, command.id, command.model_dump(mode="json")
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        if task is not None and task.payload.get("worker"):
            raise InvalidInputError("研究历程由主助手整理，子任务保留原工作归属。")
        receipt = read_receipt(session, owner, command.operation_id, digest)
        if receipt is not None:
            return {key: value for key, value in receipt.items() if key != "activity_edit"}
        old = a._activity(session, research_id, command.id) if command.id else None
        changed = [field for field in ("title", "question", "relations")
                   if getattr(command, field) is not None]
        if command.parent is not None:
            changed.append("parent_id")
        discussion_card = None
        if old is not None and task is not None:
            from grammosaic.research.activity_versions import for_discussion
            from grammosaic.research.branch_resources import resource_scope

            scope = resource_scope(session, record, task.id)
            if scope is not None:
                visible = for_discussion(session, record, [a.Activity.model_validate(old.payload)], scope)
                if not visible:
                    raise NotFoundError("研究活动不在当前讨论中。")
                discussion_card = visible[0]
        title = command.title if command.title is not None else old.payload["title"] if old else ""
        fields = {"id": command.id, "title": title, "operation_id": command.operation_id}
        if command.question is not None:
            fields["question"] = command.question
        if command.parent is not None:
            fields["parent_id"] = command.parent.id
        value = a.write_activity(
            session, record, a.SaveActivity(**fields), source_task_id=task.id if task else None
        )
        catalog = a._catalog(session, record)
        for ref in command.sources:
            source = catalog.get((ref.kind, ref.id))
            if source is None:
                raise NotFoundError(
                    f"Source was not found in this research: {ref.kind}:{ref.id}."
                )
            a._link(
                session,
                record,
                ref,
                value.id,
                primary=command.primary,
                task_id=source.task_id,
                explicit=True,
            )
        if command.relations is not None:
            for relation in command.relations:
                a._activity(session, research_id, relation.target_id)
                if relation.target_id == value.id:
                    raise InvalidInputError("研究关系需要两项不同活动。")
                if ("record", relation.record_id) not in catalog:
                    raise NotFoundError("研究关系需要本研究已保存的科学记录或专业意见。")
                original = session.get(s.MemoryRow, relation.record_id)
                if original is not None and original.payload.get("record_type") not in {
                    "finding",
                    "reason",
                    "expert_guidance",
                }:
                    raise InvalidInputError("研究关系需要已有发现、理由或专业意见。")
                a._link(
                    session,
                    record,
                    a.ActivitySourceRef(kind="record", id=relation.record_id),
                    value.id,
                    explicit=True,
                )
            value.relations = [
                a.ActivityRelation(target_id=target, kind=kind, record_id=identity)
                for target, kind, identity in dict.fromkeys(
                    (r.target_id, r.kind, r.record_id) for r in command.relations
                )
            ]
            a._activity(session, research_id, value.id).payload = value.model_dump(mode="json")
        if task is not None and command.current_turn != "none":
            a._link(
                session,
                record,
                a.ActivitySourceRef(kind="task", id=task.id),
                value.id,
                primary=command.current_turn == "primary",
                task_id=task.id,
                explicit=True,
            )
        if discussion_card is not None:
            value = discussion_card.model_copy(update={
                field: getattr(value, field) for field in [*changed, "updated_at"]
            })
        result = {
            "research_id": research_id,
            "activity": value.model_dump(mode="json"),
            "associated_sources": [ref.model_dump(mode="json") for ref in command.sources],
            "current_turn": command.current_turn if task is not None else "none",
            "read": {"tool": "workspace.activity.read", "activity_id": value.id},
        }
        session.add(
            s.ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result={**result, "activity_edit": {"task_id": task.id if task else None,
                                                    "fields": changed}},
            )
        )
        session.commit()
        return result


def summarize(overview, task_id=None, activity_id=None):
    """Small navigation memory; original scientific judgments keep their own reader."""
    current = next(
        (item for item in overview.sources if item.ref.kind == "task" and item.ref.id == task_id),
        None,
    )
    current_ids = list(current.activity_ids) if current is not None else []
    selected = {activity_id} if activity_id is not None else set(current_ids)
    by_id = {item.id: item for item in overview.activities}
    pending = list(selected)
    while pending:
        item = by_id.get(pending.pop())
        if item is not None and item.parent_id is not None and item.parent_id not in selected:
            selected.add(item.parent_id)
            pending.append(item.parent_id)
    summaries = []
    for activity in overview.activities:
        item = activity.model_dump(mode="json", exclude={"created_at", "updated_at", "reviewed_change"})
        item["read"] = {"tool": "workspace.activity.read", "activity_id": activity.id}
        if activity.id in selected:
            members = [source for source in overview.sources if activity.id in source.activity_ids]
            item["source_counts"] = dict(Counter(source.ref.kind for source in members))
            item["key_records"] = [
                {
                    "id": source.ref.id,
                    "read": {"tool": "research.record.read", "record_id": source.ref.id},
                }
                for source in members
                if source.ref.kind == "record"
            ]
        summaries.append(item)
    return {
        "current_activity_ids": current_ids,
        "primary_activity_id": current.primary_activity_id if current is not None else None,
        "activities": summaries,
        "ungrouped_read": {"tool": "workspace.activity.read", "ungrouped": True},
        "read": {"overview": "workspace.activity.read", "source": "workspace.activity.source"},
    }


def context_summary(service, owner, research_id, task_id=None, *, activity_id=None):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        overview = a._overview(session, record, limit=None, task_id=task_id)
        result = summarize(overview, task_id, activity_id)
        if task_id:
            primary = result["primary_activity_id"]
            links = a._links(session, research_id, "task", task_id)
            if primary:
                result["primary_assignment"] = (
                    "explicit" if any(row.activity_id == primary and row.explicit and row.primary for row in links)
                    else "inherited"
                )
        return result


def read(service, owner, research_id, command, *, task_id=None):
    if command.sources or command.ungrouped:
        return a.read(
            service,
            owner,
            research_id,
            command.activity_id,
            offset=command.offset,
            limit=command.limit,
            ungrouped=command.ungrouped,
            task_id=task_id,
        ).model_dump(mode="json")
    if command.activity_id is not None:
        with service.database.session() as session:
            service.owned(session, owner, research_id)
            a._activity(session, research_id, command.activity_id)
    return context_summary(service, owner, research_id, task_id, activity_id=command.activity_id)
