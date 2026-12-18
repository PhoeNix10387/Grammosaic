"""Explicit training, saved scores and paired summaries for one predictive question."""

import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from statistics import variance


@dataclass(frozen=True)
class PredictionTask:
    """The target of a log score, independently of estimation algorithm or model."""

    outcome: str
    scale: str
    observation_unit: str
    holdout: str
    population: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in asdict(self).values()):
            raise ValueError("Name the outcome, scale, unit, holdout and target population")


@dataclass(frozen=True)
class Scores:
    """One score per held-out unit with its realized response and assigned fold."""

    task: PredictionTask
    points: list[dict]
    method: str

    @classmethod
    def from_loo(cls, result, *, task, key="observation_key"):
        """Adapt a pointwise LOO result. Preserve missing and high Pareto-k diagnostics."""
        if task.holdout != "leave_one_out":
            raise ValueError("Use leave_one_out with pointwise LOO contributions")
        if result.get("observation_unit", task.observation_unit) != task.observation_unit:
            raise ValueError("Score unit differs from the declared predictive task")
        limit = result.get("pareto_k_threshold")
        if limit is not None and not math.isfinite(limit):
            raise ValueError("A supplied Pareto threshold must be finite")
        points = []
        for item in result["pointwise"]:
            k = item.get("pareto_k")
            if k is None or not math.isfinite(k):
                flag = "diagnostic_unavailable"
                k = None
            elif limit is None:
                flag = "threshold_unspecified"
            elif k >= limit:
                flag = "unstable"
            else:
                flag = "within_threshold"
            points.append(
                dict(
                    key=item[key],
                    y=item["y"],
                    fold=item[key],
                    log_score=item["elpd_loo"],
                    diagnostic=flag,
                    pareto_k=k,
                    threshold=limit,
                    psis_ess=item.get("psis_ess"),
                )
            )
        return cls(task, points, result.get("method", "psis_loo"))

    def index(self):
        by_key = {}
        for record in self.points:
            unit = record["key"]
            if unit is None or unit in by_key or record.get("fold") is None:
                raise ValueError("Supply one scored observation and fold per distinct key")
            if record["y"] is None or not math.isfinite(record["log_score"]):
                raise ValueError("A log score needs the observed outcome and a finite value")
            by_key[unit] = record
        if not by_key:
            raise ValueError("Supply scored observations")
        return by_key


def refit_folds(features, observed, folds, *, fit, predict, log_score, task):
    """Fit once per actual fold. fit receives keyed training X/y; predict sees test X only.

    Keep supervised data preparation inside fit. The two callbacks own any handling
    of unseen groups. The score supplied here is marginal per observation.
    """
    keys = list(features)
    if set(keys) != set(observed) or set(keys) != set(folds):
        raise ValueError("Use the same evaluation units for predictors, observations and folds")
    held = defaultdict(list)
    for key in keys:
        if folds[key] is None or observed[key] is None:
            raise ValueError("Every scored unit needs a known response and fold")
        held[folds[key]].append(key)
    if len(held) < 2:
        raise ValueError("Training requires at least two nonempty folds")
    if task.holdout == "leave_one_out" and len(held) != len(keys):
        raise ValueError("One observation per held-out fold is required for leave_one_out")
    points = []
    training = []
    for label, test in held.items():
        train = [k for k in keys if folds[k] != label]
        model = fit({k: features[k] for k in train}, {k: observed[k] for k in train})
        forecast = predict(model, {k: features[k] for k in test})
        if forecast.keys() != set(test):
            raise ValueError("Predictions must correspond to the actual held-out observations")
        for k in test:
            score = float(log_score(forecast[k], observed[k]))
            if not math.isfinite(score):
                raise ValueError(f"Non-finite held-out log score for {k!r}")
            points.append(
                dict(
                    key=k,
                    y=observed[k],
                    fold=k if task.holdout == "leave_one_out" else label,
                    log_score=score,
                    diagnostic="refit",
                    prediction=forecast[k],
                )
            )
        training.append(dict(fold=label, training=train, held_out=test))
    return Scores(task, points, "refit"), training


def _limits(point):
    return {k: point[k] for k in ("diagnostic", "pareto_k", "threshold", "psis_ess") if k in point}


def _summary(values):
    n = len(values)
    return dict(
        count=n,
        total=math.fsum(values),
        mean=math.fsum(values) / n,
        paired_se=math.sqrt(n * variance(values)) if n > 1 else None,
    )


def compare_scores(baseline, candidates):
    """Compare all currently available candidates with one identified baseline.

    Incompatible questions remain side by side with no subtraction or ranking.
    An approximate standard error on the sum assumes independent contribution units.
    """
    old = baseline.index()
    compared, side = {}, {}
    for name, candidate in candidates.items():
        new = candidate.index()
        reasons = [
            field
            for field, value in asdict(baseline.task).items()
            if value != getattr(candidate.task, field)
        ]
        if old.keys() != new.keys():
            reasons.append("members")
        else:
            if any(old[k]["y"] != new[k]["y"] for k in old):
                reasons.append("observations")
            if _partition(old) != _partition(new):
                reasons.append("fold_members")
        if reasons:
            side[name] = dict(
                differences=reasons,
                task=asdict(candidate.task),
                count=len(new),
                method=candidate.method,
                total=math.fsum(v["log_score"] for v in new.values()),
            )
            continue
        points = [
            dict(
                key=k,
                y=old[k]["y"],
                fold=old[k]["fold"],
                candidate_fold=new[k]["fold"],
                baseline=old[k]["log_score"],
                candidate=new[k]["log_score"],
                difference=new[k]["log_score"] - old[k]["log_score"],
                baseline_support=_limits(old[k]),
                candidate_support=_limits(new[k]),
            )
            for k in old
        ]
        limits = {}
        for role in ("baseline", "candidate"):
            limits[role] = [
                p["key"]
                for p in points
                if p[role + "_support"].get("diagnostic")
                not in ("refit", "within_threshold", "verified")
            ]
        compared[name] = dict(
            method=candidate.method,
            pointwise=points,
            review=limits,
            **_summary([p["difference"] for p in points]),
        )
    return dict(
        task=asdict(baseline.task),
        baseline_method=baseline.method,
        baseline_total=math.fsum(p["log_score"] for p in old.values()),
        direction="candidate_minus_baseline",
        quantity="sum_log_predictive_density",
        paired_se_assumption="independent_observations",
        comparisons=compared,
        side_by_side=side,
    )


def _partition(index):
    folds = defaultdict(set)
    for unit, point in index.items():
        folds[point["fold"]].add(unit)
    return {frozenset(group) for group in folds.values()}


def regroup_scores(comparison, groups):
    """Reweight a fixed list of contributions, without fitting or changing the holdout."""
    parts = defaultdict(list)
    for point in comparison["pointwise"]:
        label = groups.get(point["key"])
        if label is None:
            raise ValueError(f"Missing group for {point['key']!r}")
        parts[label].append(point)
    results = {
        name: dict(
            members=[p["key"] for p in points], **_summary([p["difference"] for p in points])
        )
        for name, points in parts.items()
    }
    return dict(
        operation="resummarize_existing_scores",
        groups=results,
        equal_unit_mean=comparison["mean"],
        equal_group_mean=math.fsum(v["mean"] for v in results.values()) / len(results),
    )
