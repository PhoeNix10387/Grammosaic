"""Saved report editions, frozen materials and reading projections."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr, field_validator

from grammosaic.app.relationships.contracts import JobOut, PlanOut
from grammosaic.app.report_judgments import ReportCitation, ReportJudgmentUpdate
from grammosaic.app.report_narrative import (
    ReportDraft,
    ReportEvidence,
)
from grammosaic.modeling.methods.additive_contracts import ResultView
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.objects import (
    Material,
    MaterialExclusion,
    ResearchRequirement,
    ResultDiscussion,
    WorkspacePlan,
)


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str | None = None


class ReportSummary(BaseModel):
    id: str
    research_id: str
    plan_id: str | None
    title: str
    created_at: str
    authored_for_delegation_id: str | None = None
    final_for_delegation_id: str | None = None
    publication: Literal["snapshot", "draft", "published"] | None = None
    request_id: int | None = None
    final_review_limitations: list[str] = Field(default_factory=list)

    @field_validator("final_review_limitations", mode="before")
    @classmethod
    def saved_review_limitations(cls, value):
        return value or []


class ReportRequirement(ResearchRequirement):
    # A report freezes guidance content and retains its exact shared-record link.
    # Earlier saved reports may have no explicit directory reference.
    record_id: str | None = None


class ReportResearch(BaseModel):
    id: str
    title: str
    question: str
    notes: str
    version: int
    bag: list[Material]
    requirements: list[ReportRequirement] = Field(default_factory=list)
    exclusions: list[MaterialExclusion] = Field(default_factory=list)


class ReportAnalysis(BaseModel):
    plan: PlanOut
    jobs: list[JobOut]


class ReportMaterials(BaseModel):
    research: ReportResearch
    plans: list[WorkspacePlan]
    analyses: list[ReportAnalysis]
    records: list[MemoryEntry]
    review_limitations: list[str] = Field(default_factory=list)
    delegations: list[ResearchDelegation]
    results: list[ResultDiscussion] = Field(default_factory=list)
    result_views: list[ResultView] = Field(default_factory=list)
    code_artifacts: list[dict] = Field(default_factory=list)
    # Saved prose is a document, not a command to regenerate figures. Keep its
    # original content readable independently of the current authoring schema.
    narrative: dict[str, JsonValue] | None = None
    evidence: list[ReportEvidence] = Field(default_factory=list)
    judgment_citations: list[ReportCitation] = Field(default_factory=list)
    closure_record_id: str | None = None
    fulfilled_result_ids: list[str] = Field(default_factory=list)

    @field_validator("narrative", mode="before")
    @classmethod
    def document_content(cls, value):
        return value.model_dump(mode="json") if isinstance(value, ReportDraft) else value


class ProgressReport(ReportSummary):
    html: str
    materials: ReportMaterials
    _checked_caption_changes: dict | None = PrivateAttr(default=None)


class ReportPreview(ReportSummary):
    html: str
    judgment_updates: dict[str, ReportJudgmentUpdate] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )


class ReportDiscussion(ReportSummary):
    judgment_citations: list[ReportCitation] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    judgment_updates: dict[str, ReportJudgmentUpdate] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    narrative: dict[str, JsonValue] | None = None
    results: list[ResultDiscussion] = Field(default_factory=list)
    records: list[MemoryEntry] = Field(default_factory=list)
    closure_record_id: str | None = None


class ReportReading(ReportDiscussion):
    html: str
