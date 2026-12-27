"""Paired within/between contrasts on a declared linear predictor scale."""

from typing import Literal

import numpy as np
from pydantic import Field, JsonValue, model_validator

from research_methods.models.bayesian_regression.family_decomposition import (
    identified_direction,
    orthogonal_to_null_space,
)

from .terms import ScientificModel


class Posterior(ScientificModel):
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


class DecompositionContrast(ScientificModel):
    contrast_id: str
    estimand: Literal["within_family", "between_family", "between_minus_within"]
    parameter_weights: dict[str, float]
    linear_predictor: Posterior
    has_focal_direction_support: bool
    identified_by_design: bool
    information_reason: str | None
    unit: str
    original_delta: float | None = None
    from_code_id: str | None = None
    to_code_id: str | None = None


class DecompositionResult(ScientificModel):
    focal_variable_id: str
    kind: Literal["continuous", "nominal", "ordinal"]
    contrasts: list[DecompositionContrast]
    support: dict[str, JsonValue]
    conditioning: str = (
        "Other predictors, dependence effects and frozen family composition held fixed; "
        "between changes hold within deviations fixed."
    )
    reference_language_keys: list[str]
    method: Literal["same_joint_posterior_draws"] = "same_joint_posterior_draws"


def posterior_summary(values):
    low, median, high = np.quantile(values, [0.025, 0.5, 0.975])
    return Posterior(
        mean=float(np.mean(values)),
        sd=float(np.std(values, ddof=1)),
        q025=float(low),
        median=float(median),
        q975=float(high),
    )


def derive_decomposition(design, term, coefficient_draws, *, design_columns):
    """Named, jointly sampled coefficients in the frozen design coordinates."""
    names = design["within_parameters"]
    between_names = design["between_parameters"]
    if not set(names + between_names) <= set(design_columns) & coefficient_draws.keys():
        raise ValueError("Supply all named within and between coefficient draws")
    n = len(coefficient_draws[names[0]])
    null_space = np.asarray(design["unidentified_parameter_directions"], dtype=float).reshape(
        -1, len(design_columns)
    )
    continuous = design["kind"] == "continuous"

    def matrix(parameters):
        result = np.column_stack([coefficient_draws[p] for p in parameters]).astype(float)
        if n < 2 or result.shape != (n, len(parameters)) or not np.isfinite(result).all():
            raise ValueError("Decomposition coefficient dimensions or finite values differ")
        return result

    within, between = matrix(names), matrix(between_names)
    if continuous:
        scale = term["resolved_scale"]
        delta = scale["original_delta"]
        contrasts = [("increment", np.array([delta / scale["amount"]]), None, None)]
        unit = scale["original_unit"]
    else:
        codes = design["codes"]
        contrasts = [
            (a + "→" + b, np.eye(len(codes))[j] - np.eye(len(codes))[i], a, b)
            for i, a in enumerate(codes)
            for j, b in enumerate(codes)
            if i != j
        ]
        delta, unit = None, "unit_category_composition_transfer"
    results = []
    reference = design["focal_reference_scale"]
    for contrast_id, direction, first, second in contrasts:
        wi = identified_direction(design["within_values"], direction, reference_scale=reference)
        bi = identified_direction(design["between_values"], direction, reference_scale=reference)
        w, b = within @ direction, between @ direction
        for estimand, values, focal_support, weights in (
            ("within_family", w, wi, dict(zip(names, direction, strict=True))),
            ("between_family", b, bi, dict(zip(between_names, direction, strict=True))),
            (
                "between_minus_within",
                b - w,
                wi and bi,
                dict(zip(between_names, direction, strict=True))
                | dict(zip(names, -direction, strict=True)),
            ),
        ):
            identified = orthogonal_to_null_space(
                [weights.get(name, 0.0) for name in design_columns],
                null_space,
                scales=design["diagnostic_scale"],
            )
            information_reason = None
            if not identified:
                information_reason = (
                    "The complete fixed design does not identify this contrast with the other "
                    "predictors included; posterior separation can depend on the priors."
                    if focal_support
                    else "The observed focal layer design does not support this contrast direction."
                )
            results.append(
                DecompositionContrast(
                    contrast_id=contrast_id,
                    estimand=estimand,
                    parameter_weights={k: float(v) for k, v in weights.items()},
                    linear_predictor=posterior_summary(values),
                    has_focal_direction_support=focal_support,
                    identified_by_design=identified,
                    information_reason=information_reason,
                    unit=unit,
                    original_delta=delta,
                    from_code_id=first,
                    to_code_id=second,
                )
            )
    return DecompositionResult(
        focal_variable_id=design["focal_variable_id"],
        kind=design["kind"],
        contrasts=results,
        support=design,
        reference_language_keys=design["language_keys"],
    )
