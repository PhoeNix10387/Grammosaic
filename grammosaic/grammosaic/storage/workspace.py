from sqlalchemy import (
    JSON,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    literal_column,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from grammosaic.platform.database import Base
from grammosaic.storage.accounts import UserRecord


class ResearchRecord(Base):
    __tablename__ = "workspace_researches"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey(UserRecord.id), index=True)
    version: Mapped[int] = mapped_column(Integer)
    view_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    view: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[str] = mapped_column(String)


class PagePermissionRow(Base):
    """A researcher's grant for one document in one study. No page bytes."""

    __tablename__ = "workspace_page_permissions"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    source_key: Mapped[str] = mapped_column(String, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    # A narrower grant invalidates earlier deliveries even if permission is later restored.
    withdrawn_through: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class ProcessingDraftRow(Base):
    """One independently edited page. Discard keeps only its identity and revision."""

    __tablename__ = "workspace_processing_drafts"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    page_id: Mapped[str] = mapped_column(String, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class ProposalRecord(Base):
    __tablename__ = "workspace_proposals"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class RevisionRecord(Base):
    __tablename__ = "workspace_revisions"
    __table_args__ = (UniqueConstraint("research_id", "version"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class InquiryRevisionRow(Base):
    __tablename__ = "workspace_inquiry_revisions"
    __table_args__ = (UniqueConstraint("research_id", "subject_id", "version"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE")
    )
    subject_id: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class JudgmentChangeRow(Base):
    """Append-only decisions. Sequence orders changes, never competing explanations."""
    __tablename__ = "workspace_judgment_changes"
    __table_args__ = (UniqueConstraint("research_id", "sequence"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE")
    )
    sequence: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class StudyKnowledgeRow(Base):
    """An immutable study edition. Publication to an account is a separate action."""
    __tablename__ = "workspace_knowledge"
    __table_args__ = (
        UniqueConstraint("research_id", "series", "revision"),
        Index("ix_knowledge_scope", "research_id", "kind", "created_at"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE")
    )
    series: Mapped[str] = mapped_column(String)
    revision: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)
    search_text: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON)


class KnowledgeReviewRow(Base):
    """Researcher checks on exact editions, separate from their adoption."""
    __tablename__ = "workspace_knowledge_reviews"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), index=True
    )
    edition_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_knowledge.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON)


class PersonalKnowledgeRow(Base):
    """Only explicitly retained content. No FK to an originating study or task."""
    __tablename__ = "personal_knowledge"
    __table_args__ = (
        UniqueConstraint("owner_id", "series", "revision"),
        Index("ix_personal_scope", "owner_id", "kind", "created_at"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey(UserRecord.id, ondelete="CASCADE"))
    series: Mapped[str] = mapped_column(String)
    revision: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)
    search_text: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON)


class StudyKnowledgeFile(Base):
    """CSV and lineage bytes are loaded only for an actual table read."""
    __tablename__ = "workspace_knowledge_files"
    edition_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_knowledge.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String, primary_key=True)
    sha256: Mapped[str] = mapped_column(String)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class PersonalKnowledgeFile(Base):
    __tablename__ = "personal_knowledge_files"
    edition_id: Mapped[str] = mapped_column(
        ForeignKey("personal_knowledge.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String, primary_key=True)
    sha256: Mapped[str] = mapped_column(String)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class KnowledgeWithdrawal(Base):
    __tablename__ = "privacy_knowledge_withdrawals"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    series: Mapped[str | None] = mapped_column(String, index=True)
    revision: Mapped[int | None] = mapped_column(Integer)
    deleted_at: Mapped[str] = mapped_column(String)
    pending: Mapped[bool] = mapped_column(default=True)


class KnowledgeUseRow(Base):
    """Opaque keys only. Prevent a stale CLI thread from replaying a revoked personal item."""
    __tablename__ = "workspace_knowledge_uses"
    __table_args__ = (
        Index("ix_knowledge_attempt", "research_id", "task_id", "generation", "after_event"),
    )
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    edition_id: Mapped[str] = mapped_column(String, primary_key=True, index=True)
    task_id: Mapped[str] = mapped_column(String, primary_key=True,default="")
    generation: Mapped[int] = mapped_column(Integer, primary_key=True,default=0)
    thread_id: Mapped[str | None] = mapped_column(String)
    after_event: Mapped[int] = mapped_column(Integer,default=0)
    pending: Mapped[bool] = mapped_column(default=False,index=True)


class PrivacyDomain(Base):
    """Bind recovery material to one installation, independently of accounts."""
    __tablename__ = "privacy_domain"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    journal_started: Mapped[bool] = mapped_column(default=False)


@event.listens_for(PrivacyDomain.__table__, "after_create")
def _initialize_privacy_domain(table, connection, **kwargs):
    from uuid import uuid4

    connection.execute(table.insert().values(id=str(uuid4())))


class ResearchDeletion(Base):
    """Survives deletion of the study and administrative resets of research rows."""
    __tablename__ = "privacy_deletions"
    research_id: Mapped[str] = mapped_column(String, primary_key=True)
    deleted_at: Mapped[str] = mapped_column(String)
    pending: Mapped[bool] = mapped_column(default=True)


class ReceiptRecord(Base):
    __tablename__ = "workspace_receipts"
    owner_id: Mapped[str] = mapped_column(ForeignKey(UserRecord.id), primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


TABLES = [
    PrivacyDomain.__table__,
    ResearchDeletion.__table__,
    ResearchRecord.__table__,
    ProcessingDraftRow.__table__,
    PagePermissionRow.__table__,
    ProposalRecord.__table__,
    RevisionRecord.__table__,
    InquiryRevisionRow.__table__,
    JudgmentChangeRow.__table__,
    StudyKnowledgeRow.__table__,
    KnowledgeReviewRow.__table__,
    PersonalKnowledgeRow.__table__,
    StudyKnowledgeFile.__table__,
    PersonalKnowledgeFile.__table__,
    KnowledgeWithdrawal.__table__,
    KnowledgeUseRow.__table__,
    ReceiptRecord.__table__,
]


class CommonSampleRow(Base):
    __tablename__ = "workspace_common_samples"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    ref: Mapped[str] = mapped_column(String, primary_key=True)
    basis: Mapped[dict] = mapped_column(JSON)
    members: Mapped[bytes] = mapped_column(LargeBinary)


class MemberListRow(Base):
    """An explicitly kept selection. Every reuse addresses one immutable edition."""

    __tablename__ = "workspace_member_lists"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    ref: Mapped[str] = mapped_column(String, primary_key=True)
    summary: Mapped[dict] = mapped_column(JSON)
    content: Mapped[bytes] = mapped_column(LargeBinary)


class SampleDesignRow(Base):
    """The comparison references immutable member sets. It owns no additional observations."""

    __tablename__ = "workspace_sample_designs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["research_id", "joint_ref"],
            ["workspace_common_samples.research_id", "workspace_common_samples.ref"],
            ondelete="CASCADE",
        ),
        Index("ix_sample_joint_designs", "research_id", "joint_ref"),
    )
    research_id: Mapped[str] = mapped_column(String, primary_key=True)
    joint_ref: Mapped[str] = mapped_column(String)
    ref: Mapped[str] = mapped_column(String, primary_key=True)
    description: Mapped[dict] = mapped_column(JSON)


class SampleFormationPage(Base):
    __tablename__ = "workspace_sample_formation_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["research_id", "sample_ref"],
            ["workspace_common_samples.research_id", "workspace_common_samples.ref"],
            ondelete="CASCADE",
        ),
    )
    research_id: Mapped[str] = mapped_column(String, primary_key=True)
    sample_ref: Mapped[str] = mapped_column(String, primary_key=True)
    stage: Mapped[str] = mapped_column(String, primary_key=True)
    column_id: Mapped[str] = mapped_column(String, primary_key=True)
    start: Mapped[int] = mapped_column(Integer, primary_key=True)
    rows: Mapped[bytes] = mapped_column(LargeBinary)


