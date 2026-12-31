from typing import Literal

from pydantic import Field, model_validator

from grammosaic.data.exploration.types import TransformMethod
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import (
    CodeSelection,
    ExplorationReference,
    LanguageMaterialScope,
    Material,
    Measurement,
    Operation,
    SocietyMaterialScope,
)
from grammosaic.research.workbench.continuity import ResearchContinuity, WorkbenchPlace


class ReaderState(Model):
    document_id: str
    release: str
    identity: str | None = None
    mode: Literal["text", "pdf"] = "text"
    page: int = Field(default=1, ge=1)
    zoom: float = Field(default=1, ge=0.25, le=4)
    scroll: float = Field(default=0, ge=0)
    offset: int = Field(default=0, ge=0)


class CandidateDraft(Model):
    task_id: str
    selected: list[str] = Field(default_factory=list)
    query: str = ""
    scroll: float = Field(default=0, ge=0)
    group_id: str = ""
    page: int = Field(default=0, ge=0)
    active: Measurement | None = None
    reading_scroll: float = Field(default=0, ge=0)
    detail: bool = False


class CodeReading(CodeSelection):
    pass


class PathReading(Model):
    node_id: str | None = None
    edge_id: str | None = None

    @model_validator(mode="after")
    def one_selection(self):
        if self.node_id is not None and self.edge_id is not None:
            raise ValueError("Select a research work item or a relationship")
        return self


class ExplorationPage(Model):
    id: str
    title: str
    reference: ExplorationReference
    # A selection holds the inputs the reader actually saw. Only that page can
    # resume following the materials when the selection is cleared.
    selection_snapshot: bool = Field(default_factory=bool, exclude_if=lambda value: not value)


class ProcessingTransformDraft(Model):
    method: TransformMethod
    estimation_basis: Literal["variable", "common_sample"] = "variable"
    name: str | None = None


class ProcessingCategoryGroup(Model):
    id: str
    name: str
    members: list[str]


class ProcessingLayoutDraft(Model):
    groups: list[ProcessingCategoryGroup]
    selected: list[str]
    nextGroup: int = Field(ge=1)


class ProcessingScopesDraft(Model):
    language: LanguageMaterialScope | None = None
    society: SocietyMaterialScope | None = None


class MaterialProcessingDraft(Model):
    input_materials: list[Material] | None = None
    output_material_id: str | None = None
    transform: ProcessingTransformDraft | None = None
    layout: ProcessingLayoutDraft | None = None
    editor: str | None = None
    scopes: ProcessingScopesDraft | None = None
    saved_scope_sides: list[Literal["language", "society"]] = Field(default_factory=list)
    reductionId: str | None = None
    selected_components: list[int] = Field(default_factory=list)
    component_material_ids: list[str] = Field(default_factory=list)


class ProcessingPage(Model):
    id: str = Field(min_length=1)
    revision: int = Field(default=0, ge=0)
    title: str
    material_ids: list[str] = Field(min_length=1)
    mode: Literal["transform", "scope", "reduction"]
    draft: MaterialProcessingDraft = Field(default_factory=MaterialProcessingDraft)
    source_exploration_id: str | None = None

    @model_validator(mode="after")
    def unique_materials(self):
        if len(set(self.material_ids)) != len(self.material_ids):
            raise ValueError("Processing inputs must be distinct materials")
        return self


class SaveProcessingDraft(Operation):
    page: ProcessingPage
    discard: bool = False


class ProcessingDraftOut(Model):
    research_id: str
    page: ProcessingPage
    discarded: bool


class ViewState(Model):
    reading_place: WorkbenchPlace | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    path_reading: PathReading | None = None
    active_analysis_id: str | None = None
    open_analysis_ids: list[str] = Field(default_factory=list)
    analysis_section: Literal["method", "execution", "results"] | None = None
    continuity: ResearchContinuity | None = None
    center: Literal["overview", "exploration", "processing", "source", "analysis", "candidates"] = (
        "overview"
    )
    explorations: list[ExplorationPage] = Field(default_factory=list)
    active_exploration_id: str | None = None
    open_processing_ids: list[str] = Field(default_factory=list)
    active_processing_id: str | None = None

    candidates: CandidateDraft | None = None

    analysis_scroll: float | None = Field(default=None, ge=0)
    code_reading: CodeReading | None = None
    reader_return: (
        Literal["overview", "exploration", "processing", "analysis", "candidates"] | None
    ) = None
    inspector_collapsed: bool | None = None
    card: Measurement | None = None
    card_material_id: str | None = None
    card_adoption_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    inspector: Literal["members", "evidence", "assistant"] = "assistant"
    reader: ReaderState | None = None

    @model_validator(mode="after")
    def unique_processing_pages(self):
        ids = set(self.open_processing_ids)
        if len(ids) != len(self.open_processing_ids):
            raise ValueError("Processing page IDs must be unique")
        if self.active_processing_id is not None and self.active_processing_id not in ids:
            raise ValueError("Active processing page must exist")
        return self


class SaveView(Operation):
    expected_version: int = Field(ge=1)
    view: ViewState
