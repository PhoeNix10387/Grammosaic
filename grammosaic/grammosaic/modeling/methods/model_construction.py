"""Read-only candidate construction. No method adoption, numerical input, R or account writes.

The caller supplies frozen source facts. This preview does not replace the frozen reader's
binding/observation/context checks, or the eventual versioned numerical support service.
The centered model configuration is adopted. A built preview is still not a numerical input.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue, StrictInt, model_validator
from research_methods.models.binary.design import (
    prior_probability_summary as prior_probability_summary,
)

from grammosaic.data.samples.frozen_review_types import FrozenLocation, ReviewModel
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.samples.value_availability import Status

VERSION = "model-construction-preview-v1"


class GaussianPrior(ReviewModel):
    version: Literal["independent-gaussian-v1"] = "independent-gaussian-v1"
    center: float
    sd: float = Field(gt=0)


class CenteredIndexPrior(ReviewModel):
    version: Literal["symmetric-centered-index-gaussian-v1"] = (
        "symmetric-centered-index-gaussian-v1"
    )
    pairwise_log_odds_sd: float = Field(gt=0)


class SourceLevel(ReviewModel):
    code_id: str
    label: str | None = None
    source: FrozenLocation


class TermBase(ReviewModel):
    variable_id: str
    label: str | None = None
    source_role: str | None = None
    source_declared_type: str | None
    source: FrozenLocation
    representation_reason: str = Field(min_length=1)


class IndexTerm(TermBase):
    kind: Literal["nominal", "ordinal"]
    # Only substantive source levels. Special codes retain their own cell status.
    levels: list[SourceLevel] = Field(min_length=2)
    prior: CenteredIndexPrior | None
    ordered_code_ids: list[str] | None = None
    order_source: FrozenLocation | None = None

    @model_validator(mode="after")
    def valid_order(self):
        codes = [level.code_id for level in self.levels]
        if len(set(codes)) != len(codes):
            raise ValueError("Duplicate original Code_ID")
        if self.kind == "nominal" and (
            self.ordered_code_ids is not None or self.order_source is not None
        ):
            raise ValueError("Nominal does not imply an ordinal order")
        if self.ordered_code_ids is not None and (
            len(set(self.ordered_code_ids)) != len(self.ordered_code_ids)
            or set(self.ordered_code_ids) != set(codes)
        ):
            raise ValueError("Order must contain every substantive original Code_ID once")
        return self


class WeightedSD(ReviewModel):
    kind: Literal["language_weighted_sd"] = "language_weighted_sd"


class NaturalScale(ReviewModel):
    kind: Literal["natural_unit"] = "natural_unit"
    reference: float
    amount: float = Field(gt=0)
    unit: str = Field(min_length=1)


class ContinuousTerm(TermBase):
    kind: Literal["continuous"] = "continuous"
    # The first candidate component handles identity only, not implicit log transforms.
    transform: Literal["identity"] = "identity"
    unit: str = Field(min_length=1)
    scale: Annotated[WeightedSD | NaturalScale, Field(discriminator="kind")]
    prior: GaussianPrior | None

    @model_validator(mode="after")
    def same_explicit_unit(self):
        if isinstance(self.scale, NaturalScale) and self.scale.unit != self.unit:
            raise ValueError("Natural-scale amount must use the stated measurement unit")
        return self


Term = Annotated[IndexTerm | ContinuousTerm, Field(discriminator="kind")]


class ConstructionRequest(ReviewModel):
    version: Literal["model-construction-request-v1"] = "model-construction-request-v1"
    source_preparation_id: str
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
        for term in self.terms:
            locations = [term.source]
            if isinstance(term, IndexTerm):
                locations.extend(level.source for level in term.levels)
                if term.order_source is not None:
                    locations.append(term.order_source)
            if any(loc.source_preparation_id != self.source_preparation_id for loc in locations):
                raise ValueError("Term evidence belongs to a different frozen preparation")
        return self


class CandidateCell(ReviewModel):
    status: Status
    value: JsonValue
    code_id: str | None
    observation: FrozenLocation | None
    # Explicit decoding of a source-declared numeric measurement; original value stays above.
    numeric_value: float | None = None
    source_semantic: str | None = None
    semantic_mapping_id: str | None = None
    original_code: JsonValue = None

    @model_validator(mode="after")
    def original_observation(self):
        if self.status == "no_observation" and self.observation is not None:
            raise ValueError("A missing original observation has no observation locator")
        if self.status == "usable" and self.observation is None:
            raise ValueError("Usable values must retain an original observation")
        return self


class CandidateRow(ReviewModel):
    language_object_key: str
    society_object_key: str | None
    cells: dict[str, CandidateCell]
    wide_locations: list[FrozenLocation] = Field(min_length=1)


class ConstructionIssue(ReviewModel):
    code: str
    message: str
    variable_id: str | None = None
    locations: list[FrozenLocation] = Field(default_factory=list)


class ConstructionPreview(ReviewModel):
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
    input_id: None = None
    numerical_input_created: Literal[False] = False
    execution_authorized: Literal[False] = False
    validation_scope: Literal["caller_supplied_source_facts_and_candidate_design"] = (
        "caller_supplied_source_facts_and_candidate_design"
    )


_ISSUE_MESSAGES = {
    "Outcome observations disagree for one language.": (
        "同一原语言记录的 Y 观察不一致；不把重复贡献当成新的语言测量。"
    ),
    "A society is assigned to multiple languages.": (
        "同一社会出现在多个语言配对中；须回查原冻结配对。"
    ),
    "Repeated language/society contributions have conflicting observations.": (
        "同一冻结语言／社会配对出现不一致的原观察或值；不选择首条。"
    ),
    "A usable outcome code is absent from the binary mapping.": (
        "有效 Y 原码未包含在明确二值映射。"
    ),
    "A usable category code is absent from the supplied codebook.": (
        "有效类别原码未包含在该变量代码本。"
    ),
    "Continuous terms require explicit numeric measurements, not category codes.": (
        "连续表示需要明确数值测量；不把原类别码转换为数值。"
    ),
    "No complete contributions are available.": ("全部所选变量下没有共同有效配对贡献。"),
    "The common sample must contain both binary outcome levels.": (
        "共同样本需要同时保留二值 Y 的两类。"
    ),
    "An intercept prior is required.": "候选的全局截距先验尚未明确。",
    "Ordinal terms require a complete order and its provenance.": ("需要完整原类别顺序及其依据。"),
    "A category term has fewer than two observed levels.": (
        "共同贡献中该类别变量少于两个实际类别。"
    ),
    "A centered category contrast prior is required.": (
        "该中心化索引变量的类别对比先验尺度尚未明确。"
    ),
    "A continuous term has zero variance on the common support.": (
        "共同有效贡献中连续项零方差，不能估计该项变化。"
    ),
    "A continuous slope prior is required.": "该连续项的斜率先验尚未明确。",
}


def construct_preview(
    request: ConstructionRequest, rows: list[CandidateRow], *, decomposition=None, family_roots=None
):
    """Validate application evidence and adapt the independent scientific design."""
    from research_methods.models.binary import design as scientific_design
    from research_methods.models.binary import schema as scientific_schema

    # Evidence remains mandatory in the application even though scientific ordering
    # can be supplied directly by an independent caller.
    scientific_request = request.model_dump(mode="json")
    for term in scientific_request["terms"]:
        if term["kind"] == "ordinal" and term["order_source"] is None:
            term["ordered_code_ids"] = None
    for row in rows:
        locations = [
            *row.wide_locations,
            *[cell.observation for cell in row.cells.values() if cell.observation is not None],
        ]
        if any(loc.source_preparation_id != request.source_preparation_id for loc in locations):
            raise ValueError("Candidate location belongs to a different frozen preparation")
    result = scientific_design.construct_preview(
        scientific_schema.ConstructionRequest.model_validate(scientific_request),
        [
            scientific_schema.CandidateRow.model_validate(row.model_dump(mode="json"))
            for row in rows
        ],
        decomposition=decomposition,
        family_roots=family_roots,
    ).model_dump(mode="json")
    for issue in result["issues"]:
        issue["message"] = _ISSUE_MESSAGES.get(issue["message"], issue["message"])
    result["preview_id"] = key(
        VERSION,
        dict(
            request=request.model_dump(mode="json"), rows=[r.model_dump(mode="json") for r in rows]
        ),
    )
    return ConstructionPreview.model_validate(result)