class PairingScenarioRow(Base):
    __tablename__ = "workspace_pairing_scenarios"
    __table_args__ = (
        ForeignKeyConstraint(
            ["research_id", "sample_ref"],
            ["workspace_common_samples.research_id", "workspace_common_samples.ref"],
            ondelete="CASCADE",
        ),
    )
    research_id: Mapped[str] = mapped_column(String, primary_key=True)
    ref: Mapped[str] = mapped_column(String, primary_key=True)
    sample_ref: Mapped[str] = mapped_column(String)
    overview: Mapped[dict] = mapped_column(JSON)


class PairingScenarioPage(Base):
    __tablename__ = "workspace_pairing_scenario_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["research_id", "scenario_ref"],
            ["workspace_pairing_scenarios.research_id", "workspace_pairing_scenarios.ref"],
            ondelete="CASCADE",
        ),
    )
    research_id: Mapped[str] = mapped_column(String, primary_key=True)
    scenario_ref: Mapped[str] = mapped_column(String, primary_key=True)
    view: Mapped[str] = mapped_column(String, primary_key=True)
    start: Mapped[int] = mapped_column(Integer, primary_key=True)
    rows: Mapped[bytes] = mapped_column(LargeBinary)


TABLES.extend(
    [
        CommonSampleRow.__table__,
        MemberListRow.__table__,
        SampleFormationPage.__table__,
        SampleDesignRow.__table__,
        PairingScenarioRow.__table__,
        PairingScenarioPage.__table__,
    ]
)


