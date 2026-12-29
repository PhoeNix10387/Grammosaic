"""Explicit training, saved scores and paired summaries for one predictive question."""

import math
from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict, dataclass
from statistics import variance

from .holdouts import Splits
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
    "purged_units",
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


def _loo_points(items, key):
    """Read pointwise LOO without replacing declared test groups by singleton folds."""
    seen_folds = set()
    for item in items:
        item = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        if item.get("test_units", 1) != 1 or item.get("purged_units", 0) != 0:
            raise ValueError("Grouped or purged predictions require their actual training folds")
        if "fold" in item:
            identity = _cluster_key(item["fold"])
            if identity in seen_folds:
                raise ValueError("A shared test fold requires grouped prediction scores")
            seen_folds.add(identity)
        yield item, dict(
            key=item.get(key),
            y=item.get("y"),
            fold=item.get("fold", item.get(key)),
            log_score=item.get("elpd_loo"),
            **{
                field: item[field]
                for field in ("weight", "training_units", "test_units", "train_test_overlap")
                if field in item
            },
        )


@dataclass(frozen=True)
class Scores:
    """One score per held-out unit with its realized response and assigned fold."""

    task: PredictionTask
    points: list[dict]
    method: str
    refit_support: dict | None = None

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
        for item, point in _loo_points(result["pointwise"], key):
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
                    **point,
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
        if not self.points and self.refit_support and self.refit_support["ineligible"]:
            return {}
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
        overlap = record.get("train_test_overlap")
        if overlap is not None and _finite(overlap, "Training/test overlap") != 0:
            raise ValueError("Held-out scores require disjoint training and test units")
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


def _complement_folds(keys, labels_by_unit, observed):
    """A plain mapping asserts that all non-test units can train."""
    held = defaultdict(list)
    labels = {}
    for key in keys:
        label = labels_by_unit[key]
        identity = _scored_fold(key, observed[key], label)
        held[identity].append(key)
        labels[identity] = label
    if len(held) < 2:
        raise ValueError("Training requires at least two nonempty folds")
    for identity, test in held.items():
        withheld = set(test)
        yield dict(
            fold=labels[identity], training=[k for k in keys if k not in withheld], held_out=test
        )


def _bound_folds(splits, observed):
    """Bind positions to the original ids, never to the order of a later mapping."""
    keys = splits.unit_keys
    unavailable = dict(splits.ineligible)
    # Lack of a training peer is local to the unit's test fold. It can train another.
    pool = set(range(len(keys))) - {
        i for i, reason in unavailable.items() if reason != "no_training_peer"
    }
    for i in pool:
        _cluster_key(observed[keys[i]])
    folds, tested, trained = [], set(), set()
    for part in splits.partitions:
        if part.positions(len(keys)) != pool:
            raise ValueError("A split must account for all eligible units in each fold")
        if not part.test or tested.intersection(part.test):
            raise ValueError("Each scored unit must be held out exactly once")
        tested.update(part.test)
        trained.update(part.train)
        if not part.train:
            unavailable.update(dict.fromkeys(part.test, "no_training"))
        folds.append(
            dict(
                fold=part.label,
                training=[keys[i] for i in part.train],
                held_out=[keys[i] for i in part.test],
                purged=[keys[i] for i in part.purged],
                no_training_peer=[keys[i] for i in part.no_training_peer],
                shared={field: [keys[i] for i in ids] for field, ids in part.shared.items()},
                status="scored" if part.train else "no_training",
            )
        )
    if tested != pool - splits.ineligible.keys():
        raise ValueError("Each eligible unit must be held out exactly once")
    for part in splits.skipped:
        folds.append(
            dict(
                fold=part.label,
                training=[],
                held_out=[],
                status="no_training_peer",
                training_candidates=[keys[i] for i in part.train],
                purged=[keys[i] for i in part.purged],
                no_training_peer=[keys[i] for i in part.no_training_peer],
                shared={},
            )
        )
    _axis([f["fold"] for f in folds])
    return dict(
        design=splits.design.model_dump(),
        folds=folds,
        ineligible=[dict(key=keys[i], reason=unavailable[i]) for i in sorted(unavailable)],
        training_only=[
            dict(key=keys[i], y=observed[keys[i]]) for i in sorted(trained & unavailable.keys())
        ],
    )


