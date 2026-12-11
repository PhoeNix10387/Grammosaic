"""Host handles are distinct from immutable domain content identities."""

from typing import Literal

from pydantic import Field, JsonValue, field_validator, model_validator

from grammosaic.data.measurements.models import (
    Adoption,
    ContentReference,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.modeling.methods import additive_contracts as additive
from research_methods.models.binary.predictive_types import PredictiveReview
from grammosaic.modeling.methods.relationship_types import ArtifactLocation, PredictiveStatus
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation, WorkspacePlan

SpecificationValue = additive.Specification
InputValue = additive.InputView
ResultValue = additive.ResultView


class PreparationBinding(Model):
    preparation_job_id: str
    preparation_id: str
    source_preparation_id: str
    catalog_context_id: str


class SaveSpecification(Operation):
    preparation: PreparationBinding
    specification: SpecificationValue


class ReviseSpecification(SaveSpecification):
    expected_revision: int = Field(ge=1)
    reason: str = "用户修改方案"


class StartRelationshipAnalysis(Operation):
    preparation: PreparationBinding
    specification: SpecificationValue
    plan_id: str | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class StartCompiledAnalysis(Operation):
    expected_revision: int = Field(ge=1)


class RelationshipPlanOut(Model):
    version: Literal["owned-wide-relationship-plan-v1"] = "owned-wide-relationship-plan-v1"
    id: str
    research_id: str
    revision: int
    research_version: int
    preparation: PreparationBinding
    specification: SpecificationValue
    created_at: str
    updated_at: str
    reason: str
    workspace_plan: WorkspacePlan | None = None

    @field_validator("specification", mode="before")
    @classmethod
    def original_method(cls, value):
        return additive.frozen_specification(value) if isinstance(value, dict) else value


class PrepareInput(Operation):
    expected_revision: int = Field(ge=1)


class AuthorizeRelationshipRun(Operation):
    expected_revision: int | None = Field(default_factory=lambda: None, ge=1)
    input_job_id: str
    input_id: str
    authorization_note: str = "用户请求运行当前输入"
    authorized: Literal[True]

    @field_validator("authorized", mode="before")
    @classmethod
    def explicit_boolean(cls, value):
        if value is not True:
            raise ValueError("Explicit boolean execution authorization required")
        return value


# Internal concise names do not change existing OpenAPI component identities.
PlanOut = RelationshipPlanOut
AuthorizeRun = AuthorizeRelationshipRun


class StopJob(Operation):
    expected_generation: int = Field(ge=1)


class RetryPredictiveCheck(Operation):
    expected_generation: int = Field(ge=1)


class StartLocalESS(Operation):
    expected_generation: int = Field(ge=1)


def can_start_predictive(kind, status):
    return status in {"failed", "stopped"} or (kind == "prior" and status == "not_computed")


class RunPredictiveProgress(Model):
    draws: int = Field(
        default=300,
        ge=1,
        le=2000,
        description="先验检查抽样数；纳入模型也用于后验。关系模型后验使用共同材料的全部样本。",
    )
    seed: int = Field(default=20261013, ge=1, lt=2**31)
    prior: Literal["not_computed", "running", "available", "failed", "stopped"] = "not_computed"
    posterior: Literal["not_computed", "running", "available", "failed", "stopped"] = "not_computed"
    errors: dict[Literal["prior", "posterior"], str] = Field(default_factory=dict)


class JobOut(Model):
    version: Literal["owned-wide-relationship-job-v1"] = "owned-wide-relationship-job-v1"
    id: str
    research_id: str
    plan_id: str
    revision: int
    kind: Literal["input", "run", "inclusion"]
    status: Literal["queued", "running", "ready", "succeeded", "failed", "stopped", "interrupted"]
    generation: int
    created_at: str
    updated_at: str
    input_job_id: str | None = None
    input_id: str | None = None
    result_handle: str | None = None
    content_result_id: str | None = None
    error: str | None = None
    run_requested: bool = False
    run_job_id: str | None = None
    ess_status: Literal["not_computed", "running", "available", "failed", "stopped"] = (
        "not_computed"
    )
    ess_error: str | None = None
    postprocessing_stage: Literal["loo", "probability", "ess", "predictive"] | None = None
    loo_error: str | None = None
    inclusion_input_id: str | None = None
    predictive: RunPredictiveProgress | None = None


class RelationshipAnalysisStarted(Model):
    plan: PlanOut
    job: JobOut


class OwnedInput(Model):
    version: Literal["owned-relationship-input-v1"] = "owned-relationship-input-v1"
    job: JobOut
    plan: PlanOut
    current_specification_matches: bool
    value: InputValue

    @model_validator(mode="after")
    def method_matches(self):
        if (
            self.value.contract != self.plan.specification.version
            or self.value.specification != self.plan.specification
        ):
            raise ValueError("Input method differs from the frozen specification")
        return self


class OwnedResult(Model):
    version: Literal["owned-relationship-result-v1"] = "owned-relationship-result-v1"
    id: str
    run_id: str
    input_job_id: str
    plan: PlanOut
    current_specification_matches: bool
    value: ResultValue

    @model_validator(mode="after")
    def method_matches(self):
        if (
            self.value.input.contract != self.plan.specification.version
            or self.value.input.specification != self.plan.specification
        ):
            raise ValueError("Result method differs from the frozen specification")
        return self


class ContributionRequest(Model):
    input_id: str
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=200)
    scope: additive.Scope | None = None


class LocationRequest(Model):
    location: ArtifactLocation


class AdditiveRelationshipMeasurement(Model):
    input_id: str
    variable: MeasurementDefinition
    measurement_ref: ContentReference
    interpretations: list[Interpretation]
    interpretation_refs: list[ContentReference]
    numeric: bool
    adoption: Adoption
    preparation_binding: additive.Bindings
    source: ArtifactLocation
    derivation: dict[str, JsonValue] | None = None


class RelationshipLocationOut(Model):
    input_id: str
    result_id: str | None
    location: ArtifactLocation
    value: JsonValue
    read_only: Literal[True]


class OwnedPredictiveReview(Model):
    input_job_id: str
    input_id: str
    result_handle: str | None = None
    content_result_id: str | None = None
    kind: Literal["prior", "posterior"]
    status: PredictiveStatus | Literal["not_ready"]
    value: PredictiveReview | None = None


class OwnedPredictiveOverview(OwnedPredictiveReview):
    """Bound assistant summary; exact scientific detail belongs to the pinned review."""
    edition: str = Field(pattern=r"^[0-9a-f]{64}$")
    value: dict
    method_references: list[dict[str, str]] = Field(default_factory=list)
    deferred_evidence_refs: list[str]
    reading_note: str
