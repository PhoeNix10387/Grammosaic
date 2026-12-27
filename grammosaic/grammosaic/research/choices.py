"""Research requirements and proposals for adopting measurements."""

from typing import Literal
from uuid import uuid4

from pydantic import Field
from sqlalchemy import select

from grammosaic.app.storage import ArtifactRow, EventRow, ProposalRecord, TaskRow
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.evidence_readings import resolve_owned
from grammosaic.research.objects import (
    ChoiceOrigin,
    Measurement,
    Operation,
    RequirementRevision,
    ResearchRequirement,
    ResearchTarget,
)


class SaveRequirement(Operation):
    requirement_id: str | None = None
    expected_version: int | None = Field(default=None, ge=1)
    text: str = Field(min_length=1, max_length=20000)
    targets: list[ResearchTarget] = Field(default_factory=list)
    author: Literal["user", "assistant"] | None = None
    source_message_event_id: int | None = Field(default=None, ge=1)


class RemoveRequirement(Operation):
    expected_version: int = Field(ge=1)


class ProposeMeasurements(Operation):
    measurements: list[Measurement] = Field(min_length=1)
    rationale: str = Field(min_length=1, max_length=20000)
    evidence_refs: list[str] = Field(default_factory=list)


class ResolveProposal(Operation):
    outcome: Literal["adopt", "dismiss"]


class ProposalOut(Model):
    id: str
    research_id: str
    kind: Literal["measurements"]
    status: Literal["pending", "adopted", "dismissed", "outdated"]
    rationale: str
    evidence_refs: list[str]
    measurements: list[Measurement] = Field(default_factory=list)
    origin: ChoiceOrigin


def validate_references(session, research_id, references, *, service=None, owner=None):
    """Read only evidence already saved in this research, including earlier turns."""
    if not references:
        return {}
    bases = {reference.partition("#")[0] for reference in references}
    records = {
        row.ref: row.payload
        for row in session.scalars(
            select(ArtifactRow)
            .join(TaskRow)
            .where(TaskRow.research_id == research_id, ArtifactRow.ref.in_(bases))
        )
    }
    for reference in references:
        try:
            if records[reference.partition("#")[0]].get("status") != "ok":
                raise ValueError("Not a successful read")
            resolve_owned(service, owner, research_id, records[reference.partition("#")[0]], reference)
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise NotFoundError("引用在本研究的已保存证据中不存在或没有该位置。") from error
    return records


def proposal_applicable(proposal, record):
    for measurement in proposal["measurements"]:
        identities = {
            item["id"]
            for item in record.payload["materials"]
            if item["measurement"] == measurement
            and not any(value for key, value in item["scope"].items() if key != "kind")
        }
        if any(
            (entry["kind"] == "measurement" and entry["id"] == measurement["id"])
            or (entry["kind"] == "material" and entry["id"] in identities)
            for entry in record.payload["exclusions"]
        ):
            return False
    return True


def proposal_view(row, record):
    value = row.payload
    if value["status"] == "pending" and not proposal_applicable(value, record):
        return {**value, "status": "outdated"}
    return value


def create_proposal(service, session, record, command, origin):
    validate_references(session, record.id, command.evidence_refs, service=service, owner=record.owner_id)
    values = dict(
        id=str(uuid4()),
        research_id=record.id,
        status="pending",
        rationale=command.rationale,
        evidence_refs=command.evidence_refs,
        origin=origin,
    )
    service.validate_measurements(record, [m.model_dump() for m in command.measurements])
    value = ProposalOut(**values, kind="measurements", measurements=command.measurements)
    result = value.model_dump(mode="json")
    session.add(ProposalRecord(id=value.id, research_id=record.id, payload=result))
    return result


def resolve_proposal(service, session, owner, record, row, command, *, readings=None):
    value = row.payload
    if value["status"] != "pending":
        raise ConflictError("这条建议已经处理，请读取当前状态。")
    if command.outcome == "adopt" and not proposal_applicable(value, record):
        raise ConflictError("建议依据的变量或有关选择已改变，请重新讨论该建议。")
    if command.outcome == "adopt":
        service._add_variables(record, value["measurements"], readings=readings)
    row.payload = {
        **value,
        "status": "adopted" if command.outcome == "adopt" else "dismissed",
    }