def refit_folds(features, observed, folds, *, fit, predict, log_score, task):
    """Refit on exact Splits or use fold labels for ordinary complement training.

    Keep supervised preparation inside fit. fit receives keyed training X/y; predict
    sees held-out X only. The supplied score is marginal per observation.
    """
    keys = list(features.keys())
    axis = folds.unit_keys if isinstance(folds, Splits) else folds.keys()
    if not _axis(keys) == _axis(observed.keys()) == _axis(axis):
        raise ValueError("Use the same evaluation units for predictors, observations and folds")
    support = None
    if isinstance(folds, Splits):
        support = _bound_folds(folds, observed)
        training = support["folds"]
    else:
        training = list(_complement_folds(keys, folds, observed))
    if task.holdout == "leave_one_out" and any(
        len(f["held_out"]) != 1 or f.get("purged") or f.get("no_training_peer") for f in training
    ):
        raise ValueError("One observation per held-out fold is required for leave_one_out")
    points = []
    for fold in training:
        train, test = fold["training"], fold["held_out"]
        if not train:
            continue
        model = fit({k: features[k] for k in train}, {k: observed[k] for k in train})
        forecast = predict(model, {k: features[k] for k in test})
        if _axis(forecast.keys()) != _axis(test):
            raise ValueError("Predictions must correspond to the actual held-out observations")
        for k in test:
            score = _finite(log_score(forecast[k], observed[k]), f"Log score for {k!r}")
            points.append(
                dict(
                    key=k,
                    y=observed[k],
                    fold=fold["fold"],
                    log_score=score,
                    diagnostic="refit",
                    training_units=len(train),
                    test_units=len(test),
                    train_test_overlap=0,
                    purged_units=len(fold.get("purged", ())),
                    prediction=forecast[k],
                )
            )
    # Editing the exported fold list must not alter the score basis.
    memberships = deepcopy(training) if support else training
    return Scores(task, points, "refit", support), memberships


def _limits(point):
    return {k: point[k] for k in SCORE_SUPPORT_FIELDS if k in point}


def _summary(values, *, independent=True):
    n = len(values)
    return dict(
        count=n,
        total=math.fsum(values),
        mean=math.fsum(values) / n,
        paired_se=math.sqrt(n * variance(values)) if independent and n > 1 else None,
    )


def _equal_units(scores):
    # This summary is a sum of one contribution per unit. Other weighting
    # schemes require an explicit reaggregation, not an ignored weight column.
    return all(_finite(p.get("weight", 1), "Score weights") == 1 for p in scores.values())


def _total(scores):
    if scores and _equal_units(scores):
        return math.fsum(p["log_score"] for p in scores.values())
    return None


def _training_support(plan):
    """Align by test membership, independent of fold names and input order."""
    return {
        frozenset(_axis(f["held_out"])): frozenset(_axis(f["training"]))
        for f in plan["folds"]
        if f["training"]
    }


def _information(plan):
    design = plan["design"]
    blocks = design["blocks"]
    return (blocks[:1], set(blocks[1:]), set(design["within"]), set(design["purge_links"]))


def _refit_differences(old, new):
    if old is None or new is None:
        return [] if old is new else ["training_unknown"]
    reasons = []
    if _information(old) != _information(new):
        reasons.append("information")
    if _training_support(old) != _training_support(new):
        reasons.append("training_members")
    else:
        # An unscorable unit may still have trained the models in other folds.
        def other_responses(plan):
            return {
                _cluster_key(r["key"]): _cluster_key(r["y"]) for r in plan.get("training_only", ())
            }

        if other_responses(old) != other_responses(new):
            reasons.append("observations")
    return reasons


def compare_scores(baseline, candidates):
    """Compare all currently available candidates with one identified baseline.

    Incompatible questions remain side by side with no subtraction or ranking.
    An approximate standard error on the sum assumes independent contribution units.
    """
    old = baseline.index()
    independent = baseline.task.holdout == "leave_one_out" and len(_partition(old)) == len(old)
    compared, side = {}, {}
    for name, candidate in candidates.items():
        new = candidate.index()
        reasons = [
            field
            for field, value in asdict(baseline.task).items()
            if value != getattr(candidate.task, field)
        ]
        reasons.extend(_support_differences(old, new))
        if not old or not new:
            reasons.append("no_evaluation")
        if not _equal_units(old) or not _equal_units(new):
            reasons.append("weights")
        if not {"members", "fold_members"}.intersection(reasons):
            for diff in _refit_differences(baseline.refit_support, candidate.refit_support):
                if diff not in reasons:
                    reasons.append(diff)
        if reasons:
            side[name] = dict(
                differences=reasons,
                task=asdict(candidate.task),
                count=len(new),
                method=candidate.method,
                total=_total(new),
                refit_support=candidate.refit_support,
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
            refit_support=candidate.refit_support,
            pointwise=points,
            review=limits,
            **_summary([p["difference"] for p in points], independent=independent),
        )
    return dict(
        task=asdict(baseline.task),
        baseline_method=baseline.method,
        baseline_count=len(old),
        baseline_total=_total(old),
        refit_support=baseline.refit_support,
        direction="candidate_minus_baseline",
        quantity="sum_log_predictive_density",
        paired_se_assumption="independent_observations" if independent else None,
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
    elif any(
        field in old[k] and field in new[k] and old[k][field] != new[k][field]
        for k in old
        for field in ("training_units", "purged_units")
    ):
        reasons.append("training_members")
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
            members=[p["key"] for p in points],
            **_summary(
                [p["difference"] for p in points], independent=comparison["paired_se"] is not None
            ),
        )
        for name, points in parts.items()
    }
    return dict(
        operation="resummarize_existing_scores",
        groups=results,
        equal_unit_mean=comparison["mean"],
        equal_group_mean=math.fsum(v["mean"] for v in results.values()) / len(results),
    )
