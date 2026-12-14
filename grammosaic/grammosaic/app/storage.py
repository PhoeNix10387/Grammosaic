from sqlalchemy import (
    JSON,
    LargeBinary,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    literal_column,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from grammosaic.platform.database import Base


class ResearchRecord(Base):
    __tablename__ = "workspace_researches"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    view_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    view: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[str] = mapped_column(String)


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


class ReceiptRecord(Base):
    __tablename__ = "workspace_receipts"
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


TABLES = [
    ResearchRecord.__table__,
    ProposalRecord.__table__,
    RevisionRecord.__table__,
    InquiryRevisionRow.__table__,
    JudgmentChangeRow.__table__,
    ReceiptRecord.__table__,
]


class CommonSampleRow(Base):
    __tablename__ = "workspace_common_samples"
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True)
    ref: Mapped[str] = mapped_column(String, primary_key=True)
    basis: Mapped[dict] = mapped_column(JSON)
    members: Mapped[bytes] = mapped_column(LargeBinary)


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


TABLES.extend([
    CommonSampleRow.__table__,
    SampleFormationPage.__table__,
    PairingScenarioRow.__table__,
    PairingScenarioPage.__table__,
])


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


class MeasurementAdoptionRow(Base):
    __tablename__ = "measurement_adoptions"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    material_id: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class MeasurementAdoptionContentRow(Base):
    __tablename__ = "measurement_adoption_contents"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    material_id: Mapped[str] = mapped_column(String, primary_key=True)
    digest: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class MeasurementExecutionInputRow(Base):
    __tablename__ = "measurement_execution_inputs"
    research_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_researches.id", ondelete="CASCADE"), primary_key=True
    )
    execution_id: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


TABLES += [
    MeasurementDefinitionRow.__table__,
    MeasurementInterpretationRow.__table__,
    MeasurementAdoptionRow.__table__,
    MeasurementAdoptionContentRow.__table__,
    MeasurementExecutionInputRow.__table__,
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
    "result_id": "input.result_id",
    "binding_result": "data.binding.analysis_result",
    "binding_input": "data.binding.analysis_input_id",
    "binding_content": "data.binding.analysis_content_result_id",
    "input_job_id": "input.input_job_id",
    "plan_id": "input.plan_id",
    "run_id": "input.run_id",
    "visualization_id": "input.visualization_id",
    "owned_result": "data.value.result_handle",
    "owned_input_id": "data.value.input_id",
    "owned_content": "data.value.content_result_id",
    "owned_input": "data.value.input_job_id",
    "code_id": "data.value.id",
    "code_run_id": "data.value.run_id",
    "left": "input.left",
    "right": "input.right",
    "comparison_left": "data.value.left",
    "comparison_right": "data.value.right",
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
    'analysis.result', 'analysis.predictive', 'analysis.input',
    'analysis.model_comparison', 'code.read', 'code.artifact', 'code.execute',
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
    AttemptRow.__table__, ArtifactRow.__table__,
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


class PreparationRow(Base):
    __tablename__ = "workspace_preparations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String)
    generation: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    binding: Mapped[dict] = mapped_column(JSON)


TABLES += [PreparationRow.__table__]


class RelationshipPlanRow(Base):
    __tablename__ = "workspace_relationship_plans"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class RelationshipRevisionRow(Base):
    __tablename__ = "workspace_relationship_revisions"
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_relationship_plans.id"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class RelationshipJobRow(Base):
    __tablename__ = "workspace_relationship_jobs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("workspace_researches.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("workspace_relationship_plans.id"), index=True)
    kind: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    generation: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    binding: Mapped[dict] = mapped_column(JSON)


class RelationshipResultRow(Base):
    __tablename__ = "workspace_relationship_results"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("workspace_relationship_jobs.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


TABLES += [
    RelationshipPlanRow.__table__,
    RelationshipRevisionRow.__table__,
    RelationshipJobRow.__table__,
    RelationshipResultRow.__table__,
]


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


TABLES += [CodeRunRow.__table__]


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


TABLES += [CodeFileRevisionRow.__table__]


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