def validate_targets(record, targets):
    """Resolve scope at the research boundary, without reading scientific data."""
    known = {
        "material": {item["id"] for item in record.payload["materials"]},
        "analysis": {item["id"] for item in record.payload["analyses"]},
        "trial": {record.payload["trial"]["id"]} if record.payload.get("trial") else set(),
    }
    seen = set()
    for target in targets:
        item = ResearchTarget.model_validate(target)
        key = (item.kind, item.id)
        if item.id not in known[item.kind]:
            raise ConflictError("专业指导或委托所指的对象不属于本研究，请重新选择。")
        if key in seen:
            raise ConflictError("同一适用对象不能重复。")
        seen.add(key)


def requirement_history(current):
    if current is None:
        return []
    return [
        *current.get("history", []),
        RequirementRevision.model_validate(
            {key: current[key] for key in RequirementRevision.model_fields if key in current}
        ).model_dump(mode="json"),
    ]


def save_requirement(record, command, origin, references=None, *, session=None):
    requirements = list(record.payload["requirements"])
    current = next((r for r in requirements if r["id"] == command.requirement_id), None)
    if command.requirement_id is not None and current is None:
        raise NotFoundError
    if command.expected_version != (current["version"] if current else None):
        raise ConflictError("这条研究要求已经修改，请读取当前内容。")
    if not command.text.strip():
        raise ConflictError("专业指导需要有实际内容。")
    validate_targets(record, command.targets)
    recorder = origin
    source_message = command.text if origin.actor == "user" else None
    source_message_event_id = None
    if command.author == "assistant" and origin.actor != "assistant":
        raise ConflictError("用户操作不能伪称 Agent 提出。")
    if origin.actor == "assistant" and command.author == "user":
        from grammosaic.app.research.user_messages import _user_message

        task = (
            session.get(TaskRow, origin.task_id) if session is not None and origin.task_id else None
        )
        if task is None or task.research_id != record.id or command.source_message_event_id is None:
            raise ConflictError("归因用户的指导需要本研究的真实用户消息和整理任务。")
        event = session.get(EventRow, command.source_message_event_id)
        source = session.get(TaskRow, event.task_id) if event is not None else None
        if (
            event is None
            or source is None
            or source.research_id != record.id
            or event.payload.get("kind") != "message"
        ):
            raise ConflictError("指导原消息不属于本研究的真实用户输入。")
        message = _user_message(event)
        references = [
            ref.request.model_dump(mode="json")
            for ref in message.references
            if ref.kind in {"code", "visualization", "exploration", "research_path"}
        ]
        origin = ChoiceOrigin(
            actor="user", task_id=message.task_id, message_event_id=message.event_id
        )
        source_message = message.text
        source_message_event_id = message.event_id
    elif command.source_message_event_id is not None:
        raise ConflictError("原消息身份仅用于明确归因用户的 Agent 整理。")
    value = ResearchRequirement(
        id=current["id"] if current else str(uuid4()),
        version=current["version"] + 1 if current else 1,
        text=command.text,
        origin=origin,
        recorder=recorder,
        source_message=source_message,
        source_message_event_id=source_message_event_id,
        targets=command.targets,
        references=(
            references
            if source_message_event_id is not None
            else references or (current or {}).get("references", [])
        ),
        status="active",
        history=requirement_history(current),
    ).model_dump(mode="json")
    requirements = [r for r in requirements if r["id"] != value["id"]]
    record.payload = {**record.payload, "requirements": [*requirements, value]}


def withdraw_requirement(record, identity, expected_version, origin, *, reason=None):
    current = next((r for r in record.payload["requirements"] if r["id"] == identity), None)
    if current is None:
        raise NotFoundError
    if current["version"] != expected_version:
        raise ConflictError("这条专业指导已经修改，请读取当前内容。")
    if current.get("status", "active") == "withdrawn":
        return
    value = ResearchRequirement.model_validate(
        {
            **current,
            "version": current["version"] + 1,
            "status": "withdrawn",
            "withdrawal_reason": reason,
            "origin": origin.model_dump(mode="json"),
            "history": requirement_history(current),
        }
    ).model_dump(mode="json")
    record.payload = {
        **record.payload,
        "requirements": [
            value if item["id"] == identity else item for item in record.payload["requirements"]
        ],
    }
