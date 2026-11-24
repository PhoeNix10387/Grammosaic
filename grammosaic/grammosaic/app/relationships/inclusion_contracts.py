"""Independent inclusion results, bound to the original owned relationship input."""

from typing import Literal

from pydantic import Field, JsonValue

from grammosaic.app.relationships.contracts import JobOut
from grammosaic.app.relationships.inclusion_reads import (
    InclusionMembersRequest as InclusionMembersRequest,
)
from grammosaic.app.relationships.inclusion_reads import (
    InclusionRead as InclusionRead,
)
from grammosaic.data.samples.frozen_review_types import FrozenLocation
from grammosaic.modeling.methods.inclusion_predictive_types import InclusionPredictiveReview
from grammosaic.modeling.methods.inclusion_types import (
    InclusionLocation,
    InclusionMemberPage,
    InclusionResultView,
)
from grammosaic.modeling.methods.model_construction import GaussianPrior
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation


class StartInclusion(Operation):
    relationship_input_job_id: str
    relationship_input_id: str
    intercept_prior: GaussianPrior | None = None
    y_prior: GaussianPrior | None = None
    predictive: bool = True
    draws: int = Field(default=300, ge=1, le=2000)
    seed: int = Field(default=20261014, ge=1, lt=2**31)


class StartInclusionChecks(InclusionRead, Operation):
    kind: Literal["prior", "posterior", "both"] = "posterior"
    draws: int = Field(default=300, ge=1, le=2000)
    seed: int = Field(default=20261014, ge=1, lt=2**31)


class InclusionSourceRequest(InclusionRead):
    location: InclusionLocation | FrozenLocation


class InclusionPredictiveRequest(InclusionRead):
    kind: Literal["prior", "posterior"]


class OwnedInclusion(Model):
    job: JobOut
    relationship_input_id: str
    value: InclusionResultView


class OwnedInclusionMembers(Model):
    job_id: str
    value: InclusionMemberPage


class OwnedInclusionSource(Model):
    job_id: str
    value: JsonValue


class OwnedInclusionPredictive(Model):
    job_id: str
    status: Literal["complete", "not_performed"]
    value: InclusionPredictiveReview | None = None
