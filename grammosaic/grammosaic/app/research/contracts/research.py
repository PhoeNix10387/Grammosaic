from typing import Literal

from pydantic import Field
from pydantic.json_schema import SkipJsonSchema

from grammosaic.app.research.contracts.views import ProcessingPage, ViewState
from grammosaic.data.measurements.models import AdoptedReadingReference
from grammosaic.platform.contracts import Model
from grammosaic.research.analyses import ResearchAnalysis
from grammosaic.research.choices import ProposalOut as ProposalOut
from grammosaic.research.choices import ProposeMeasurements as ProposeMeasurements
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.research.files import ResearchFile
from grammosaic.research.objects import (
    ChoiceOrigin,
    LiteratureMaterial,
    Material,
    MaterialExclusion,
    Operation,
    ReductionSummary,
    ResearchExplorationQuery,
    ResearchRequirement,
    ResearchTrial,
    TransformSummary,
)


class CreateResearch(Operation):
    web_search_enabled: bool = True
    template: Literal["blank"] = "blank"
    title: str = Field(default="未命名研究", min_length=1, max_length=200)
    question: str | None = Field(default=None, max_length=20000)
    start_discussion: bool = False


class EditResearch(Operation):
    web_search_enabled: bool | None = None
    expected_version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(max_length=20000)
    notes: str = Field(max_length=200000)


class DeleteResearch(Operation):
    expected_version: int = Field(ge=1)


class DeletedResearch(Model):
    id: str
    deleted: Literal[True]


class ResearchSummary(Model):
    id: str
    title: str
    version: int
    updated_at: str
    available: bool | None = Field(
        description="True after a successful read, false for unreadable saved content, "
        "null if the check was interrupted and can be retried."
    )
    unavailable_reason: str | None = None
    questions: list[str] = Field(default_factory=list)
    file_names: list[str] = Field(default_factory=list)
    report_titles: list[str] = Field(default_factory=list)


class ResearchOut(Model):
    web_search_enabled: bool = False
    id: str
    title: str
    question: str
    goal_origin: ChoiceOrigin | None = None
    notes: str
    literature: list[LiteratureMaterial] = Field(default_factory=list)
    files: list[ResearchFile] = Field(default_factory=list)
    bag: list[str]
    materials: list[Material]
    measurement_readings: dict[str, AdoptedReadingReference] = Field(default_factory=dict)
    exclusions: list[MaterialExclusion]
    requirements: list[ResearchRequirement] = Field(default_factory=list)
    pending_shelf_item_ids: list[str] = Field(default_factory=list)
    delegations: list[ResearchDelegation] = Field(default_factory=list)
    exploration: ResearchExplorationQuery | None
    analyses: list[ResearchAnalysis] = Field(default_factory=list)
    trial: ResearchTrial | None = None
    products: list[TransformSummary] = Field(default_factory=list)
    reductions: list[ReductionSummary] = Field(default_factory=list)
    version: int
    view_version: int
    view: ViewState
    # Only opening the workspace reads the draft table. An omitted field is
    # distinct from an authoritative empty list, including on a late receipt.
    processing_drafts: list[ProcessingPage] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, exclude_if=lambda value: value is None
    )
    updated_at: str


class RevisionOut(Model):
    reason: str | dict[str, str]
    research: ResearchOut
