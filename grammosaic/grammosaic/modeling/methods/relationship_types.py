"""Current relationship views and source locations; no historical model dispatch."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from grammosaic.data.samples.frozen_review_types import FrozenLocation, ReviewModel
from grammosaic.platform.contracts import Model


class Posterior(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    mean: float
    sd: float = Field(ge=0)
    q025: float
    median: float
    q975: float

    @model_validator(mode="after")
    def ordered(self):
        if not self.q025 <= self.median <= self.q975:
            raise ValueError("Posterior quantiles are unordered")
        return self


class ViewModel(Model):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class ContrastBase(ReviewModel):
    variable_id: str
    parameter_weights: dict[str, float]
    identified_by_fixed_design: bool
    prior_log_odds_sd: float = Field(gt=0)
    conditioning: Literal["other_predictors_and_dependence_effects_held_fixed"]
    posterior_available: Literal[False]


class CategoryComparison(ContrastBase):
    kind: Literal["category_comparison"]
    numerator_code_id: str
    denominator_code_id: str
    unit: Literal["original_category_pair"]


class ContinuousIncrement(ContrastBase):
    kind: Literal["continuous_increment"]
    original_delta: float = Field(gt=0)
    unit: str


ContrastDefinition = Annotated[
    CategoryComparison | ContinuousIncrement, Field(discriminator="kind")
]


class ArtifactLocation(ViewModel):
    input_id: str
    result_id: str | None = None
    artifact: Literal["input", "codebooks", "contributions", "result", "ess"]
    pointer: str = Field(pattern=r"^/")

    @model_validator(mode="after")
    def result_binding(self):
        if (self.artifact in {"result", "ess"}) != (self.result_id is not None):
            raise ValueError("Result location requires its saved result identity")
        return self


class Bindings(ViewModel):
    source_preparation_id: str
    population_id: str
    matching_id: str | None
    catalog_context_id: str
    tree_sha256: str | None


class SourceCategory(ViewModel):
    code_id: str
    label: str | None
    definition: str | None
    semantic: str
    source: ArtifactLocation


class BinaryOutcome(ViewModel):
    variable_id: str
    name: str
    database: Literal["grambank", "wals"]
    source_version: str | None
    event: SourceCategory
    complement: SourceCategory
    event_numeric_value: Literal[1] = 1
    complement_numeric_value: Literal[0] = 0
    unit: Literal["language"] = "language"


class Limitation(ViewModel):
    code: str
    message: str


class Interval(ViewModel):
    kind: Literal["bayesian_posterior"] = "bayesian_posterior"
    mass: Literal[0.95] = 0.95
    construction: Literal["equal_tailed"] = "equal_tailed"
    calibration: Literal["not_established"] = "not_established"


PredictiveStatus = Literal["not_performed", "running", "complete", "failed", "stopped"]


class NumericalState(ViewModel):
    ok: Literal[True]
    mode_status: Literal[0]
    backend_weights_verified: Literal[True]
    fit_seconds: float = Field(ge=0)
    warnings: list[str]
    prior_predictive: PredictiveStatus = "not_performed"
    posterior_predictive: PredictiveStatus = "not_performed"
    prior_sensitivity: Literal["not_performed"] = "not_performed"

    @model_validator(mode="before")
    @classmethod
    def exact_status_types(cls, value):
        value = dict(value)
        if (
            type(value.get("ok")) is not bool
            or type(value.get("backend_weights_verified")) is not bool
            or type(value.get("mode_status")) is not int
        ):
            raise ValueError("Numerical status requires actual booleans and integer mode code")
        return value


class DependenceScale(ViewModel):
    posterior: Posterior
    unit: Literal["log_odds", "km"]
    meaning: str
    interval: Interval
    source: ArtifactLocation


class Dependence(ViewModel):
    phylogeny_sd: DependenceScale | None
    spatial_sd: DependenceScale | None
    spatial_nominal_range: DependenceScale | None


class LocatedFact(ViewModel):
    key: str
    label: str
    value: JsonValue
    # Relative to this view, inside the host's saved tool result /data/value.
    pointer: str = Field(pattern=r"^/")


def _source(metadata, artifact, pointer, result_id=None):
    return ArtifactLocation(
        input_id=metadata["input_id"], result_id=result_id, artifact=artifact, pointer=pointer
    )


def _category(metadata, cards, variable_id, code):
    matches = [(i, c) for i, c in enumerate(cards) if c["id"] == variable_id]
    if len(matches) != 1:
        raise ValueError("Frozen variable codebook identity is not unique")
    index, card = matches[0]
    from grammosaic.data.measurements.models import Interpretation, MeasurementDefinition
    from grammosaic.data.samples.measurement_metadata import category_metadata, category_pointer

    description = MeasurementDefinition.model_validate(card)
    interpretations = [
        Interpretation.model_validate(value)
        for value in metadata["measurement_readings"][variable_id]["interpretations"]
    ]
    categories = category_metadata(description, interpretations)
    positions = [
        i for i, category in enumerate(categories) if category["code_id"] == code["code_id"]
    ]
    if len(positions) != 1:
        raise ValueError("Frozen category absent from original codebook")
    original = categories[positions[0]]
    if any(original[key] != code[key] for key in ("label", "definition", "semantic")):
        raise ValueError("Analytical category differs from the frozen measurement definition")
    return SourceCategory(
        **{k: code[k] for k in ("code_id", "label", "definition", "semantic")},
        source=_source(
            metadata, "codebooks", f"/{index}/{category_pointer(description, positions[0])}"
        ),
    )


LIMITS = (
    (
        "y_conditioned_population",
        "sample.original_languages 是有效 Y 单宽表中的原语言群体，分母已以 Y 可用为条件；"
        "不是整个源数据库的语言总数，不能据此断言源数据库没有 Y 缺失。",
    ),
    ("complete_records", "关联条件于当前连接且 Y/X 均可用的记录，不能外推为全语言库关联。"),
    (
        "posterior_calibration",
        "每语言一个Bernoulli观察；1/n仅用于平均语言内预测量，后验区间的校准尚未建立。",
    ),
    ("shared_y", "多社会行共享原语言 Y，并非新增地方测量；权重和不是独立样本数。"),
    ("proxy_context", "补充地点与谱系参照是近似，本次没有传播其补充不确定性。"),
    ("time", "没有自动时期匹配或时期调整。"),
    ("association", "没有插补、接入倾向校正或语系／地区平衡；结果是条件关联而非因果效果。"),
)


class CheckCoverage(ReviewModel):
    completed_stages: list[str]
    stopped_stage: str | None
    scanned_wide_rows: int = Field(ge=0)
    total_wide_rows: int = Field(ge=0)
    exhaustive_within_support_checks: bool
    not_checked: list[str]


class ContributionSources(ReviewModel):
    input_id: str
    contribution: ArtifactLocation
    original_sources: list[FrozenLocation]
    changes_model_scope: Literal[False] = False
