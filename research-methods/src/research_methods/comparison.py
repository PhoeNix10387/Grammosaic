"""Paired predictive comparisons on explicitly identical observation support."""

from collections.abc import Mapping
from typing import Literal, TypedDict

from .evaluation import _equal_units, _loo_points, _score_index, _summary, _support_differences
from .measurement_values import _cluster_key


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
    observation_unit=None,
):
    """New minus old ELPD and sqrt(n * sample variance of paired differences).

    Pass matching PredictionTask(outcome, scale, observation_unit, "leave_one_out",
    population) identities. Each row supplies observation_key (or the column named
    by key), y and elpd_loo, with optional pareto_k. Use one unit-weight row per
    observation. Read elpd_new_minus_old, paired_se and pointwise in the result.
    This standard error does not adjust for cross-observation dependence, INLA
    approximation or repeated model selection. Parameters have no paired posterior.
    """

    if not old_task or old_task != new_task:
        raise ValueError("Predictive tasks differ or are unspecified")
    field = old_task.get if isinstance(old_task, Mapping) else lambda k: getattr(old_task, k, None)
    unit = field("observation_unit")
    if observation_unit is None:
        observation_unit = "observation" if unit is None else unit
    if not isinstance(observation_unit, str) or not observation_unit.strip():
        raise ValueError("Name the observation unit")
    if unit is not None and unit != observation_unit:
        raise ValueError("Score unit differs from the declared predictive task")
    holdout = field("holdout")
    if holdout is not None and holdout != "leave_one_out":
        raise ValueError(
            "One observation held out at a time requires holdout='leave_one_out'. "
            "Use compare_scores with actual folds for grouped predictions."
        )

    def records(points):
        for item, point in _loo_points(points, key):
            yield dict(**point, pareto_k=item.get("pareto_k"))

    old, new = _score_index(records(old_points)), _score_index(records(new_points))
    if not _equal_units(old) or not _equal_units(new):
        raise ValueError("Supply one equally weighted LOO contribution per observation")
    differences = _support_differences(old, new)
    if "members" in differences:
        raise ValueError("Saved LOO sample identities differ from verified inputs")
    if "training_members" in differences:
        raise ValueError("Saved LOO training counts differ")
    if differences:
        raise ValueError("Saved LOO outcome identities differ")
    points = []
    for identity in sorted(old, key=_cluster_key):
        a, b = old[identity], new[identity]
        points.append(
            dict(
                **{key: identity},
                y=a["y"],
                elpd_new_minus_old=b["log_score"] - a["log_score"],
                old_pareto_k=a.get("pareto_k"),
                new_pareto_k=b.get("pareto_k"),
            )
        )
    summary = _summary([p["elpd_new_minus_old"] for p in points])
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
        elpd_new_minus_old=summary["total"],
        paired_se=summary["paired_se"],
    )
