"""Frozen within/between controlled predictions from paired full predictors."""

from copy import deepcopy

import numpy as np
from scipy.special import expit

from . import probability_types as c


def definitions(meta):
    d = meta["design"]["family_decomposition"]
    focal = d["focal_variable_id"]
    term = next(t for t in meta["terms"] if t["variable_id"] == focal)
    if d["kind"] != "continuous":
        return [], [
            dict(
                variable_id=focal,
                estimand="composition_transfer",
                reason="类别概率须指定合法且有观察支持的组成转移份额；当前仅提供两层系数／OR对比。",
            )
        ]
    scale = term["resolved_scale"]
    amount, reference = scale["amount"], scale["reference"]
    result, unavailable = [], []
    for level, field in (("within_family", "within_values"), ("between_family", "between_values")):
        observed = np.asarray(d[field], dtype=float)[:, 0]
        values = observed * amount
        if level == "between_family":
            values = values + d["overall_mean"][0] * amount + reference
        if not np.isfinite(values).all() or len(values) != len(d["language_keys"]):
            raise ValueError("Frozen decomposition values differ")
        if np.ptp(values) <= 1e-12:
            unavailable.append(
                dict(
                    variable_id=focal,
                    estimand=level,
                    reason=d[
                        "within_information_reason"
                        if level == "within_family"
                        else "between_information_reason"
                    ]
                    or "当前冻结语言样本没有该层变化，无法构造有观察支持的概率曲线。",
                )
            )
            continue
        low, q25, q75, high = np.quantile(values, [0.05, 0.25, 0.75, 0.95], method="inverted_cdf")
        grid = sorted(set(np.linspace(low, high, 41).tolist() + [float(q25), float(q75)]))
        result.append(
            dict(
                variable_id=focal,
                unit=term["unit"],
                estimand=level,
                observed_min=float(low),
                observed_max=float(high),
                q25=float(q25),
                q75=float(q75),
                fixed_conditions=(
                    "固定各语言冻结语系均值、其他协变量及残余项；仅改变焦点语言组内偏离。"
                    if level == "within_family"
                    else "固定各语言组内偏离、其他协变量及残余项；改变语系均值，不预测未知语系。"
                ),
                reference_language_keys=d["language_keys"],
                support=dict(
                    family_support=d["family_support"],
                    observed_language_values=values.tolist(),
                    curve_quantiles=[0.05, 0.95],
                    reference_policy="all_frozen_languages_equal_weight",
                    observed_min=float(values.min()),
                    observed_max=float(values.max()),
                    joint_support_warning="边际观察范围不保证联合支持；保留全部参照语言，不静默筛选。",
                ),
                grid=grid,
                observed=observed,
            )
        )
    return result, unavailable


def summarize_decomposed(meta, contributions, joint, result_id, seed):
    from .probabilities import posterior_summary, summarize_joint_draws

    d = meta["design"]["family_decomposition"]
    focal = d["focal_variable_id"]
    # Existing non-focal readers retain the complete decomposed predictor as background.
    ordinary = deepcopy(meta)
    ordinary["specification"]["family_decomposition"] = None
    ordinary["terms"] = [t for t in meta["terms"] if t["variable_id"] != focal]
    material = deepcopy(joint)
    excluded = set(d["within_parameters"] + d["between_parameters"])
    focal_coefficients = joint.get(
        "continuous_coefficients" if d["kind"] == "continuous" else "category_coefficients", {}
    )
    for name in excluded:
        values = np.asarray(focal_coefficients.get(name), dtype=float)
        if (
            values.shape != (len(joint["language_linear_predictors"]),)
            or not np.isfinite(values).all()
        ):
            raise ValueError("Joint decomposition coefficient dimensions differ")
    for field in ("continuous_coefficients", "category_coefficients"):
        material[field] = {k: v for k, v in joint.get(field, {}).items() if k not in excluded}
    family = ordinary["specification"].get("family_heterogeneity")
    if family and (family.get("coefficient") or {}).get("focal_variable_id") == focal:
        family["coefficient"] = None
    output = summarize_joint_draws(
        ordinary, contributions, material, expected_result_id=result_id, seed=seed
    )
    if joint["language_keys"] != d["language_keys"]:
        raise ValueError("Frozen decomposition language binding differs")
    curves, unavailable = definitions(meta)
    output.unavailable = unavailable
    eta = np.asarray(joint["language_linear_predictors"], dtype=float)
    for definition in curves:
        level = definition["estimand"]
        name = d["within_parameters" if level == "within_family" else "between_parameters"][0]
        slope = np.asarray(joint["continuous_coefficients"][name], dtype=float)
        if slope.shape != (eta.shape[0],) or not np.isfinite(slope).all():
            raise ValueError("Joint decomposition coefficient dimensions differ")
        effective = slope[:, None]
        config = (meta["specification"].get("family_heterogeneity") or {}).get("coefficient")
        if level == "within_family" and config:
            family_draws = joint.get("family_effects")
            if not family_draws or family_draws["variable_id"] != focal:
                raise ValueError("Joint decomposed family coefficients missing")
            deviation = np.asarray(family_draws["deviations"]["slope"], dtype=float)
            if deviation.shape != eta.shape or not np.isfinite(deviation).all():
                raise ValueError("Joint decomposed family deviations differ")
            effective = effective + deviation
        amount = meta["design"]["family_decomposition"]["resolved_scale"]["amount"]
        offset = (
            0
            if level == "within_family"
            else (d["overall_mean"][0] * amount + d["resolved_scale"]["reference"])
        )
        grid, observed = definition.pop("grid"), definition.pop("observed")
        predictions = {
            v: expit(eta + effective * ((v - offset) / amount - observed)).mean(axis=1)
            for v in grid
        }
        q25, q75 = definition["q25"], definition["q75"]
        output.continuous.append(
            c.ContinuousProbability(
                **definition,
                points=[
                    c.ContinuousProbabilityPoint(
                        value=v, posterior=posterior_summary(predictions[v])
                    )
                    for v in grid
                ],
                difference=posterior_summary(predictions[q75] - predictions[q25])
                if q25 != q75
                else None,
                difference_reason=None if q25 != q75 else "语言等权Q25与Q75相同，未构造人工增量。",
            )
        )
    output.limitations.append(
        "两层概率增量各取自身Q25→Q75；增量不同，不能据概率差大小比较关联强弱。"
    )
    return output


def validate_saved_definitions(meta, value):
    curves, unavailable = definitions(meta)
    actual = [v for v in value.continuous if v.estimand != "overall"]
    if value.unavailable != unavailable or len(actual) != len(curves):
        raise ValueError("Saved decomposition probability definitions differ")
    for curve, expected in zip(actual, curves, strict=True):
        grid = expected.pop("grid")
        expected.pop("observed")
        if (
            any(getattr(curve, k) != v for k, v in expected.items())
            or [p.value for p in curve.points] != grid
        ):
            raise ValueError("Saved decomposition probability definitions differ")
