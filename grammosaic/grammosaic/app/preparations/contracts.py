"""Typed scalar cells with separate job, result and physical asset identities."""

from typing import Literal

from pydantic import Field

from grammosaic.app.preparations.review_contracts import ResourceReadiness
from grammosaic.data.measurements.models import ExecutionInput
from grammosaic.data.samples.frozen_review_types import FrozenBinding, PublicIssue, RequestIntent
from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Measurement, Operation, OperationBasis


class Collection(Model):
    id: str
    name: str


class DataAssetStatus(Model):
    available: bool
    state: Literal["loading", "ready", "failed"] = "ready"
    error: str | None = None
    asset_id: str | None = None
    asset_version: str | None = None
    area_catalog_id: str | None = None
    catalog_context_id: str | None = None
    sources: dict[str, SourceIdentity] = Field(default_factory=dict)
    collections: list[Collection] = Field(default_factory=list)
    readiness: ResourceReadiness | None = None


class CreatePreparation(Operation):
    operation_basis: OperationBasis | None = None
    asset_id: str
    variables: list[str] = Field(min_length=1)
    response_variable_id: str
    society_collection_id: str | None = None
    catalog_context_id: str | None = None
    material_ids: list[str] | None = None


class PrepareCurrentSelection(Operation):
    """Explicit variables; the host supplies installed asset identities."""

    operation_basis: OperationBasis | None = None

    variables: list[str] = Field(min_length=1)
    response_variable_id: str
    society_collection_id: str | None = None
    workspace_plan_id: str | None = None
    material_ids: list[str] | None = None


class PreparationInput(Model):
    operation_basis: dict | None = None
    execution_input: ExecutionInput
    research_version: int
    workspace_plan_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    workspace_plan_version: int | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )
    question: str
    measurements: list[Measurement]
    variables: list[str]
    response_variable_id: str
    society_collection_id: str | None
    # Imported saved preparations may not record the original installation read asset.
    asset_id: str | None = None
    area_catalog_id: str | None = None
    catalog_context_id: str | None = None
    request_intent: RequestIntent = Field(default_factory=RequestIntent)


class PreparationOut(Model):
    overview_task_id: str | None = None
    overview_error: str | None = None
    id: str
    research_id: str
    status: Literal["queued", "running", "ready", "failed", "interrupted", "stopped"]
    phase: str
    generation: int
    analysis_requested: bool = False
    analysis_stopped: bool = False
    analysis_plan_id: str | None = None
    analysis_input_job_id: str | None = None
    analysis_error: str | None = None
    comparison_input_job_ids: list[str] = Field(default_factory=list)
    comparison_sample_id: str | None = None
    comparison_contribution_count: int | None = None
    comparison_language_count: int | None = None
    created_at: str
    updated_at: str
    input: PreparationInput
    source_preparation_id: str | None = None
    preparation_id: str | None = None
    ordinary_version: str | None = None
    population_id: str | None = None
    matching_id: str | None = None
    catalog_context_id: str | None = None
    frozen_binding: FrozenBinding | None = None
    frozen_binding_state: Literal["not_prepared", "verified", "incomplete", "conflict"] = (
        "not_prepared"
    )
    error: str | None = None
    public_issues: list[PublicIssue] = Field(default_factory=list)


class StopPreparation(Operation):
    expected_generation: int = Field(ge=1)