class MeasurementDefinitionRow(Base):
    __tablename__ = "measurement_definitions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    digest: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE")
    )
    payload: Mapped[str] = mapped_column(Text)


class MeasurementInterpretationRow(Base):
    __tablename__ = "measurement_interpretations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    digest: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE")
    )
    payload: Mapped[str] = mapped_column(Text)


class MeasurementAdoptionContentRow(Base):
    __tablename__ = "measurement_adoption_contents"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    material_id: Mapped[str] = mapped_column(String, primary_key=True)
    digest: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


TABLES += [
    MeasurementDefinitionRow.__table__,
    MeasurementInterpretationRow.__table__,
    MeasurementAdoptionContentRow.__table__,
]


class TaskRow(Base):
    __tablename__ = "workspace_tasks"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    kind: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer)
    generation: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class TaskThreadRow(Base):
    """Private execution cursor for the claimed attempt, outside the research transcript."""

    __tablename__ = "workspace_task_threads"
    task_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_tasks.id", ondelete="CASCADE"), primary_key=True
    )
    generation: Mapped[int] = mapped_column(Integer)
    token: Mapped[str] = mapped_column(String)
    thread_id: Mapped[str | None] = mapped_column(String)
    prompt_state: Mapped[dict] = mapped_column(JSON)
    tool_catalog: Mapped[dict | None] = mapped_column(JSON)
    borrowed_from: Mapped[dict | None] = mapped_column(JSON)
    consumed: Mapped[bool] = mapped_column(default=False)
    lending: Mapped[bool] = mapped_column(default=False)


class EventRow(Base):
    __tablename__ = "workspace_task_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("workspace_tasks.id"), index=True)
    generation: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class ModelRequestRow(Base):
    __tablename__ = "workspace_model_requests"
    event_id: Mapped[int] = mapped_column(
        ForeignKey("workspace_task_events.id", ondelete="CASCADE"), primary_key=True
    )
    compressed: Mapped[bytes] = mapped_column(LargeBinary)


class ModelResponseRow(Base):
    __tablename__ = "workspace_model_responses"
    event_id: Mapped[int] = mapped_column(
        ForeignKey("workspace_task_events.id", ondelete="CASCADE"), primary_key=True
    )
    compressed: Mapped[bytes] = mapped_column(LargeBinary)


