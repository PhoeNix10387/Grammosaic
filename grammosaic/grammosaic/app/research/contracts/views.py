from typing import Literal

from pydantic import Field, model_validator

from grammosaic.app.research.contracts.continuity import ResearchContinuity
from grammosaic.data.exploration.types import TransformMethod
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import (
    CodeLocation,
    ExplorationReference,
    LanguageMaterialScope,
    Material,
    Measurement,
    Operation,
    SocietyMaterialScope,
)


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


class PreparationView(Model):
    id: str | None = None
    scroll: float = Field(default=0, ge=0)


class CodeReading(CodeLocation):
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
    transform: ProcessingTransformDraft | None = None
    layout: ProcessingLayoutDraft | None = None
    editor: str | None = None
    scopes: ProcessingScopesDraft | None = None
    reductionId: str | None = None


class ProcessingPage(Model):
    id: str
    title: str
    material_ids: list[str] = Field(min_length=1)
    mode: Literal["transform", "scope", "reduction"]
    draft: MaterialProcessingDraft = Field(default_factory=MaterialProcessingDraft)
    open: bool = True
    source_trial_id: str | None = None
    source_exploration_id: str | None = None

    @model_validator(mode="after")
    def unique_materials(self):
        if len(set(self.material_ids)) != len(self.material_ids):
            raise ValueError("Processing inputs must be distinct materials")
        return self


class ViewState(Model):
    path_reading: PathReading | None = None
    active_analysis_id: str | None = None
    open_analysis_ids: list[str] = Field(default_factory=list)
    analysis_section: Literal["method", "execution", "results"] | None = None
    active_plan_id: str | None = None
    continuity: ResearchContinuity | None = None
    center: Literal[
        "overview", "exploration", "processing", "source", "analysis", "candidates", "preparation"
    ] = "overview"
    explorations: list[ExplorationPage] = Field(default_factory=list)
    active_exploration_id: str | None = None
    processing_pages: list[ProcessingPage] = Field(default_factory=list)
    active_processing_id: str | None = None

    candidates: CandidateDraft | None = None
    preparation: PreparationView | None = None

    analysis_scroll: float | None = Field(default=None, ge=0)
    results_view: Literal["model", "code"] | None = None
    code_reading: CodeReading | None = None
    reader_return: (
        Literal["overview", "exploration", "processing", "analysis", "candidates", "preparation"]
        | None
    ) = None
    inspector_collapsed: bool | None = None
    analysis_plan: str | None = None
    analysis_result: str | None = None
    analysis_revision: int | None = None
    analysis_contract: Literal["wide-additive-binary-relationship-v3",] | None = None
    analysis_input_job: str | None = None
    analysis_input_id: str | None = None
    analysis_content_result_id: str | None = None
    evidence: str | None = None
    card: Measurement | None = None
    card_material_id: str | None = None
    inspector: Literal["members", "evidence", "assistant"] = "assistant"
    reader: ReaderState | None = None

    @model_validator(mode="after")
    def unique_processing_pages(self):
        ids = {page.id for page in self.processing_pages}
        if len(ids) != len(self.processing_pages):
            raise ValueError("Processing page IDs must be unique")
        if self.active_processing_id is not None and self.active_processing_id not in ids:
            raise ValueError("Active processing page must exist")
        return self


class SaveView(Operation):
    expected_version: int = Field(ge=1)
    view: ViewState
