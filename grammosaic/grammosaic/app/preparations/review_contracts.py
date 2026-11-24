"""Owned read envelopes; scientific facts and query semantics remain data/modeling owned."""

from typing import Literal

from pydantic import Field, JsonValue, StrictInt

from grammosaic.app.preparations.read_requests import (
    FrozenRead as FrozenRead,
)
from grammosaic.app.relationships.contracts import PlanOut, PreparationBinding
from grammosaic.app.relationships.design import ResearchDesign
from grammosaic.data.measurements.models import (
    ContentReference,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.data.samples.frozen_review_types import (
    FrozenBinding,
    FrozenLocation,
    PreparationOptions,
    PublicIssue,
)
from grammosaic.modeling.methods.additive_contracts import Specification
from grammosaic.modeling.methods.additive_contracts import SupportReview as AdditiveSupportReview
from grammosaic.platform.contracts import Model


class ResourceCapability(Model):
    state: Literal["loading", "ready", "unavailable", "changed", "not_prepared", "not_checked"]
    available: bool = False
    identity: str | None = None
    issues: list[PublicIssue] = Field(default_factory=list)


class ResourceReadiness(Model):
    public_sources: ResourceCapability
    catalog: ResourceCapability
    model_inputs: ResourceCapability
    execution_authorized: Literal[False] = False


class OptionsRequest(FrozenRead):
    variable_ids: list[str] = Field(min_length=1)


class BindDesignRequest(FrozenRead):
    design: ResearchDesign


class SourceLocationRequest(FrozenRead):
    location: FrozenLocation


class PreparationReadOut(Model):
    preparation_job_id: str
    generation: StrictInt
    read_only: Literal[True] = True
    execution_authorized: Literal[False] = False


class OwnedBinding(PreparationReadOut):
    version: Literal["owned-frozen-binding-v1"] = "owned-frozen-binding-v1"
    value: FrozenBinding


class FrozenMeasurementOption(Model):
    variable_id: str
    source: FrozenLocation
    variable: MeasurementDefinition
    measurement_ref: ContentReference
    interpretations: list[Interpretation]
    interpretation_refs: list[ContentReference]
    numeric: bool


class OwnedOptions(PreparationReadOut):
    value: PreparationOptions
    measurements: list[FrozenMeasurementOption] = Field(default_factory=list)


class OwnedBoundDesign(PreparationReadOut):
    preparation: PreparationBinding
    design: ResearchDesign
    specification: Specification


class OwnedSourceLocation(PreparationReadOut):
    location: FrozenLocation
    value: JsonValue


class SupportReviewRequest(FrozenRead):
    revision: StrictInt = Field(ge=1)


class OwnedSupportReview(PreparationReadOut):
    version: Literal["owned-relationship-support-review-v1"] = (
        "owned-relationship-support-review-v1"
    )
    plan: PlanOut
    current_specification_matches: bool
    value: AdditiveSupportReview
