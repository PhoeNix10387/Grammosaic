"""Saved report editions, frozen materials and reading projections."""

from typing import Literal

from pydantic import BaseModel, Field, JsonValue, PrivateAttr, field_validator

from grammosaic.app.report_judgments import ReportCitation, ReportJudgmentUpdate, ReportPassage
from grammosaic.app.report_narrative import (
    ReportDraft,
    ReportEvidence,
)
from grammosaic.app.report_science import ReportScience
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.research.judgment_state import ReviewCause
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.objects import (
    Material,
    MaterialExclusion,
    ResearchRequirement,
)
from grammosaic.research.report_editions import ReportEdition, ReportPreference, RevisionNotice


class ReportSummary(BaseModel):
    id: str
    research_id: str
    title: str
    created_at: str
    authored_for_delegation_id: str | None = None
    final_for_delegation_id: str | None = None
    publication: Literal["snapshot", "draft", "published"]
    request_id: int | None = None
    edition: ReportEdition | None = None
    primary: ReportPreference | None = Field(default=None, exclude_if=lambda v: v is None)
    suggestion: RevisionNotice | None = Field(default=None, exclude_if=lambda v: v is None)
    final_review_limitations: list[str] = Field(default_factory=list)

class ReportRequirement(ResearchRequirement):
    # A report freezes guidance content and retains its exact shared-record link.
    record_id: str


class ReportResearch(BaseModel):
    id: str
    title: str
    question: str
    notes: str
    version: int
    bag: list[Material]
    requirements: list[ReportRequirement] = Field(default_factory=list)
    exclusions: list[MaterialExclusion] = Field(default_factory=list)


class ReportMaterials(BaseModel):
    science: ReportScience | None = None
    research: ReportResearch
    records: list[MemoryEntry]
    delegations: list[ResearchDelegation]
    code_artifacts: list[dict] = Field(default_factory=list)
    # Saved prose is a document, not a command to regenerate figures. Keep its
    # original content readable independently of the current authoring schema.
    narrative: dict[str, JsonValue] | None = None
    evidence: list[ReportEvidence] = Field(default_factory=list)
    judgment_citations: list[ReportCitation] = Field(default_factory=list)
    closure_record_id: str | None = None

    @field_validator("narrative", mode="before")
    @classmethod
    def document_content(cls, value):
        return value.model_dump(mode="json") if isinstance(value, ReportDraft) else value


class _ReportWithEvidence(ReportSummary):
    """Live annotations returned alongside the original edition."""

    evidence_updates: dict[str, list[ReviewCause]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )


class ProgressReport(_ReportWithEvidence):
    html: str
    materials: ReportMaterials
    _checked_caption_changes: dict | None = PrivateAttr(default=None)


class ReportPreview(ReportSummary):
    html: str
    affected_passages: dict[str, ReportPassage] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )


class ReportDiscussion(_ReportWithEvidence):
    awaiting_researcher: Literal[True] | None = Field(default=None, exclude_if=lambda v: v is None)
    judgment_citations: list[ReportCitation] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    judgment_updates: dict[str, ReportJudgmentUpdate] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    narrative: dict[str, JsonValue] | None = None
    records: list[MemoryEntry] = Field(default_factory=list)
    closure_record_id: str | None = None


class ReportReading(ReportDiscussion):
    html: str
