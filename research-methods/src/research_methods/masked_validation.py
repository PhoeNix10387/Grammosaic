"""Compare train-only predictors on known targets masked at the analysis-unit grain."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from json import dumps
from math import isfinite
from statistics import mean
from typing import Literal

type Scalar = str | int | float | bool
type Kind = Literal["categorical", "numeric"]
type Category = tuple[str, Scalar]

_NEIGHBORS = 5


@dataclass(frozen=True)
class _Unit:
    unit_id: str
    target: Scalar | None
    predictors: tuple[Scalar | None, ...]
    family: str | None
    area: str | None


def _label(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string or null")
    return value


def _value(value: object, kind: Kind, name: str) -> Scalar | None:
    if value is None:
        return None
    if kind == "numeric":
        if type(value) not in (int, float):
            raise ValueError(f"{name} must contain finite numbers or null")
        try:
            number = float(value)
        except OverflowError as exc:
            raise ValueError(f"{name} must contain finite numbers or null") from exc
        if not isfinite(number):
            raise ValueError(f"{name} must contain finite numbers or null")
        return number
    if type(value) not in (str, int, float, bool) or (type(value) is float and not isfinite(value)):
        raise ValueError(f"{name} must contain finite scalar categories or null")
    return value


def _category(value: Scalar) -> Category:
    return type(value).__name__, value


def _unit_signature(unit: _Unit) -> str:
    # JSON preserves category types that normally compare equal in Python.
    return dumps((unit.target, unit.predictors, unit.family, unit.area), ensure_ascii=True)


def _prepare(rows, target_kind, predictors):
    units = {}
    input_count = 0
    for row in rows:
        input_count += 1
        unit_id = _label(row.get("unit_id"), "unit_id")
        if unit_id is None:
            raise ValueError("unit_id is required")
        supplied = row.get("predictors", {})
        if not isinstance(supplied, Mapping):
            raise ValueError("predictors must be a mapping")
        unit = _Unit(
            unit_id,
            _value(row.get("target"), target_kind, "target"),
            tuple(_value(supplied.get(name), kind, name) for name, kind in predictors),
            _label(row.get("family"), "family"),
            _label(row.get("area"), "area"),
        )
        previous = units.get(unit_id)
        if previous is not None and _unit_signature(previous) != _unit_signature(unit):
            raise ValueError(f"Conflicting inputs for target unit {unit_id!r}")
        units[unit_id] = unit
    return [units[key] for key in sorted(units)], input_count


def _split(units, group_key, *, within, seed):
    grouped = defaultdict(list)
    excluded = []
    for unit in units:
        group = getattr(unit, group_key)
        if group is None:
            excluded.append(unit.unit_id)
        else:
            grouped[group].append(unit)
    folds = []
    for group, members in sorted(grouped.items()):
        if not within:
            train = [unit for unit in units if getattr(unit, group_key) not in (None, group)]
            folds.append((group, 1, train, members))
            continue
        ordered = sorted(
            members,
            key=lambda unit: (
                sha256(dumps([seed, group_key, group, unit.unit_id]).encode()).digest(),
                unit.unit_id,
            ),
        )
        for partition in range(min(2, len(ordered))):
            folds.append((group, partition + 1, ordered[1 - partition :: 2], ordered[partition::2]))
    return folds, excluded


def _profiles(train, predictors):
    """Fit comparison ranges and category support using training predictors alone."""
    profiles = []
    for index, (_, kind) in enumerate(predictors):
        values = [unit.predictors[index] for unit in train if unit.predictors[index] is not None]
        if kind == "numeric" and values:
            low, high = min(values), max(values)
            if low < high:
                profiles.append((index, kind, (low, high)))
        if kind == "categorical":
            categories = {_category(value) for value in values}
            if len(categories) > 1:
                profiles.append((index, kind, categories))
    return profiles


def _distance(left, right, profiles):
    distances = []
    for index, kind, profile in profiles:
        a, b = left[index], right[index]
        if a is None or b is None:
            continue
        if kind == "categorical":
            if _category(a) in profile:
                distances.append(float(_category(a) != _category(b)))
        else:
            low, high = profile
            # Scale first only if the training range would overflow.
            divisor = 2 if not isfinite(high - low) else 1
            clipped = min(high, max(low, a))
            distances.append(
                abs(clipped / divisor - b / divisor) / (high / divisor - low / divisor)
            )
    return sum(distances) / len(distances) if distances else None


def _nearest(predictors, train, profiles):
    candidates = [
        (distance, unit.unit_id, unit)
        for unit in train
        if (distance := _distance(predictors, unit.predictors, profiles)) is not None
    ]
    if not candidates:
        return []
    candidates.sort()
    cutoff = candidates[min(_NEIGHBORS, len(candidates)) - 1][0]
    return [(distance, unit) for distance, _, unit in candidates if distance <= cutoff]


def _prediction(training_targets, kind):
    if not training_targets:
        return None
    if kind == "numeric":
        values = sorted(training_targets)
        middle = len(values) // 2
        value = values[middle] if len(values) % 2 else mean(values[middle - 1 : middle + 1])
        return {"value": value}
    counts = Counter(map(_category, training_targets))
    ordered = sorted(counts)
    return {
        "value": max(ordered, key=counts.__getitem__)[1],
        "probabilities": [
            {"category": label[1], "probability": counts[label] / len(training_targets)}
            for label in ordered
        ],
    }


def _fit_neighbors(train, profiles, kind, *, include_neighbors):
    @lru_cache(maxsize=128)
    def predict(profile):
        values = tuple(item[1] if item is not None else None for item in profile)
        neighbors = _nearest(values, train, profiles)
        result = {
            "informative": _prediction([neighbor.target for _, neighbor in neighbors], kind),
            "neighbor_count": len(neighbors),
            "neighbor_distance_cutoff": neighbors[-1][0] if neighbors else None,
        }
        if include_neighbors:
            result["neighbors"] = [
                {"unit_id": neighbor.unit_id, "distance": distance}
                for distance, neighbor in neighbors
            ]
        return result

    return predict


def _case(unit, baseline, forecast, *, has_training):
    if forecast["informative"] is not None:
        reason = None
    elif has_training:
        reason = "no_comparable_predictors"
    else:
        reason = "no_training_targets"
    return {
        "unit_id": unit.unit_id,
        "observed": unit.target,
        "baseline": baseline,
        "unsupported_reason": reason,
        **forecast,
    }


def _metrics(cases, model, kind):
    if not cases:
        return None
    if kind == "numeric":
        errors = [abs(case[model]["value"] - case["observed"]) for case in cases]
        return {"mae": mean(errors) if all(map(isfinite, errors)) else None}
    correct = []
    brier = []
    for case in cases:
        prediction = case[model]
        truth = _category(case["observed"])
        correct.append(_category(prediction["value"]) == truth)
        probabilities = {
            _category(entry["category"]): entry["probability"]
            for entry in prediction["probabilities"]
        }
        probabilities.setdefault(truth, 0.0)
        brier.append(
            sum((prob - (category == truth)) ** 2 for category, prob in probabilities.items())
        )
    return {"accuracy": mean(correct), "brier_score": mean(brier)}


def _summarize(cases, kind):
    with_baseline = [case for case in cases if case["baseline"] is not None]
    paired = [case for case in cases if case["informative"] is not None]
    return {
        "masked_units": len(cases),
        "baseline_scored_units": len(with_baseline),
        "paired_scored_units": len(paired),
        "unsupported_units": len(cases) - len(paired),
        "unsupported_reasons": dict(
            sorted(
                Counter(
                    case["unsupported_reason"]
                    for case in cases
                    if case["unsupported_reason"] is not None
                ).items()
            )
        ),
        "baseline_on_all_supported": _metrics(with_baseline, "baseline", kind),
        "paired_baseline": _metrics(paired, "baseline", kind),
        "paired_informative": _metrics(paired, "informative", kind),
    }


def _evaluate(
    units, predictors, target_kind, group_key, *, within, seed, include_neighbors, endpoints
):
    totals = dict.fromkeys(endpoints, 0)
    without = dict.fromkeys(endpoints, 0)
    partitions, excluded = _split(units, group_key, within=within, seed=seed)
    folds = []
    for group, partition, train, test in partitions:
        baseline = _prediction([unit.target for unit in train], target_kind)
        profiles = _profiles(train, predictors)
        predict = _fit_neighbors(train, profiles, target_kind, include_neighbors=include_neighbors)
        cases = [
            _case(
                unit,
                baseline,
                predict(
                    tuple(
                        _category(value) if value is not None else None for value in unit.predictors
                    )
                ),
                has_training=bool(train),
            )
            for unit in test
        ]
        sharing = {}
        for axis, links in endpoints.items():
            trained = {value for u in train for value in links.get(u.unit_id, ())}
            sharing[axis] = [
                u.unit_id for u in test if trained.intersection(links.get(u.unit_id, ()))
            ]
            totals[axis] += len(sharing[axis])
            without[axis] += sum(not links.get(u.unit_id) for u in test)
        folds.append(
            {
                **({"test_units_sharing_training_endpoint": sharing} if endpoints else {}),
                "group": group,
                "partition": partition,
                "train_unit_count": len(train),
                "test_unit_ids": [unit.unit_id for unit in test],
                "usable_predictors": [predictors[index][0] for index, _, _ in profiles],
                "predictions": cases,
                **_summarize(cases, target_kind),
            }
        )
    summary = _summarize([case for fold in folds for case in fold["predictions"]], target_kind)
    return {
        **(
            {"test_units_sharing_training_endpoint": totals, "test_units_without_endpoint": without}
            if endpoints
            else {}
        ),
        "group_key": group_key,
        "training_membership": "other_partition_same_group" if within else "other_groups",
        "known_target_units": len(units),
        "excluded_unknown_group_unit_ids": excluded,
        "excluded_unknown_group_units": len(excluded),
        "fold_count": len(folds),
        "unsupported_fold_count": sum(fold["paired_scored_units"] == 0 for fold in folds),
        **summary,
        "folds": folds,
    }


def compare_masked_predictions(
    rows: Iterable[Mapping[str, object]],
    *,
    target_kind: Kind,
    predictor_kinds: Mapping[str, Kind],
    seed: int = 0,
    within_group_key: Literal["family", "area"] = "family",
    include_neighbors: bool = True,
    endpoints: Mapping[str, Mapping[str, Sequence[str]]] | None = None,
) -> dict:
    """Mask known targets and compare predictions on the same held-out units.

    Each row supplies unit_id, target, predictors, family and area. An absent or
    null target stays outside training and scoring. See docs/masked-validation.md
    for the model, splits, audit output and interpretation.
    """
    if target_kind not in ("categorical", "numeric"):
        raise ValueError("target_kind must be categorical or numeric")
    if within_group_key not in ("family", "area"):
        raise ValueError("within_group_key must be family or area")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if type(include_neighbors) is not bool:
        raise ValueError("include_neighbors must be a boolean")
    for name, kind in predictor_kinds.items():
        if not isinstance(name, str) or not name.strip() or kind not in ("categorical", "numeric"):
            raise ValueError("predictors require nonempty names and categorical or numeric kinds")
    predictors = sorted(predictor_kinds.items())
    units, input_count = _prepare(rows, target_kind, predictors)
    observed = [unit for unit in units if unit.target is not None]
    return {
        "method": "masked_prediction_comparison_v1",
        "target_kind": target_kind,
        "predictor_kinds": dict(predictors),
        "seed": seed,
        "neighbor_count": _NEIGHBORS,
        "include_neighbors": include_neighbors,
        "neighbor_selection": "distance_at_or_below_cutoff",
        "input_rows": input_count,
        "target_units": len(units),
        "known_target_units": len(observed),
        "missing_target_unit_ids": [unit.unit_id for unit in units if unit.target is None],
        "protocols": {
            "within_group": _evaluate(
                observed,
                predictors,
                target_kind,
                within_group_key,
                within=True,
                seed=seed,
                include_neighbors=include_neighbors,
                endpoints=endpoints or {},
            ),
            "held_out_family": _evaluate(
                observed,
                predictors,
                target_kind,
                "family",
                within=False,
                seed=seed,
                include_neighbors=include_neighbors,
                endpoints=endpoints or {},
            ),
            "held_out_area": _evaluate(
                observed,
                predictors,
                target_kind,
                "area",
                within=False,
                seed=seed,
                include_neighbors=include_neighbors,
                endpoints=endpoints or {},
            ),
        },
    }
