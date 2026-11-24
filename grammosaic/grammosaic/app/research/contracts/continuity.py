"""Original reading and return positions; editable plans live in research.objects."""

from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from grammosaic.app.research.contracts.analysis import RelationshipFocus
from grammosaic.app.research.contracts.data_discussions import InclusionDiscussion, WideDiscussion
from grammosaic.app.research.contracts.diagnostic_requests import (
    PredictiveDiscussion,
)
from grammosaic.modeling.methods import additive_contracts as additive
from grammosaic.modeling.methods.relationship_types import ArtifactLocation
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import (
    CategoryDifferenceSelection,
    CodeReference,
    Operation,
    VisualizationReference,
)

SpecificationValue = additive.Specification


class RelationshipPosition(Model):
    kind: Literal["relationship"] = "relationship"
    focus: RelationshipFocus
    mode: Literal["plan", "input", "result", "contributions", "measurement", "location"]
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=1000)
    scope: additive.Scope | None = None
    variable_id: str | None = None
    location: ArtifactLocation | None = None
    contrast_index: int | None = Field(default=None, ge=0)
    family_comparison: additive.FamilyComparisonRequest | None = None
    category_difference_selection: CategoryDifferenceSelection | None = None
    scroll: float = Field(default=0, ge=0)

    @field_validator("focus", mode="before")
    @classmethod
    def strict_focus(cls, value):
        return RelationshipFocus.model_validate(value, strict=True)

    @model_validator(mode="after")
    def required_bindings(self):
        if self.contrast_index is not None and self.mode != "result":
            raise ValueError("A selected comparison belongs to result reading")
        if self.family_comparison is not None and (
            self.mode != "result" or self.contrast_index is not None
        ):
            raise ValueError("Family selection belongs to its own result reading")
        if self.category_difference_selection is not None and (
            self.mode != "result"
            or self.contrast_index is not None
            or self.family_comparison is not None
        ):
            raise ValueError("Selected category differences belong to their own result reading")
        if self.mode != "plan" and not self.focus.analysis_input_job:
            raise ValueError("Reading position requires its original input")
        if self.mode == "result" and not self.focus.analysis_result:
            raise ValueError("Result reading position requires its original result")
        if (self.mode == "measurement") != (self.variable_id is not None):
            raise ValueError("Measurement positions require an explicit variable")
        if (self.mode == "location") != (self.location is not None):
            raise ValueError("Location positions require an explicit artifact location")
        if self.location and (
            self.location.input_id != self.focus.analysis_input_id
            or self.location.result_id is not None
            and self.location.result_id != self.focus.analysis_content_result_id
        ):
            raise ValueError("Location differs from the original reading identities")
        if self.mode != "contributions" and self.scope is not None:
            raise ValueError("Contribution filters belong to contribution reading")
        return self


class DiagnosticPosition(Model):
    kind: Literal["diagnostic"] = "diagnostic"
    request: Annotated[PredictiveDiscussion, Field(discriminator="kind")]
    focus: RelationshipFocus | None = None
    scroll: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def original_target(self):
        if (
            self.focus is None
            or self.focus.analysis_input_job != self.request.input_job_id
            or self.focus.analysis_input_id != self.request.input_id
            or self.request.prediction_kind == "posterior"
            and (
                self.focus.analysis_result != self.request.result_handle
                or self.focus.analysis_content_result_id != self.request.content_result_id
            )
        ):
            raise ValueError("Predictive position differs from its original input/result focus")
        return self


class ReferencePosition(Model):
    kind: Literal["reference"] = "reference"
    task_id: str = Field(min_length=1)
    reference: str = Field(min_length=1)
    scroll: float = Field(default=0, ge=0)


class DataPosition(Model):
    kind: Literal["data"] = "data"
    request: Annotated[WideDiscussion | InclusionDiscussion, Field(discriminator="kind")]
    scroll: float = Field(default=0, ge=0)


class CodePosition(CodeReference):
    scroll: float = Field(default=0, ge=0)


class VisualizationPosition(VisualizationReference):
    scroll: float = Field(default=0, ge=0)


class InterpretationPosition(Model):
    kind: Literal["interpretation"] = "interpretation"
    task_id: str = Field(min_length=1)
    pointer: str = Field(pattern=r"^/")
    scroll: float = Field(default=0, ge=0)


class SourcePosition(Model):
    kind: Literal["source"] = "source"
    task_id: str = Field(min_length=1)
    reference: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    release: str = Field(min_length=1)
    identity: str | None = None
    mode: Literal["text", "pdf"] = "text"
    page: int = Field(default=1, ge=1)
    zoom: float = Field(default=1, ge=0.25, le=4)
    scroll: float = Field(default=0, ge=0)
    offset: int = Field(default=0, ge=0)


ReadingPosition = Annotated[
    RelationshipPosition
    | DiagnosticPosition
    | ReferencePosition
    | InterpretationPosition
    | SourcePosition
    | DataPosition
    | CodePosition
    | VisualizationPosition,
    Field(discriminator="kind"),
]


class ResearchContinuity(Model):
    version: Literal["research-continuity-v1"] = "research-continuity-v1"
    reading: ReadingPosition | None = None
    return_to: ReadingPosition | None = None


class SaveContinuity(Operation):
    expected_view_version: int = Field(ge=1)
    continuity: ResearchContinuity


class ContinuityOut(Model):
    version: Literal["owned-research-continuity-v1"] = "owned-research-continuity-v1"
    research_id: str
    view_version: int
    value: ResearchContinuity
