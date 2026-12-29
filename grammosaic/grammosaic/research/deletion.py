"""Create and revoke study identities inside their caller's operation transaction."""

import json
from datetime import UTC, datetime
from uuid import UUID, uuid5

from sqlalchemy import delete, func, select
from sqlalchemy.orm import load_only

from grammosaic.errors import ConflictError, DeletedCreationError, ResearchBusyError
from grammosaic.storage.workspace import (
    ActivitySourceRow,
    ArtifactRow,
    AttemptRow,
    CodeRunRow,
    EventRow,
    InquiryRevisionRow,
    JudgmentChangeRow,
    MemoryRow,
    PrivacyDomain,
    ProposalRecord,
    ReceiptRecord,
    ReductionRow,
    ReportRow,
    ResearchActionRow,
    ResearchActivityRow,
    ResearchDeletion,
    ResearchRecord,
    RevisionRecord,
    TaskRow,
    TransformRow,
    VisualizationRow,
)


def creation_identity(session, owner, operation_id):
    """A late retry must still identify a study after erasure of its original receipt."""
    installation = session.scalars(select(PrivacyDomain.id)).one()
    identity = str(uuid5(UUID(installation), json.dumps([owner, operation_id])))
    if session.get(ResearchDeletion, identity) is not None:
        raise DeletedCreationError
    return identity


def deletion_records():
    """Ownership and the optimistic version suffice even if a stored body is unreadable."""
    return select(ResearchRecord).options(
        load_only(ResearchRecord.id, ResearchRecord.owner_id, ResearchRecord.version)
    )


def delete_research(s, owner, record, body):
    from grammosaic.research.task_admission import ACTIVE_TASK_STATES

    if s.scalar(
        select(TaskRow.id)
        .where(TaskRow.research_id == record.id, TaskRow.status.in_(ACTIVE_TASK_STATES))
        .limit(1)
    ) or s.scalar(
        select(CodeRunRow.id)
        .where(
            CodeRunRow.research_id == record.id,
            CodeRunRow.payload["status"].as_string().in_(("queued", "running")),
        )
        .limit(1)
    ):
        raise ResearchBusyError
    if body["expected_version"] != record.version:
        raise ConflictError("研究已发生变化，请核对后再删除。")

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
