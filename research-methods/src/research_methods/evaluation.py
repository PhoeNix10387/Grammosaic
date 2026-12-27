"""Explicit training, saved scores and paired summaries for one predictive question."""

import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from statistics import variance

from .measurement_values import _check_key_collisions, _cluster_key, _finite

SCORE_SUPPORT_FIELDS = (
    "diagnostic",
    "pareto_k",
    "threshold",
    "psis_ess",
    "r_eff",
    "training_units",
    "test_units",
    "train_test_overlap",
)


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

    def __post_init__(self):
        self.index()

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
                    key=item.get(key),
                    y=item.get("y"),
                    fold=item.get(key),
                    log_score=item.get("elpd_loo"),
                    diagnostic=flag,
                    pareto_k=k,
                    threshold=limit,
                    psis_ess=item.get("psis_ess"),
                )
            )
            if item.get("r_eff") is not None:
                efficiency = _finite(item["r_eff"], "Relative efficiency")
                if efficiency <= 0:
                    raise ValueError("Relative efficiency must be positive")
                points[-1]["r_eff"] = efficiency
        return cls(task, points, result.get("method", "psis_loo"))

    def index(self):
        # Points can be edited after import. Validate again before every comparison.
        return _score_index(self.points)


def _scored_fold(key, y, fold):
    try:
        _cluster_key(y)
    except ValueError as exc:
        raise ValueError(f"Scored unit {key!r} needs a known response") from exc
    try:
        return _cluster_key(fold)
    except ValueError as exc:
        raise ValueError(f"Scored unit {key!r} needs a known fold") from exc


def _score_index(points):
    by_key = {}
    for record in points:
        unit = record.get("key")
        _cluster_key(unit)
        _scored_fold(unit, record.get("y"), record.get("fold"))
        if unit in by_key:
            raise ValueError("Supply one contribution per distinct key")
        score = _finite(record.get("log_score"), "Log scores")
        by_key[unit] = dict(record, log_score=score)
    if not by_key:
        raise ValueError("Supply scored observations")
    return by_key


def _axis(keys):
    identities = set(map(_cluster_key, keys))
    if len(identities) != len(keys):
        raise ValueError("Supply one observation per distinct key")
    return identities


def refit_folds(features, observed, folds, *, fit, predict, log_score, task):
    """Fit once per actual fold. fit receives keyed training X/y; predict sees test X only.

    Keep supervised data preparation inside fit. The two callbacks own any handling
    of unseen groups. The score supplied here is marginal per observation.
    """
    keys = list(features.keys())
    units = _axis(keys)
    if units != _axis(observed.keys()) or units != _axis(folds.keys()):
        raise ValueError("Use the same evaluation units for predictors, observations and folds")
    held = defaultdict(list)
    outcomes = {}
    labels = {}
    for key in keys:
        outcomes[key] = observed[key]
        label = folds[key]
        identity = _scored_fold(key, outcomes[key], label)
        held[identity].append(key)
        labels[identity] = label
    if len(held) < 2:
        raise ValueError("Training requires at least two nonempty folds")
    if task.holdout == "leave_one_out" and len(held) != len(keys):
        raise ValueError("One observation per held-out fold is required for leave_one_out")
    if Counter(k for group in held.values() for k in group) != dict.fromkeys(keys, 1):
        raise ValueError("Each scored unit must be held out exactly once")
    points = []
    training = []
    for identity, test in held.items():
        label = labels[identity]
        withheld = set(test)
        train = [k for k in keys if k not in withheld]
        overlap = len(withheld.intersection(train))
        if overlap or len(train) + len(withheld) != len(keys):
            raise ValueError("The training and test units must partition the sample")
        model = fit({k: features[k] for k in train}, {k: outcomes[k] for k in train})
        forecast = predict(model, {k: features[k] for k in test})
        if _axis(forecast.keys()) != _axis(test):
            raise ValueError("Predictions must correspond to the actual held-out observations")
        for k in test:
            score = _finite(log_score(forecast[k], outcomes[k]), f"Log score for {k!r}")
            points.append(
                dict(
                    key=k,
                    y=outcomes[k],
                    fold=label,
                    log_score=score,
                    diagnostic="refit",
                    training_units=len(train),
                    test_units=len(withheld),
                    train_test_overlap=overlap,
                    prediction=forecast[k],
                )
            )
        training.append(dict(fold=label, training=train, held_out=test))
    return Scores(task, points, "refit"), training


def _limits(point):
    return {k: point[k] for k in SCORE_SUPPORT_FIELDS if k in point}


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
        reasons.extend(_support_differences(old, new))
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
        folds[_cluster_key(point["fold"])].add(unit)
    return {frozenset(group) for group in folds.values()}


def _support_differences(old, new):
    if _axis(old) != _axis(new):
        return ["members"]
    reasons = []
    if any(_cluster_key(old[k]["y"]) != _cluster_key(new[k]["y"]) for k in old):
        reasons.append("observations")
    if _partition(old) != _partition(new):
        reasons.append("fold_members")
    return reasons


def regroup_scores(comparison, groups):
    """Reweight a fixed list of contributions, without fitting or changing the holdout."""
    by_unit = {_cluster_key(k): label for k, label in groups.items()}
    labels = []
    for point in comparison["pointwise"]:
        label = by_unit.get(_cluster_key(point["key"]))
        if label is None:
            raise ValueError(f"Missing group for {point['key']!r}")
        labels.append(label)
    _check_key_collisions(labels, "Group names")
    parts = defaultdict(list)
    for label, point in zip(labels, comparison["pointwise"], strict=True):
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
