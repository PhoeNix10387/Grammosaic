"""Conditional local ESS numerical material; caller provenance is opaque."""

from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from .schema import ScientificModel as _ScientificModel


class ScientificModel(_ScientificModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class ESSReason(ScientificModel):
    code: str
    message: str


class ESSValue(ScientificModel):
    full_coefficients: list[float]
    reduced_coefficients: list[float]
    status: Literal["available", "unavailable"]
    variance_dep: float | None = Field(default=None, gt=0)
    variance_ind: float | None = Field(default=None, gt=0)
    ess: float | None = Field(default=None, gt=0)
    above_languages: bool
    reason: ESSReason | None
    source: dict | None = None

    @model_validator(mode="after")
    def availability(self):
        values = (self.variance_dep, self.variance_ind, self.ess)
        if self.status == "available":
            if any(value is None for value in values) or self.reason is not None:
                raise ValueError("Available ESS needs both working variances and an estimate")
        elif any(value is not None for value in values) or self.reason is None:
            raise ValueError("Unavailable ESS needs a reason and no invented estimate")
        return self


class ContrastESS(ESSValue):
    definition: dict


class ParameterESS(ESSValue):
    parameter: str
    variable_id: str | None
    code_id: str | None
    role: Literal["global_intercept", "centered_category", "continuous_slope"]


class LanguageESSPoint(ScientificModel):
    language_key: str
    linear_predictor_mean: float
    probability: float = Field(ge=0, le=1)
    work_variance: float | None = Field(default=None, gt=0)
    latent_variance: float | None = Field(default=None, ge=0)


class ESSConditions(ScientificModel):
    hyperparameters: dict[str, float]
    point_rule: Literal["logistic_of_saved_language_linear_predictor_posterior_mean"]
    full_columns: list[str]
    coordinate_labels: list[str]
    coordinate_transform: list[list[float]]
    language_points: list[LanguageESSPoint]
    covariance: dict | None = None
    information_condition: dict[str, float] | None = None


class ConditionalLocalESS(ScientificModel):
    version: Literal["conditional-local-contrast-ess-v1"] = "conditional-local-contrast-ess-v1"
    label: Literal["ESS"] = "ESS"
    input_id: str | None = None
    result_id: str | None = None
    language_observations: int = Field(gt=0)
    status: Literal["available", "partial", "unavailable"]
    conditions: ESSConditions
    estimates: list[ContrastESS]
    parameter_estimates: list[ParameterESS] = Field(default_factory=list)
    runtime: dict[str, str]
    definition: str = (
        "V_dep=[X_L^T(D+C)^-1 X_L]^-1; "
        "V_ind=[X_L^T(D+diag(C))^-1 X_L]^-1; "
        "ESS_c=L*(c^T V_ind c)/(c^T V_dep c)，X_L与c均转入完整零和满秩坐标。"
    )
    independent_reference: str = "保持实际设计、概率和各语言边际潜在方差，只移除跨语言协方差。"
    covariance_kind: Literal["model_covariance_at_fixed_hyperparameters"] = (
        "model_covariance_at_fixed_hyperparameters"
    )
    meaning: str = "固定依赖参数、局部线性化条件下的独立信息量等效估计。"
    fixed_effect_prior_precision_used: Literal[False] = False
    limitations: list[str] = Field(
        default_factory=lambda: [
            "局部工作高斯近似，不是原二值模型的精确 Fisher 信息或单一有效语言数。",
            "条件点来自保存后验：logistic(语言级线性预测量后验均值)，不是后验平均概率。",
            "依赖超参数固定为保存后验中位数，未传播其不确定性；条件点仍受原先验影响。",
            "两种固定信息均不加入固定效应先验精度，不把后验收缩直接当成数据信息。",
            "超过语言数的值表示相对该独立参照的对比信息优势，不裁剪，也不表示更多独立语言。",
            "OR沿用相应log-odds对比的ESS；不证明区间覆盖、代表性或因果识别。",
        ]
    )

    @model_validator(mode="after")
    def binding_and_formula(self):
        import math

        items = [*self.estimates, *self.parameter_estimates]
        for item in items:
            if item.status == "available":
                expected = self.language_observations * item.variance_ind / item.variance_dep
                if not math.isclose(item.ess, expected, rel_tol=1e-10):
                    raise ValueError("ESS differs from the declared variance ratio")
                if item.above_languages != (item.ess > self.language_observations):
                    raise ValueError("ESS above-L flag must not hide or clip its value")
        available = sum(item.status == "available" for item in items)
        expected_status = (
            "available" if available == len(items) else "partial" if available else "unavailable"
        )
        if self.status != expected_status:
            raise ValueError("ESS availability differs from its contrast estimates")
        return self
