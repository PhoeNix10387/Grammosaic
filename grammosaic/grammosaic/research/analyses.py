"""Explicit ownership of actual research work, independent of reading state."""

from uuid import uuid4

from pydantic import ConfigDict, Field, field_validator
from sqlalchemy import select, text

from grammosaic.app.storage import CodeRunRow, CommonSampleRow, VisualizationRow
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation


class ResearchAnalysis(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    id: str
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(default="", max_length=20000)
    common_sample_refs: list[str] = Field(
        default_factory=list,
        description="Reusable sample references for this question. Attaching a sample does not imply every run used it.",
    )
    code_run_ids: list[str] = Field(default_factory=list)
    visualization_ids: list[str] = Field(default_factory=list)


class SaveAnalysis(Operation):
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(default="", max_length=20000)
    common_sample_refs: list[str] = Field(
        default_factory=list,
        description="Reusable sample references for this question. Attaching a sample does not imply every run used it.",
    )
    code_run_ids: list[str] = Field(default_factory=list)
    visualization_ids: list[str] = Field(default_factory=list)

    @field_validator("common_sample_refs", "code_run_ids", "visualization_ids")
    @classmethod
    def distinct_ids(cls, values):
        if len(values) != len(set(values)) or any(not value.strip() for value in values):
            raise ValueError("Object IDs must be nonempty and unique")
        return values


KINDS = ("code_run_ids", "visualization_ids")


def get(record, identity):
    for value in record.payload.get("analyses", []):
        if value["id"] == identity:
            return ResearchAnalysis.model_validate(value).model_dump(mode="json")
    raise NotFoundError("分析不属于本研究")


def owner_of(record, kind, identity):
    return next((a["id"] for a in record.payload.get("analyses", []) if identity in a[kind]), None)


def register(record, kind, identity, analysis_id=None, *, title="新分析", question=""):
    current = owner_of(record, kind, identity)
    if current is not None:
        if analysis_id is not None and current != analysis_id:
            raise ConflictError("工作已归入另一分析，不能改绑原结果")
        return current
    value = (
        get(record, analysis_id)
        if analysis_id
        else ResearchAnalysis(
            id="analysis:" + uuid4().hex, title=title, question=question
        ).model_dump(mode="json")
    )
    value[kind] = [*value[kind], identity]
    record.payload = {
        **record.payload,
        "analyses": [a for a in record.payload.get("analyses", []) if a["id"] != value["id"]]
        + [value],
    }
    return value["id"]


def save(service, owner, research_id, command, analysis_id=None, *, task_context=None):
    from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
    from grammosaic.research.workspace import now

    digest = request_digest("save_analysis", research_id, analysis_id, command.model_dump())
    from grammosaic.app.storage import ReceiptRecord

    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        service.check_task(session, research_id, task_context)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        value = (
            get(record, analysis_id)
            if analysis_id
            else ResearchAnalysis(
                id="analysis:" + uuid4().hex, title=command.title, question=command.question
            ).model_dump(mode="json")
        )
        value.update(title=command.title, question=command.question)
        if command.common_sample_refs:
            refs = list(dict.fromkeys([*value["common_sample_refs"], *command.common_sample_refs]))
            existing = set(
                session.scalars(
                    select(CommonSampleRow.ref).where(
                        CommonSampleRow.research_id == research_id,
                        CommonSampleRow.ref.in_(command.common_sample_refs),
                    )
                )
            )
            if existing != set(command.common_sample_refs):
                raise NotFoundError("样本不属于本研究")
            value["common_sample_refs"] = refs
        record.payload = {
            **record.payload,
            "analyses": [a for a in record.payload.get("analyses", []) if a["id"] != value["id"]]
            + [value],
        }
        for kind, model in (
            ("code_run_ids", CodeRunRow),
            ("visualization_ids", VisualizationRow),
        ):
            for identity in getattr(command, kind):
                row = session.get(model, identity)
                if row is None or row.research_id != research_id:
                    raise NotFoundError("工作不属于本研究")
                register(record, kind, identity, value["id"])
        result = get(record, value["id"])
        record.updated_at = now()
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=scoped_result(research_id, result),
            )
        )
        session.commit()
        return result


def analysis_for_object(service, owner, research_id, kind, object_id):
    """Project the authoritative ownership without inspecting names or reading state."""
    if kind not in KINDS:
        raise ValueError("Unknown analysis object kind")
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        identity = owner_of(record, kind, object_id)
        return get(record, identity) if identity is not None else None