class AttemptRow(Base):
    __tablename__ = "workspace_task_attempts"
    task_id: Mapped[str] = mapped_column(ForeignKey("workspace_tasks.id"), primary_key=True)
    generation: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ArtifactRow(Base):
    __tablename__ = "workspace_task_artifacts"
    task_id: Mapped[str] = mapped_column(ForeignKey("workspace_tasks.id"), primary_key=True)
    ref: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


# Index path identities, never result distributions or source rows. SQLite maintains
# this projection from the authoritative receipt on every write, including raw
# upserts and inherited receipts. Reader and index must use identical literal paths.
PATH_ARTIFACT_FIELDS = {
    "tool": "tool",
    "status": "status",
    "research_id": "research_id",
    "result_ref": "result_ref",
    "evidence_ref": "input.result_ref",
    "run_id": "input.run_id",
    "visualization_id": "input.visualization_id",
    "code_id": "data.value.id",
    "code_run_id": "data.value.run_id",
}
PATH_ARTIFACT_PROJECTION_SQL = (
    "json_extract(payload, "
    + ", ".join(
        "'$." + ".".join('"' + part + '"' for part in path.split(".")) + "'"
        for path in PATH_ARTIFACT_FIELDS.values()
    )
    + ")"
)
PATH_ARTIFACT_FILTER_SQL = """json_extract(payload, '$."tool"') IN (
    'code.read', 'code.artifact', 'code.execute',
    'workspace.visualization.read', 'evidence.result'
) AND json_extract(payload, '$."status"') = 'ok'"""
PATH_ARTIFACT_INDEX = Index(
    "ix_workspace_task_artifacts_path",
    ArtifactRow.task_id,
    ArtifactRow.ref,
    literal_column(PATH_ARTIFACT_PROJECTION_SQL),
    sqlite_where=text(PATH_ARTIFACT_FILTER_SQL),
)


ARTIFACT_READING_INDEX = Index(
    "ix_workspace_task_artifacts_reading", ArtifactRow.task_id,
    literal_column("json_extract(payload, '$.tool')"),
    literal_column("json_extract(payload, '$.status')"),
)
PROPOSAL_START_FILTER = """json_extract(payload, '$.kind') = 'tool_started'
    AND json_extract(payload, '$.data.tool') = 'workspace.proposal.create'"""
PROPOSAL_START_INDEX = Index(
    "ix_workspace_proposal_starts", EventRow.task_id, EventRow.id,
    sqlite_where=text(PROPOSAL_START_FILTER),
)

TASK_TABLES = [
    TaskRow.__table__, EventRow.__table__, ModelRequestRow.__table__, ModelResponseRow.__table__,
    AttemptRow.__table__, ArtifactRow.__table__, TaskThreadRow.__table__,
]


TABLES += TASK_TABLES


