"""Two levels and their paired difference from the fit's sealed joint draws."""

import numpy as np

from research_methods.models.bayesian_regression.family_decomposition import (
    identified_direction,
    orthogonal_to_null_space,
)

from . import probability_types as c
from .probabilities import posterior_summary


def derive_decomposition(design, term, joint, *, input_id, design_columns):
    if joint["input_id"] != input_id:
        raise ValueError("Decomposition joint input identity differs")
    n = joint["draws"]
    names = design["within_parameters"]
    between_names = design["between_parameters"]
    null_space = np.asarray(design["unidentified_parameter_directions"], dtype=float).reshape(
        -1, len(design_columns)
    )
    continuous = design["kind"] == "continuous"
    source = joint["focal_global_coefficients"]["continuous" if continuous else "category"]

    def matrix(parameters):
        result = np.column_stack([source[p] for p in parameters]).astype(float)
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
    for contrast_id, direction, first, second in contrasts:
        wi = identified_direction(design["within_values"], direction)
        bi = identified_direction(design["between_values"], direction)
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
                [weights.get(name, 0.0) for name in design_columns], null_space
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
                c.DecompositionContrast(
                    contrast_id=contrast_id,
                    estimand=estimand,
                    parameter_weights={k: float(v) for k, v in weights.items()},
                    log_odds=posterior_summary(values),
                    odds_ratio=posterior_summary(np.exp(values)),
                    has_focal_direction_support=focal_support,
                    identified_by_design=identified,
                    information_reason=information_reason,
                    unit=unit,
                    original_delta=delta,
                    from_code_id=first,
                    to_code_id=second,
                )
            )
    return c.DecompositionResult(
        focal_variable_id=design["focal_variable_id"],
        kind=design["kind"],
        contrasts=results,
        support=design,
        reference_language_keys=design["language_keys"],
    )
