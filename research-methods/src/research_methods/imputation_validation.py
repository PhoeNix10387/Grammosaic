"""Evaluate the empirical predictive distribution of the production donor imputer."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import fsum, isfinite
from statistics import mean

from .holdouts import Holdout, link_membership
from .imputation import (
    _GROUPS,
    _configuration,
    donor_distribution,
    fit_donor_model,
)
from .masked_validation import _split, _Unit
from .measurement_values import Scalar, _category

_PREDICTIVE_COVERAGE = 0.9
_RELIABILITY_BINS = 10


@dataclass(frozen=True)
class _Score:
    covered: bool
    absolute_error: float | None = None
    correct: bool | None = None
    brier: float | None = None
    confidence: float | None = None
    event_probability: float | None = None
    event_observed: bool | None = None


@dataclass(frozen=True)
class _Case:
    baseline: _Score | None
    donor: _Score | None
    unsupported_reason: str | None


def _quantile(ordered, probability):
    cumulative = 0.0
    for value, mass in ordered:
        cumulative += mass
        if cumulative + 1e-12 >= probability:
            return value
    return ordered[-1][0]


def _numeric_forecast(weighted_values):
    ordered = sorted(weighted_values)
    tail = (1 - _PREDICTIVE_COVERAGE) / 2
    point = _quantile(ordered, 0.5)
    low = _quantile(ordered, tail)
    high = _quantile(ordered, 1 - tail)
    return lambda observed: _Score(
        covered=low <= observed <= high,
        absolute_error=abs(observed - point),
    )


def _categorical_forecast(weighted_values, event):
    masses = defaultdict(list)
    for value, mass in weighted_values:
        masses[_category(value)].append(mass)
    probabilities = {category: fsum(values) for category, values in masses.items()}
    ordered = sorted(probabilities, key=lambda category: (-probabilities[category], category))
    mode = ordered[0]
    confidence = min(1.0, probabilities[mode])
    squared_mass = fsum(mass**2 for mass in probabilities.values())
    cutoff = _quantile(
        [(probabilities[category], probabilities[category]) for category in ordered],
        _PREDICTIVE_COVERAGE,
    )
    event_key = _category(event) if event is not None else None

    def score(observed):
        truth = _category(observed)
        probability = probabilities.get(truth, 0.0)
        return _Score(
            covered=probability >= cutoff,
            correct=truth == mode,
            brier=max(0.0, squared_mass + 1 - 2 * probability),
            confidence=confidence,
            event_probability=(
                min(1.0, probabilities.get(event_key, 0.0)) if event_key is not None else None
            ),
            event_observed=truth == event_key if event_key is not None else None,
        )

    return score


def _forecast(weighted_values, kind, event):
    if kind == "numeric":
        return _numeric_forecast(weighted_values)
    return _categorical_forecast(weighted_values, event)


def _reliability(probabilities_and_outcomes):
    grouped = defaultdict(list)
    for probability, outcome in probabilities_and_outcomes:
        index = min(int(probability * _RELIABILITY_BINS), _RELIABILITY_BINS - 1)
        grouped[index].append((probability, outcome))
    return [
        {
            "lower": index / _RELIABILITY_BINS,
            "upper": (index + 1) / _RELIABILITY_BINS,
            "units": len(values),
            "mean_probability": mean(probability for probability, _ in values),
            "observed_frequency": mean(outcome for _, outcome in values),
        }
        for index, values in sorted(grouped.items())
    ]


def _metrics(scores, kind, event):
    if not scores:
        return None
    result = {"units": len(scores), "predictive_coverage": mean(score.covered for score in scores)}
    if kind == "numeric":
        errors = [score.absolute_error for score in scores]
        return {
            **result,
            "mae": mean(errors) if all(map(isfinite, errors)) else None,
        }

    result.update(
        accuracy=mean(score.correct for score in scores),
        brier_score=mean(score.brier for score in scores),
        top_label_reliability=_reliability((score.confidence, score.correct) for score in scores),
    )
    if event is not None:
        result["event_brier_score"] = mean(
            (score.event_probability - score.event_observed) ** 2 for score in scores
        )
        result["event_reliability"] = _reliability(
            (score.event_probability, score.event_observed) for score in scores
        )
    return result


def _summarize(cases, kind, event):
    paired = [case for case in cases if case.donor is not None and case.baseline is not None]
    baseline = [case.baseline for case in cases if case.baseline is not None]
    return {
        "masked_units": len(cases),
        "baseline_scored_units": len(baseline),
        "paired_scored_units": len(paired),
        "unsupported_units": len(cases) - len(paired),
        "unsupported_reasons": dict(
            sorted(
                Counter(
                    case.unsupported_reason for case in cases if case.unsupported_reason is not None
                ).items()
            )
        ),
        "baseline_on_all_supported": _metrics(baseline, kind, event),
        "paired_baseline": _metrics([case.baseline for case in paired], kind, event),
        "paired_donor": _metrics([case.donor for case in paired], kind, event),
    }


def _model_row(unit, predictor_kinds, *, masked=False):
    return {
        "unit_id": unit.unit_id,
        "target": None if masked else unit.target,
        "predictors": dict(zip(predictor_kinds, unit.predictors, strict=True)),
        "family": unit.family,
        "area": unit.area,
    }


def _score_fold(
    train,
    test,
    *,
    target_kind,
    predictor_kinds,
    donor_group,
    event,
    selection,
    selection_seed,
    required_predictors,
    selection_design,
    train_rows,
):
    model = fit_donor_model(
        train_rows,
        target_kind=target_kind,
        predictor_kinds=predictor_kinds,
        donor_group=donor_group,
        selection=selection,
        selection_seed=selection_seed,
        required_predictors=required_predictors,
        selection_design=selection_design,
    )
    kind = model.target_kind
    baseline = (
        _forecast([(unit.target, 1 / len(train)) for unit in train], kind, event) if train else None
    )
    cases = []
    for unit in test:
        distribution = donor_distribution(model, _model_row(unit, predictor_kinds, masked=True))
        donor = None
        if distribution["status"] == "supported":
            forecast = _forecast(
                [(item["value"], item["probability"]) for item in distribution["donors"]],
                kind,
                event,
            )
            donor = forecast(unit.target)
        cases.append(
            _Case(
                baseline=baseline(unit.target) if baseline is not None else None,
                donor=donor,
                unsupported_reason=distribution["reason"],
            )
        )
    return cases, model.selection


def _evaluate(units, group_key, *, within, seed, kind, model_options, rows, links, unresolved):
    partitions, excluded = _split(units, group_key, within=within, seed=seed)
    event = model_options["event"]
    grouped = defaultdict(list)
    folds = []
    for group, partition, train, test in partitions:
        held_links = set().union(*(links[u.unit_id] for u in test))
        purged = [u.unit_id for u in train if not held_links.isdisjoint(links[u.unit_id])]
        if purged:
            blocked = set(purged)
            train = [u for u in train if u.unit_id not in blocked]
        cases, audit = _score_fold(
            train,
            test,
            selection_seed=seed,
            train_rows=[rows[u.unit_id] for u in train],
            **model_options,
        )
        grouped[group].extend(cases)
        folds.append(
            {
                "group": group,
                "partition": partition,
                "train_units": len(train),
                "purged_unit_ids": purged,
                "selected_predictors": audit["selected_predictors"],
                "selection": audit,
                "test_unit_ids": [unit.unit_id for unit in test],
                **_summarize(cases, kind, event),
            }
        )

    return {
        "group_key": group_key,
        "training_membership": "other_partition_same_group" if within else "other_groups",
        "known_target_units": len(units) + len(unresolved),
        "excluded_unknown_link_units": len(unresolved),
        "unknown_links": unresolved,
        "purged_training_appearances": sum(len(f["purged_unit_ids"]) for f in folds),
        "excluded_unknown_group_units": len(excluded),
        "excluded_unknown_group_unit_ids": excluded,
        "fold_count": len(folds),
        "unsupported_fold_count": sum(fold["paired_scored_units"] == 0 for fold in folds),
        **_summarize([case for cases in grouped.values() for case in cases], kind, event),
        "groups": [
            {"group": group, **_summarize(cases, kind, event)} for group, cases in grouped.items()
        ],
        "folds": folds,
    }


def validate_imputation(
    rows: Iterable[Mapping[str, object]],
    *,
    target_kind: str,
    predictor_kinds: Mapping[str, str],
    event: Scalar | None = None,
    donor_group: str = "none",
    seed: int = 0,
    selection: str = "prespecified",
    required_predictors=(),
    purge_links=(),
    selection_design: Holdout | None = None,
) -> dict:
    """Score held-out known targets using training-fold donor distributions."""
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a nonnegative integer")
    rows = tuple(rows)
    kind, predictors, units = _configuration(rows, target_kind, predictor_kinds, "family_area")
    if not isinstance(donor_group, str) or donor_group not in _GROUPS:
        raise ValueError("donor_group must be none, family, area or family_area")
    if selection not in ("prespecified", "training_ranked"):
        raise ValueError("selection must be prespecified or training_ranked")
    if event is not None and (
        kind != "categorical"
        or type(event) not in (bool, int, float, str)
        or (type(event) is float and not isfinite(event))
    ):
        raise ValueError("event must be a finite scalar category for a categorical target")

    fields = list(dict.fromkeys(purge_links))
    if isinstance(purge_links, str) or set(fields) & {
        "target",
        "unit_id",
        "predictors",
        "family",
        "area",
    }:
        raise ValueError("Use separate link fields with lists of identifiers")
    by_id = {r["unit_id"]: r for r in rows}
    links, unresolved = {}, {}
    for u in units:
        if u.target is not None:
            links[u.unit_id], missing = link_membership(by_id[u.unit_id], fields)
            if missing:
                unresolved[u.unit_id] = missing
    if selection_design is not None:
        selection_design = Holdout.model_validate(selection_design)
        if selection != "training_ranked" or set(fields) - set(selection_design.purge_links):
            raise ValueError("Inner selection must be training_ranked and respect all outer links")
    elif selection == "training_ranked" and fields:
        selection_design = Holdout(name="training", purge_links=fields, folds=3)
    observed = [
        _Unit(unit.unit_id, unit.target, unit.predictors, *unit.groups)
        for unit in units
        if unit.target is not None and unit.unit_id not in unresolved
    ]
    options = {
        "target_kind": target_kind,
        "predictor_kinds": {name: predictor_kinds[name] for name, _ in predictors},
        "donor_group": donor_group,
        "event": event,
        "selection": selection,
        "required_predictors": list(required_predictors),
        "selection_design": selection_design,
    }
    return {
        "method": "masked_donor_imputation_validation_v1",
        "target_kind": target_kind,
        "predictor_kinds": options["predictor_kinds"],
        "donor_group": donor_group,
        "selection": selection,
        "required_predictors": options["required_predictors"],
        "purge_links": fields,
        "event": event,
        "seed": seed,
        "nominal_predictive_coverage": _PREDICTIVE_COVERAGE,
        "input_rows": len(units),
        "target_units": len(units),
        "known_target_units": len(links),
        "missing_target_units": len(units) - len(links),
        "protocols": {
            name: _evaluate(
                observed,
                group_key,
                within=within,
                seed=seed,
                kind=kind,
                model_options=options,
                rows=by_id,
                links=links,
                unresolved=unresolved,
            )
            for name, group_key, within in (
                ("within_family", "family", True),
                ("held_out_family", "family", False),
                ("held_out_area", "area", False),
            )
        },
    }