class MemoryRow(Base):
    __tablename__ = "workspace_memory_events"
    __table_args__ = (UniqueConstraint("research_id", "revision"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [MemoryRow.__table__]


class ReportRow(Base):
    __tablename__ = "workspace_reports"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [ReportRow.__table__]


class ResearchActionRow(Base):
    """Versioned questions, choices, proposals, user authority and action receipts."""

    __tablename__ = "workspace_research_actions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    kind: Mapped[str] = mapped_column(String)
    consumed_by: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [ResearchActionRow.__table__]


class TransformRow(Base):
    __tablename__ = "workspace_transforms"
    variable_id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [TransformRow.__table__]


class ReductionRow(Base):
    __tablename__ = "workspace_reductions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [ReductionRow.__table__]


class VisualizationRow(Base):
    __tablename__ = "workspace_visualizations"
    __table_args__ = (UniqueConstraint("research_id", "operation_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    operation_id: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [VisualizationRow.__table__]


class CodeRunRow(Base):
    __tablename__ = "workspace_code_runs"
    __table_args__ = (UniqueConstraint("research_id", "operation_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    operation_id: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSON)


# Use identical SQLite expressions for the index and readers. JSON key bind
# parameters would prevent the query planner from using a partial index.
def _owner_field(field):
    return func.coalesce(*(
        func.json_extract(CodeRunRow.payload, literal_column(f"'$.{context}.{field}'"))
        for context in ("delivery_context", "task_context")
    ))


BACKGROUND_RUN = func.json_extract(CodeRunRow.payload, literal_column("'$.background'")).is_(True)
RUN_RESPONSIBILITY = _owner_field("task_id"), _owner_field("generation")
BACKGROUND_RUN_INDEX = Index(
    "ix_workspace_background_turn", CodeRunRow.research_id, *RUN_RESPONSIBILITY,
    sqlite_where=BACKGROUND_RUN,
)


class CodeExitRow(Base):
    """Transient proof of exit until the run and its products commit together."""

    __tablename__ = "workspace_code_exits"
    run_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_code_runs.id", ondelete="CASCADE"), primary_key=True
    )
    payload: Mapped[dict] = mapped_column(JSON)


class CodeRecordLinks(Base):
    """An optional positional index over an explicitly named CSV column. No record values."""

    __tablename__ = "workspace_code_record_links"
    run_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_code_runs.id", ondelete="CASCADE"), primary_key=True
    )
    output: Mapped[str] = mapped_column(String, primary_key=True)
    mount: Mapped[str] = mapped_column(String, primary_key=True)
    column: Mapped[str] = mapped_column(String, primary_key=True)
    positions: Mapped[list] = mapped_column(JSON)


class CodeMarkLinks(Base):
    """Reverse lookup of the rows bound to a saved figure's selectable marks."""

    __tablename__ = "workspace_code_mark_links"
    source_run: Mapped[str] = mapped_column(String, primary_key=True)
    source_name: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_code_runs.id", ondelete="CASCADE"), primary_key=True
    )
    output: Mapped[str] = mapped_column(String, primary_key=True)
    positions: Mapped[dict] = mapped_column(JSON)
    columns: Mapped[list] = mapped_column(JSON)


TABLES += [
    CodeRunRow.__table__, CodeExitRow.__table__, CodeRecordLinks.__table__, CodeMarkLinks.__table__
]


class CodeFileRevisionRow(Base):
    __tablename__ = "workspace_code_file_revisions"
    __table_args__ = (UniqueConstraint("research_id", "name", "generation"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String)
    generation: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    total_lines: Mapped[int] = mapped_column(Integer)
    source_run_id: Mapped[str | None] = mapped_column(String)
    parent_name: Mapped[str | None] = mapped_column(String)
    parent_revision: Mapped[str | None] = mapped_column(
        ForeignKey("workspace_code_file_revisions.id")
    )
    created_at: Mapped[str] = mapped_column(String)
    withdrawn: Mapped[bool] = mapped_column(default=False)


class CodeWorkingRunRow(Base):
    """Submitted, fully mounted inputs and helpers available to one entry revision."""

    __tablename__ = "workspace_code_working_runs"
    __table_args__ = (Index("ix_code_working_entry", "revision", "analysis_id", "id"),)
    ready: Mapped[bool] = mapped_column(default=False)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[str] = mapped_column(
        ForeignKey("workspace_code_file_revisions.id", ondelete="CASCADE")
    )
    analysis_id: Mapped[str] = mapped_column(String)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_code_runs.id", ondelete="CASCADE"), index=True
    )


TABLES += [CodeFileRevisionRow.__table__, CodeWorkingRunRow.__table__]


class ProjectRevisionRow(Base):
    """Immutable directory manifest. Payload refers only to this study's upload blobs."""

    __tablename__ = "workspace_project_revisions"
    __table_args__ = (UniqueConstraint("research_id", "project_id", "generation"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE")
    )
    project_id: Mapped[str] = mapped_column(String)
    generation: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES.append(ProjectRevisionRow.__table__)


class ResearchActivityRow(Base):
    __tablename__ = "workspace_research_activities"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), index=True
    )
    parent_id: Mapped[str | None] = mapped_column(String, index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ActivitySourceRow(Base):
    __tablename__ = "workspace_activity_sources"
    __table_args__ = (Index("ix_activity_source_lookup", "research_id", "kind", "source_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), index=True
    )
    activity_id: Mapped[str | None] = mapped_column(String, index=True)
    kind: Mapped[str] = mapped_column(String)
    source_id: Mapped[str] = mapped_column(String)
    primary: Mapped[bool] = mapped_column(default=False)
    explicit: Mapped[bool] = mapped_column(default=False)
    task_id: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [ResearchActivityRow.__table__, ActivitySourceRow.__table__]


class TurnChangeRow(Base):
    __tablename__ = "workspace_turn_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), index=True
    )
    task_id: Mapped[str] = mapped_column(String)
    generation: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [TurnChangeRow.__table__]


class WorkbenchRevisionRow(Base):
    """One change counter per research, maintained by the same commit as the change."""

    __tablename__ = "workspace_workbench_revisions"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(Integer)


TABLES.append(WorkbenchRevisionRow.__table__)

# Sources read by TaskStore.summaries, research_deliveries and the associated
# question controls. ResearchRecord.version is already read in the ownership
# check. A progress event or a CLI checkpoint alone cannot change this view.
_WORKBENCH_SOURCES = {
    TaskRow: None,
    ResearchActionRow: None,
    ActivitySourceRow: "{row}.kind IN ('task', 'operation')",
    CodeRunRow: None,
    VisualizationRow: None,
    MemoryRow: None,
    ReportRow: "json_extract({row}.payload, '$.publication') = 'published'",
    EventRow: "json_extract({row}.payload, '$.kind') = 'message'",
}
for _source in _WORKBENCH_SOURCES:
    WorkbenchRevisionRow.__table__.add_is_dependent_on(_source.__table__)


@event.listens_for(WorkbenchRevisionRow.__table__, "after_create")
def _install_workbench_revisions(table, connection, **kwargs):
    ensure_workbench_triggers(connection)


def ensure_workbench_triggers(connection, *, repair=True):
    """Cover ORM, bulk and direct SQLite writes, including deletions and rollback."""
    installed = dict(connection.exec_driver_sql(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
    ).all())
    for source, predicate in _WORKBENCH_SOURCES.items():
        for operation, rows in (
            ("insert", ("NEW",)), ("update", ("NEW", "OLD")), ("delete", ("OLD",))
        ):
            # Object ids and study membership are immutable. Both sides of an
            # update matter when a visible object is withdrawn or unpublished.
            row = rows[0]
            when = ""
            if predicate:
                when = "WHEN " + " OR ".join(predicate.format(row=item) for item in rows)
            study = (
                f"(SELECT research_id FROM workspace_tasks WHERE id={row}.task_id)"
                if source is EventRow else f"{row}.research_id"
            )
            name = f"{source.__tablename__}_feed_{operation}"
            statement = f"""
                CREATE TRIGGER {name}
                AFTER {operation} ON {source.__tablename__} {when}
                BEGIN
                    INSERT INTO {WorkbenchRevisionRow.__tablename__} (research_id, revision)
                    SELECT id, 1 FROM workspace_researches WHERE id = {study}
                    ON CONFLICT(research_id) DO UPDATE SET revision = revision + 1;
                END
            """.strip()
            if installed.get(name) == statement:
                continue
            if not repair:
                raise RuntimeError(
                    f"Invalid workbench trigger {name}. Stop the service and run "
                    "python -m scripts.ops.initialize_workspace before restarting."
                )
            if name in installed:
                connection.exec_driver_sql(f"DROP TRIGGER {name}")
            connection.exec_driver_sql(statement)
