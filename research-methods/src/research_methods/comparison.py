"""Paired predictive comparisons on explicitly identical observation support."""

import math
from typing import Literal, TypedDict

import numpy as np


class PairedScoreSemantics(TypedDict):
    unit: Literal["log_predictive_density"]
    aggregation: Literal["sum"]
    observation_unit: str
    observations: int
    direction: Literal["new_minus_old"]
    uncertainty: Literal["paired_standard_error_of_sum"]


def same_observations(old, new):
    """Compare caller-resolved observation identities, values and contribution weights.

    Each input is an iterable of explicit JSON-compatible scientific records;
    no language-only collapse or source-name inference is performed.
    """
    import json

    def canonical(rows):
        return sorted(json.dumps(r, sort_keys=True, allow_nan=False) for r in rows)

    return canonical(old) == canonical(new)


def paired_elpd_difference(
    old_points,
    new_points,
    *,
    old_task,
    new_task,
    key="observation_key",
    observation_unit="observation",
):
    """New minus old ELPD and sqrt(n * sample variance of paired differences).

    Supply matching predictive task identities (response scale, unit and holdout).
    The caller determines support and weights when constructing each point.
    This standard error does not adjust for cross-observation dependence, INLA
    approximation or repeated model selection. Parameters have no paired posterior.
    """

    if not old_task or old_task != new_task:
        raise ValueError("Predictive tasks differ or are unspecified")

    def index(points):
        result = {}
        for item in points:
            item = item.model_dump() if hasattr(item, "model_dump") else dict(item)
            identity = item[key]
            if identity in result:
                raise ValueError("LOO requires one contribution per held-out object")
            if not math.isfinite(item["elpd_loo"]):
                raise ValueError("LOO requires finite ELPD")
            result[identity] = item
        return result

    old, new = index(old_points), index(new_points)
    if not old or set(old) != set(new):
        raise ValueError("Saved LOO sample identities differ from verified inputs")
    points = []
    for identity in sorted(old):
        a, b = old[identity], new[identity]
        if a["y"] != b["y"]:
            raise ValueError("Saved LOO outcome identities differ")
        points.append(
            dict(
                **{key: identity},
                y=a["y"],
                elpd_new_minus_old=b["elpd_loo"] - a["elpd_loo"],
                old_pareto_k=a.get("pareto_k"),
                new_pareto_k=b.get("pareto_k"),
            )
        )
    values = [p["elpd_new_minus_old"] for p in points]
    return dict(
        score_semantics=PairedScoreSemantics(
            unit="log_predictive_density",
            aggregation="sum",
            observation_unit=observation_unit,
            observations=len(points),
            direction="new_minus_old",
            uncertainty="paired_standard_error_of_sum",
        ),
        pointwise=points,
        elpd_new_minus_old=math.fsum(values),
        paired_se=float(np.sqrt(len(values) * np.var(values, ddof=1))) if len(values) > 1 else None,
    )
