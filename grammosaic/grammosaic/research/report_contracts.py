"""Saved report editions, frozen materials and reading projections."""

from typing import Literal

from pydantic import BaseModel, Field, JsonValue, PrivateAttr, ValidationError, field_validator

from grammosaic.errors import ConflictError
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.research.judgment_state import ReviewCause
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.objects import (
    Material,
    MaterialExclusion,
    ResearchRequirement,
)
from grammosaic.research.report_content import ReportDraft, ReportEvidence, ReportScience
from grammosaic.research.report_editions import ReportEdition, ReportPreference, RevisionNotice
from grammosaic.research.report_judgments import ReportCitation, ReportJudgmentUpdate, ReportPassage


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


def editable_report(payload):
    """Rebuild only editions whose frozen readings still have their original addresses."""
    message = (
        "无法核对这版报告的材料或读数位置。请查看原版 HTML，"
        "选择材料完整的版本继续修订或导出。"
    )
    try:
        report = ProgressReport.model_validate(payload)
    except ValidationError as exc:
        raise ConflictError(message) from exc
    materials = report.materials
    draft = ReportDraft.from_saved(
        materials.narrative, citations=materials.judgment_citations
    )
    if science := materials.science:
        paths = {path for path, _ in draft.located_parts()}
        # Supplements select by these exact addresses. Losing even one use
        # would silently change which passages a reading supports.
        if any(not r.uses or not paths.issuperset(r.uses) for r in science.results) or any(
            not e.passages or not paths.issuperset(e.passages) for e in science.editions
        ):
            raise ConflictError(message)
    return report, draft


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
