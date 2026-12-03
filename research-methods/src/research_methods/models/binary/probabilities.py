"""Paired category and continuous probability standardization on explicit saved draws."""

import numpy as np
from scipy.special import expit

from . import probability_types as c


def posterior_summary(values):
    low, median, high = np.quantile(values, [0.025, 0.5, 0.975])
    return c.Posterior(
        mean=float(np.mean(values)),
        sd=float(np.std(values, ddof=1)),
        q025=float(low),
        median=float(median),
        q975=float(high),
    )


def continuous_grid(values, weights):
    """Inverse weighted empirical CDF; contribution weights total one per language."""
    order = np.argsort(values, kind="stable")
    cumulative = np.cumsum(weights[order]) / weights.sum()
    q25, q75 = [
        float(values[order[min(np.searchsorted(cumulative, q), len(values) - 1)]])
        for q in (0.25, 0.75)
    ]
    low, high = float(values.min()), float(values.max())
    grid = sorted(set(np.linspace(low, high, 41).tolist() + [q25, q75]))
    return low, high, q25, q75, grid


def summarize_joint_draws(meta, contributions, joint, *, expected_result_id, seed):
    """Replace category terms in paired full language predictors, retaining all background.

    For this additive model W eta + u_target - W u_observed is exactly W eta(target).
    Language-level predictors and coefficients MUST originate in the same joint draw.
    """
    if meta["specification"].get("family_decomposition"):
        from .decomposition_probabilities import summarize_decomposed

        return summarize_decomposed(meta, contributions, joint, expected_result_id, seed)
    keys = sorted({row["language_object_key"] for row in contributions})
    if (
        joint.get("input_id") != meta["input_id"]
        or joint.get("result_id") != expected_result_id
        or joint.get("complete_joint") is not True
        or joint.get("language_keys") != keys
        or joint.get("seed") != seed
    ):
        raise ValueError("Joint category draws differ from original input/result/language binding")
    eta = np.asarray(joint["language_linear_predictors"], dtype=float)
    if eta.ndim != 2 or eta.shape[0] < 2 or eta.shape[1] != len(keys) or not keys:
        raise ValueError("Joint language predictor dimensions differ")
    if not np.isfinite(eta).all():
        raise ValueError("Nonfinite joint language predictors")
    if (
        len(contributions) != meta["counts"]["contributions"]
        or len(keys) != meta["counts"]["languages"]
    ):
        raise ValueError("Frozen sample counts differ")
    groups = [
        [i for i, row in enumerate(contributions) if row["language_object_key"] == key]
        for key in keys
    ]
    for group in groups:
        weights = [contributions[i]["weight"] for i in group]
        if not np.allclose(weights, 1 / len(group), rtol=0, atol=1e-12):
            raise ValueError("Frozen language weights must remain original 1/n")
    family = joint.get("family_effects")
    config = (meta["specification"].get("family_heterogeneity") or {}).get("coefficient")
    if config and (not family or family["variable_id"] != config["focal_variable_id"]):
        raise ValueError("Joint family coefficients missing or focal identity differs")

    def deviation(variable_id, code):
        if not family or family["variable_id"] != variable_id:
            return np.zeros_like(eta)
        values = np.asarray(family["deviations"][code], dtype=float)
        if values.shape != eta.shape or not np.isfinite(values).all():
            raise ValueError("Joint family deviations must align with languages and draws")
        return values

    categories, differences = [], []
    terms = [
        c.IndexTermView.model_validate(t)
        for t in meta["terms"]
        if t.get("representation") == "index_variables"
    ]
    expected_parameters = {m.parameter for term in terms for m in term.index_variable_mapping}
    if set(joint["category_coefficients"]) != expected_parameters:
        raise ValueError("Joint category parameter mapping differs")
    coefficients = {
        name: np.asarray(values, dtype=float)
        for name, values in joint["category_coefficients"].items()
    }
    if any(
        values.shape != (eta.shape[0],) or not np.isfinite(values).all()
        for values in coefficients.values()
    ):
        raise ValueError("Joint category coefficients must align with predictor draws")
    for term in terms:
        mapping = {m.code_id: coefficients[m.parameter] for m in term.index_variable_mapping}
        observed = np.column_stack(
            [
                sum(
                    contributions[i]["weight"]
                    * mapping[contributions[i]["values"][term.variable_id]]
                    for i in group
                )
                for group in groups
            ]
        )
        family_observed = np.column_stack(
            [
                sum(
                    contributions[i]["weight"]
                    * deviation(term.variable_id, contributions[i]["values"][term.variable_id])[
                        :, j
                    ]
                    for i in group
                )
                for j, group in enumerate(groups)
            ]
        )
        probabilities = {}
        for code, values in mapping.items():
            probabilities[code] = expit(
                eta
                - observed
                - family_observed
                + values[:, None]
                + deviation(term.variable_id, code)
            ).mean(axis=1)
            categories.append(
                c.CategoryProbability(
                    variable_id=term.variable_id,
                    code_id=code,
                    posterior=posterior_summary(probabilities[code]),
                )
            )
        for origin in mapping:
            for target in mapping:
                if origin != target:
                    differences.append(
                        c.CategoryProbabilityDifference(
                            variable_id=term.variable_id,
                            from_code_id=origin,
                            to_code_id=target,
                            posterior=posterior_summary(
                                probabilities[target] - probabilities[origin]
                            ),
                        )
                    )
    continuous = []
    continuous_terms = [
        c.ContinuousTermView.model_validate(t)
        for t in meta["terms"]
        if t.get("representation") != "index_variables"
    ]
    slopes = joint.get("continuous_coefficients", {})
    if set(slopes) != {t.parameter for t in continuous_terms}:
        raise ValueError("Joint continuous parameter mapping differs")
    for term in continuous_terms:
        slope = np.asarray(slopes[term.parameter], dtype=float)
        if slope.shape != (eta.shape[0],) or not np.isfinite(slope).all():
            raise ValueError("Joint continuous coefficients must align with predictor draws")
        values = np.asarray([r["values"][term.variable_id] for r in contributions], dtype=float)
        weights = np.asarray([r["weight"] for r in contributions], dtype=float)
        if not np.isfinite(values).all():
            raise ValueError("Nonfinite frozen continuous values")
        low, high, q25, q75, grid = continuous_grid(values, weights)
        scale = term.resolved_scale
        transformed = (values - scale.reference) / scale.amount
        observed = np.asarray([sum(weights[i] * transformed[i] for i in g) for g in groups])
        predictions = {
            target: expit(
                eta
                + (slope[:, None] + deviation(term.variable_id, "slope"))
                * ((target - scale.reference) / scale.amount - observed[None, :])
            ).mean(axis=1)
            for target in grid
        }
        continuous.append(
            c.ContinuousProbability(
                variable_id=term.variable_id,
                unit=term.unit,
                observed_min=low,
                observed_max=high,
                q25=q25,
                q75=q75,
                points=[
                    c.ContinuousProbabilityPoint(
                        value=v, posterior=posterior_summary(predictions[v])
                    )
                    for v in grid
                ],
                difference=posterior_summary(predictions[q75] - predictions[q25])
                if q25 != q75
                else None,
                difference_reason=None
                if q25 != q75
                else "语言等权贡献分布的Q25与Q75相同，未构造人工对比。",
            )
        )
    return c.CategoryProbabilityResult(
        input_id=meta["input_id"],
        result_id=expected_result_id,
        draws=eta.shape[0],
        seed=seed,
        categories=categories,
        differences=differences,
        continuous=continuous,
        provenance=dict(
            sampling=joint["sampling"], contribution_order="frozen_contributions_order",
            quantity_semantics=c.category_quantity_semantics(),
        ),
        limitations=[
            "当前实际语言样本上的条件关联，不是因果效果或世界语言总体预测。",
            "人工设置全部社会类别可能产生稀疏或未观察的组合；未更改默认参照。",
            "区间为逐项95%等尾后验区间，含INLA联合后验近似，不是同时区间。",
            "原对比ESS不适用于这些概率差；连续曲线仅限实际观察范围。",
        ],
    )
