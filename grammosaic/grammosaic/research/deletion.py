"""Delete one owned research inside its caller’s operation transaction."""

from sqlalchemy import delete, select

from grammosaic.app.storage import (
    ActivitySourceRow,
    ArtifactRow,
    AttemptRow,
    CodeRunRow,
    EventRow,
    InquiryRevisionRow,
    JudgmentChangeRow,
    MemoryRow,
    PreparationRow,
    ProposalRecord,
    ReceiptRecord,
    ReductionRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
    RelationshipRevisionRow,
    ReportRow,
    ResearchActionRow,
    ResearchActivityRow,
    RevisionRecord,
    TaskRow,
    TransformRow,
    VisualizationRow,
)
from grammosaic.errors import ConflictError


def delete_research(s, owner, record, body):
    if body["expected_version"] != record.version:
        raise ConflictError("Research version changed")
    active_tasks = {"queued", "running", "waiting_for_input", "stopping"}
    if (
        s.scalar(
            select(TaskRow.id)
            .where(TaskRow.research_id == record.id, TaskRow.status.in_(active_tasks))
            .limit(1)
        )
        or s.scalar(
            select(PreparationRow.id)
            .where(
                PreparationRow.research_id == record.id,
                PreparationRow.status.in_(("queued", "running")),
            )
            .limit(1)
        )
        or s.scalar(
            select(RelationshipJobRow.id)
            .where(
                RelationshipJobRow.research_id == record.id,
                RelationshipJobRow.status.in_(("queued", "running", "stopping")),
            )
            .limit(1)
        )
        or s.scalar(
            select(CodeRunRow.id)
            .where(
                CodeRunRow.research_id == record.id,
                CodeRunRow.payload["status"].as_string().in_(("queued", "running")),
            )
            .limit(1)
        )
    ):
        raise ConflictError("先停止此研究正在运行的助手任务或分析，再删除研究。")

    task_ids = select(TaskRow.id).where(TaskRow.research_id == record.id)
    relationship_jobs = select(RelationshipJobRow.id).where(
        RelationshipJobRow.research_id == record.id
    )
    relationship_plans = select(RelationshipPlanRow.id).where(
        RelationshipPlanRow.research_id == record.id
    )
    s.execute(
        delete(RelationshipResultRow).where(RelationshipResultRow.run_id.in_(relationship_jobs))
    )
    s.execute(delete(RelationshipJobRow).where(RelationshipJobRow.research_id == record.id))
    s.execute(
        delete(RelationshipRevisionRow).where(
            RelationshipRevisionRow.plan_id.in_(relationship_plans)
        )
    )
    s.execute(delete(RelationshipPlanRow).where(RelationshipPlanRow.research_id == record.id))
    for model in (ArtifactRow, AttemptRow, EventRow):
        s.execute(delete(model).where(model.task_id.in_(task_ids)))
    for model in (
        ActivitySourceRow,
        ResearchActivityRow,
        ResearchActionRow,
        TaskRow,
        ProposalRecord,
        RevisionRecord,
        InquiryRevisionRow,
        JudgmentChangeRow,
        MemoryRow,
        PreparationRow,
        ReportRow,
        TransformRow,
        ReductionRow,
        VisualizationRow,
        CodeRunRow,
    ):
        s.execute(delete(model).where(model.research_id == record.id))

    # Receipts can retain full research or task output. Remove only those belonging
    # to the deleted study; the delete receipt below remains minimal and retryable.
    def references(value):
        if isinstance(value, dict):
            return (
                value.get("research_id") == record.id
                or value.get("id") == record.id
                or any(references(part) for part in value.values())
            )
        return isinstance(value, list) and any(references(part) for part in value)

    for receipt in s.scalars(select(ReceiptRecord).where(ReceiptRecord.owner_id == owner)):
        scope = receipt.result.get("research_id")
        belongs = scope == record.id if scope else references(receipt.result)
        if belongs:
            s.delete(receipt)
    identity = record.id
    s.delete(record)
    s.flush()
    return {"id": identity, "deleted": True}
