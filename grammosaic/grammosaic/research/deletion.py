"""Delete one owned research inside its caller’s operation transaction."""

from datetime import UTC, datetime

from sqlalchemy import delete, func, select

from grammosaic.app.storage import (
    ActivitySourceRow,
    ArtifactRow,
    AttemptRow,
    CodeRunRow,
    EventRow,
    InquiryRevisionRow,
    JudgmentChangeRow,
    MemoryRow,
    ProposalRecord,
    ReceiptRecord,
    ReductionRow,
    ReportRow,
    ResearchActionRow,
    ResearchActivityRow,
    ResearchDeletion,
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
    if s.scalar(
        select(TaskRow.id)
        .where(TaskRow.research_id == record.id, TaskRow.status.in_(active_tasks))
        .limit(1)
    ) or s.scalar(
        select(CodeRunRow.id)
        .where(
            CodeRunRow.research_id == record.id,
            CodeRunRow.payload["status"].as_string().in_(("queued", "running")),
        )
        .limit(1)
    ):
        raise ConflictError("先停止此研究正在运行的助手任务或分析，再删除研究。")

    identity = record.id
    s.add(ResearchDeletion(research_id=identity, deleted_at=datetime.now(UTC).isoformat()))
    erase_rows(s, record)
    return {"id": identity, "deleted": True}


def erase_rows(s, record):
    """An authorized deletion also supersedes unfinished tasks in an older snapshot."""
    task_ids = select(TaskRow.id).where(TaskRow.research_id == record.id)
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
        ReportRow,
        TransformRow,
        ReductionRow,
        VisualizationRow,
        CodeRunRow,
    ):
        s.execute(delete(model).where(model.research_id == record.id))

    # The root is either a scoped receipt or the study itself (create/delegation).
    # References inside a different study never establish ownership.
    scope = func.coalesce(
        ReceiptRecord.result["research_id"].as_string(), ReceiptRecord.result["id"].as_string()
    )
    s.execute(
        delete(ReceiptRecord)
        .where(ReceiptRecord.owner_id == record.owner_id, scope == record.id)
        .execution_options(synchronize_session=False)
    )
    s.delete(record)
    s.flush()
