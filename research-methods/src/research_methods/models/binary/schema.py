"""Scientific binary-design inputs; provenance is optional opaque caller data."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue, StrictInt, model_validator

from ..bayesian_regression.terms import (
    ConstructionIssue as ConstructionIssue,
)
from ..bayesian_regression.terms import (
    ContinuousTerm as ContinuousTerm,
)
from ..bayesian_regression.terms import (
    GaussianPrior as GaussianPrior,
)
from ..bayesian_regression.terms import (
    IndexTerm as PredictorIndexTerm,
)
from ..bayesian_regression.terms import (
    NaturalScale as NaturalScale,
)
from ..bayesian_regression.terms import (
    ScientificModel as ScientificModel,
)
from ..bayesian_regression.terms import (
    SourceLevel as SourceLevel,
)
from ..bayesian_regression.terms import (
    TermBase as TermBase,
)
from ..bayesian_regression.terms import (
    WeightedSD as WeightedSD,
)

VERSION = "model-construction-preview-v1"


class CenteredIndexPrior(ScientificModel):
    version: Literal["symmetric-centered-index-gaussian-v1"] = (
        "symmetric-centered-index-gaussian-v1"
    )
    pairwise_log_odds_sd: float = Field(gt=0)


class IndexTerm(PredictorIndexTerm):
    prior: CenteredIndexPrior | None


Term = Annotated[IndexTerm | ContinuousTerm, Field(discriminator="kind")]


class ConstructionRequest(ScientificModel):
    version: Literal["model-construction-request-v1"] = "model-construction-request-v1"
    source_preparation_id: str | None = None
    y_id: str
    y_codes: dict[str, Annotated[StrictInt, Field(ge=0, le=1)]]
    terms: list[Term]
    intercept_prior: GaussianPrior | None

    @model_validator(mode="after")
    def unique_roles(self):
        ids = [term.variable_id for term in self.terms]
        if len(set(ids)) != len(ids) or self.y_id in ids:
            raise ValueError("Each source variable has one explicit role")
        if len(self.y_codes) != 2 or set(self.y_codes.values()) != {0, 1}:
            raise ValueError("Explicit two-code binary Y mapping required")
        return self


class CandidateCell(ScientificModel):
    status: str
    value: JsonValue
    code_id: str | None = None
    observation: dict[str, JsonValue] | None = None
    # Explicit decoding of a source-declared numeric measurement; original value stays above.
    numeric_value: float | None = None
    source_semantic: str | None = None
    semantic_mapping_id: str | None = None
    original_code: JsonValue = None


class CandidateRow(ScientificModel):
    language_object_key: str
    society_object_key: str | None = None
    cells: dict[str, CandidateCell]
    wide_locations: list[dict[str, JsonValue]] = Field(default_factory=list)


class ConstructionPreview(ScientificModel):
    version: Literal["model-construction-preview-v1"] = VERSION
    preview_id: str
    status: Literal["candidate", "blocked"]
    issues: list[ConstructionIssue]
    scientific_decisions_pending: list[str]
    model_terms: list[dict[str, JsonValue]]
    sample: dict[str, JsonValue]
    contributions: list[dict[str, JsonValue]]
    design: dict[str, JsonValue] | None
    planned_contrasts: list[dict[str, JsonValue]]


class FamilyDecomposition(ScientificModel):
    focal_variable_id: str
    between_prior: GaussianPrior | CenteredIndexPrior
