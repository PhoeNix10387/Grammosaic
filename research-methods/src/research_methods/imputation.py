"""Stochastic conditional donor imputation for one eligible target per original unit."""

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from hashlib import sha256
from json import dumps
from math import isfinite
from statistics import mean, median_low, variance
from typing import NamedTuple

import numpy as np
from scipy.optimize import linprog
from scipy.stats import t

from .holdouts import Holdout, split_records
from .missing import pool_scalar_estimates

type Scalar = str | int | float | bool
type Cell = tuple[object, ...]

_KIND = {
    "numeric": "numeric",
    "continuous": "numeric",
    "categorical": "categorical",
    "binary": "categorical",
    "ordinal": "categorical",
}
_GROUPS = {
    "none": (),
    "family": ("family",),
    "area": ("area",),
    "family_area": ("family", "area"),
}
_MIN_DONORS = 2


@dataclass(frozen=True)
class _Unit:
    unit_id: str
    target: Scalar | None
    predictors: tuple[Scalar | None, ...]
    groups: tuple[str | None, ...]
    clusters: tuple[str | None, ...]


@dataclass(frozen=True)
class DonorModel:
    """Observed training units, learned splits and bounded donor cells."""

    target_kind: str
    predictor_kinds: tuple[tuple[str, str], ...]
    donor_group: str
    observed_training_ids: frozenset[str]
    cutoffs: tuple[float | None, ...]
    cells: Mapping[Cell, tuple[_Unit, ...]]
    bounds: Mapping[Cell, tuple[tuple[float, float] | None, ...]]
    numeric_support: Mapping[Cell, tuple[tuple[float, ...], ...]]
    selection: Mapping[str, object]


class _Match(NamedTuple):
    cell: Cell | None
    donors: tuple[_Unit, ...]
    reason: str | None


def _kind(kind):
    if not isinstance(kind, str) or kind not in _KIND:
        raise ValueError("Kinds must be numeric, continuous, categorical, binary or ordinal")
    return _KIND[kind]


def _label(value, name):
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError(f"{name} must be a nonempty string or null")
    return value


def _finite(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite number")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _value(value, kind, name):
    if value is None:
        return None
    if kind == "numeric":
        return _finite(value, name)
    if type(value) not in (str, int, float, bool) or (type(value) is float and not isfinite(value)):
        raise ValueError(f"{name} must be a finite scalar category or null")
    return value


def _category(value):
    return type(value).__name__, value


def _unit(row, target_kind, predictor_kinds, group_fields, cluster_fields=(), *, read_target=True):
    if not isinstance(row, Mapping):
        raise ValueError("Each row must be a mapping")
    unit_id = _label(row.get("unit_id"), "unit_id")
    if unit_id is None:
        raise ValueError("unit_id is required")
    predictors = row.get("predictors", {})
    if not isinstance(predictors, Mapping):
        raise ValueError("predictors must be a mapping")
    return _Unit(
        unit_id,
        _value(row.get("target"), target_kind, "target") if read_target else None,
        tuple(_value(predictors.get(name), kind, name) for name, kind in predictor_kinds),
        tuple(_label(row.get(field), field) for field in group_fields),
        tuple(_label(row.get(field), field) for field in cluster_fields),
    )


def _configuration(rows, target_kind, predictor_kinds, donor_group, variance_cluster="none"):
    kind = _kind(target_kind)
    if not isinstance(predictor_kinds, Mapping):
        raise ValueError("predictor_kinds must be a mapping")
    if any(not isinstance(name, str) or not name.strip() for name in predictor_kinds):
        raise ValueError("Predictor names must be nonempty strings")
    predictors = tuple((name, _kind(value)) for name, value in sorted(predictor_kinds.items()))
    if not isinstance(donor_group, str) or donor_group not in _GROUPS:
        raise ValueError("donor_group must be none, family, area or family_area")
    if not isinstance(variance_cluster, str) or variance_cluster not in _GROUPS:
        raise ValueError("variance_cluster must be none, family, area or family_area")
    units = {}
    for row in rows:
        unit = _unit(row, kind, predictors, _GROUPS[donor_group], _GROUPS[variance_cluster])
        if unit.unit_id in units:
            raise ValueError(f"Duplicate original target unit {unit.unit_id!r}")
        units[unit.unit_id] = unit
    return kind, predictors, tuple(units[key] for key in sorted(units))


def _cell(unit, cutoffs):
    return unit.groups + tuple(
        _category(value) if cutoff is None else value > cutoff
        for value, cutoff in zip(unit.predictors, cutoffs, strict=True)
    )


def _fit(units, kind, predictors, group):
    donors = [
        unit
        for unit in units
        if unit.target is not None and None not in unit.predictors and None not in unit.groups
    ]
    cutoffs = tuple(
        median_low(unit.predictors[index] for unit in donors)
        if kind == "numeric" and donors
        else None
        for index, (_, kind) in enumerate(predictors)
    )
    by_cell = defaultdict(list)
    for unit in donors:
        by_cell[_cell(unit, cutoffs)].append(unit)
    cells = {cell: tuple(members) for cell, members in by_cell.items()}
    bounds = {}
    numeric_support = {}
    for cell, members in cells.items():
        values = zip(*(unit.predictors for unit in members), strict=True)
        bounds[cell] = tuple(
            (min(column), max(column)) if kind == "numeric" else None
            for (_, kind), column in zip(predictors, values, strict=True)
        )
        numeric_support[cell] = tuple(
            dict.fromkeys(
                tuple(
                    value
                    for value, bound in zip(unit.predictors, bounds[cell], strict=True)
                    if bound is not None and bound[0] < bound[1]
                )
                for unit in members
            )
        )
    observed = frozenset(unit.unit_id for unit in units if unit.target is not None)
    return DonorModel(
        kind,
        predictors,
        group,
        observed,
        cutoffs,
        cells,
        bounds,
        numeric_support,
        {},
    )


def fit_donor_model(
    rows,
    *,
    target_kind,
    predictor_kinds,
    donor_group="none",
    selection="prespecified",
    selection_seed=0,
    required_predictors=(),
    selection_design=None,
):
    """Fit support and donor cells using observed training rows only."""
    rows = tuple(rows)
    kind, predictors, units = _configuration(rows, target_kind, predictor_kinds, donor_group)
    model, _ = _select_model(
        units,
        kind,
        predictors,
        donor_group,
        selection,
        selection_seed,
        required_predictors,
        rows,
        selection_design,
    )
    return model


def _joint_overlap(model, cell, predictors):
    varying = [
        (value, low, high)
        for value, bound in zip(predictors, model.bounds[cell], strict=True)
        if bound is not None
        for low, high in [bound]
        if low < high
    ]
    point = tuple(value for value, _, _ in varying)
    donors = model.numeric_support[cell]
    return in_numeric_hull(donors, point, bounds=[(low, high) for _, low, high in varying])


def in_numeric_hull(donors, point, *, bounds=None):
    """Training support for one numeric vector, using the joint convex hull."""
    if not donors:
        return False
    if bounds is None:
        bounds = [(min(column), max(column)) for column in zip(*donors, strict=True)]
    if len(bounds) != len(point) or any(
        not lo <= value <= hi for (lo, hi), value in zip(bounds, point, strict=True)
    ):
        return False
    if len(point) < 2 or point in donors:
        return True
    varying = [(v, lo, hi) for (lo, hi), v in zip(bounds, point, strict=True) if lo < hi]
    if len(varying) < len(point):
        active = [j for j, (lo, hi) in enumerate(bounds) if lo < hi]
        point = tuple(point[j] for j in active)
        donors = [tuple(row[j] for j in active) for row in donors]
        if len(point) < 2:
            return True
    coordinates = np.asarray([*donors, point], dtype=float)
    # Half the range remains representable even across opposite float extremes.
    low = np.asarray([low for _, low, _ in varying]) / 2
    high = np.asarray([high for _, _, high in varying]) / 2
    span = high - low
    # Extremely small ranges can underflow during the half-range transformation.
    if np.any(span == 0):
        return False
    normalized = (coordinates / 2 - low) / span
    equalities = np.vstack([normalized[:-1].T, np.ones(len(donors))])
    goal = np.append(normalized[-1], 1.0)
    result = linprog(
        np.zeros(len(donors)),
        A_eq=equalities,
        b_eq=goal,
        method="highs",
        options={"primal_feasibility_tolerance": 1e-9},
    )
    return bool(result.success)


def _match(model, unit):
    if unit.unit_id in model.observed_training_ids:
        return _Match(None, (), "target_already_in_training")
    if None in unit.groups:
        return _Match(None, (), "missing_donor_group")
    if None in unit.predictors:
        return _Match(None, (), "missing_predictor")
    if not model.cells:
        return _Match(None, (), "no_training_donors")
    cell = _cell(unit, model.cutoffs)
    donors = model.cells.get(cell, ())
    if len(donors) < _MIN_DONORS:
        return _Match(None, (), "insufficient_cell_donors")
    for value, bounds in zip(unit.predictors, model.bounds[cell], strict=True):
        if bounds is not None and not bounds[0] <= value <= bounds[1]:
            return _Match(None, (), "outside_numeric_overlap")
    if not _joint_overlap(model, cell, unit.predictors):
        return _Match(None, (), "outside_joint_numeric_overlap")
    return _Match(cell, donors, None)


def _project(units, indices):
    return tuple(
        replace(unit, predictors=tuple(unit.predictors[index] for index in indices))
        for unit in units
    )


def _ranking_holdout(units, seed):
    blocks = defaultdict(list)
    for unit in units:
        if unit.target is not None and None not in unit.groups:
            blocks[unit.groups].append(unit)
    training = []
    held_out = []
    for members in blocks.values():
        ordered = sorted(
            members,
            key=lambda unit: sha256(dumps((seed, unit.unit_id)).encode()).digest(),
        )
        count = max(1, len(ordered) // 5) if len(ordered) >= 3 else 0
        held_out.extend(ordered[:count])
        training.extend(ordered[count:])
    return training, held_out


def _predictive_loss(model, unit, forecasts):
    match = _match(model, unit)
    if not match.donors:
        return None
    # Scoring reuses a cell's predictive distribution, including across different
    # held-out targets. Support is still checked for every individual recipient.
    if model.target_kind == "numeric":
        if match.cell not in forecasts:
            forecasts[match.cell] = median_low(donor.target for donor in match.donors)
        loss = abs(unit.target - forecasts[match.cell])
        return loss if isfinite(loss) else None
    if match.cell not in forecasts:
        counts = Counter(_category(donor.target) for donor in match.donors)
        probabilities = {key: count / len(match.donors) for key, count in counts.items()}
        forecasts[match.cell] = (probabilities, sum(p * p for p in probabilities.values()))
    probabilities, squared_mass = forecasts[match.cell]
    return max(0.0, 1 + squared_mass - 2 * probabilities.get(_category(unit.target), 0))


def _selection_folds(units, rows, design, seed):
    if design is None:
        return [_ranking_holdout(units, seed)], {}
    spec = Holdout.model_validate(design)
    labelled = [u for u in units if u.target is not None and None not in u.groups]
    original = {r["unit_id"]: r for r in rows}
    data = [original[u.unit_id] for u in labelled]
    split = split_records(data, unit="unit_id", target="target", design=spec, seed=seed)
    folds, diagnostics = [], []
    for part in split.partitions:
        folds.append(
            (
                [labelled[i] for i in part.train],
                [labelled[i] for i in part.test],
            )
        )
        diagnostics.append(
            dict(train=len(part.train), held_out=len(part.test), purged=len(part.purged))
        )
    return folds, dict(
        design=spec.model_dump(),
        folds=diagnostics,
        not_tested=dict(Counter(split.ineligible.values())),
    )


def _rank(folds, predictors, kind, group, locked, audit):
    """Compare loss only on the same baseline-supported labels, within training."""
    baseline_losses = []
    losses = {i: [] for i in range(len(predictors)) if i not in locked}
    for training, held_out in folds:

        def evaluate(columns, training=training, held_out=held_out):
            fitted = _fit(
                _project(training, columns), kind, tuple(predictors[i] for i in columns), group
            )
            forecasts = {}
            return [_predictive_loss(fitted, row, forecasts) for row in _project(held_out, columns)]

        baseline = evaluate(locked)
        eligible = [i for i, loss in enumerate(baseline) if loss is not None]
        baseline_losses.extend(baseline[i] for i in eligible)
        for i, values in losses.items():
            candidate = evaluate(tuple(sorted((*locked, i))))
            values.extend(candidate[j] for j in eligible)
    best = mean(baseline_losses) if baseline_losses else None
    audit.update(
        held_out_count=sum(len(test) for _, test in folds),
        baseline_supported_count=len(baseline_losses),
        baseline_loss=best,
        loss="absolute_error" if kind == "numeric" else "multiclass_brier",
    )
    chosen = locked
    for index, outcomes in losses.items():
        available = [i for i, v in enumerate(outcomes) if v is not None]
        paired = mean(outcomes[i] for i in available) if available else None
        score = paired if len(available) == len(baseline_losses) else None
        audit["candidate_scores"].append(
            dict(
                predictor=predictors[index][0],
                supported_count=len(available),
                loss=score,
                paired_loss=paired,
                paired_baseline=mean(baseline_losses[i] for i in available) if available else None,
            )
        )
        if len(available) >= 2 and score is not None and score < best:
            best = score
            chosen = tuple(sorted((*locked, index)))
    return chosen


def _select_model(
    units, kind, predictors, group, selection, seed, required_predictors, rows, design
):
    if selection not in ("prespecified", "training_ranked"):
        raise ValueError("selection must be prespecified or training_ranked")
    if type(seed) is not int or seed < 0:
        raise ValueError("selection_seed must be a nonnegative integer")
    indices = tuple(range(len(predictors)))
    if isinstance(required_predictors, str) or set(required_predictors) - dict(predictors).keys():
        raise ValueError("Name the required predictors among the nominated columns")
    locked = tuple(i for i, (name, _) in enumerate(predictors) if name in required_predictors)
    audit = {
        "procedure": selection,
        "required_predictors": [predictors[i][0] for i in locked],
        "candidate_scores": [],
        "held_out_count": 0,
        "baseline_supported_count": 0,
        "baseline_loss": None,
        "selection_seed": seed if selection == "training_ranked" else None,
    }
    if selection == "training_ranked":
        folds, details = _selection_folds(units, rows, design, seed)
        audit.update(details)
        indices = _rank(folds, predictors, kind, group, locked, audit)
    elif design is not None:
        raise ValueError("An inner holdout applies only to training_ranked selection")
    selected = tuple(predictors[index] for index in indices)
    audit["selected_predictors"] = [name for name, _ in selected]
    projected = _project(units, indices)
    return replace(_fit(projected, kind, selected, group), selection=audit), projected


def donor_distribution(model, row):
    """Return the MAR posterior predictive donor distribution for one held-out row."""
    unit = _unit(
        row,
        model.target_kind,
        model.predictor_kinds,
        _GROUPS[model.donor_group],
        read_target=False,
    )
    match = _match(model, unit)
    return {
        "status": "supported" if match.donors else "unsupported",
        "reason": match.reason,
        "donors": [
            {"unit_id": unit.unit_id, "value": unit.target, "probability": 1 / len(match.donors)}
            for unit in match.donors
        ],
    }


def _analysis_groups(units):
    """Connected components when two dependence groupings overlap."""
    if any(None in unit.clusters for unit in units):
        return None
    parents = list(range(len(units)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    first = {}
    for index, unit in enumerate(units):
        for label in enumerate(unit.clusters):
            parents[root(index)] = root(first.setdefault(label, index))
    return tuple(root(index) for index in range(len(units)))


def _summarize(values, groups):
    estimate = mean(values) if values else None
    summary = {
        "estimate": estimate,
        "unit_count": len(values),
        "independent_cluster_count": None,
        "within_variance": None,
        "interval": None,
        "uncertainty_status": "no_units",
    }
    if estimate is None:
        return summary
    summary["uncertainty_status"] = "missing_dependence_labels"
    if groups is None:
        return summary
    scores = defaultdict(float)
    for value, group in zip(values, groups, strict=True):
        scores[group] += value / len(values) - estimate / len(values)
    count = len(scores)
    summary.update(independent_cluster_count=count, uncertainty_status="insufficient_clusters")
    if count < 2:
        return summary
    within = count / (count - 1) * sum(score * score for score in scores.values())
    if not isfinite(within):
        summary["uncertainty_status"] = "nonfinite_within_variance"
        return summary
    summary["uncertainty_status"] = "zero_within_variance"
    if within <= 0:
        return summary
    margin = float(t.ppf(0.975, count - 1)) * within**0.5
    summary.update(
        within_variance=within,
        interval=[estimate - margin, estimate + margin],
        uncertainty_status="estimated",
    )
    return summary


def _draw_scenario(
    matches,
    *,
    imputations,
    seed,
    shift,
    log_odds,
    event,
    analysis_id,
):
    name = "mar" if not (shift or log_odds) else "mnar"
    scenario_id = f"{analysis_id}/{name}"
    if shift or log_odds:
        scenario_id += "/" + sha256(dumps([shift, log_odds]).encode()).hexdigest()
    rng = np.random.default_rng(seed)
    datasets = []
    for number in range(1, imputations + 1):
        cell_probabilities = {}
        draws = []
        for unit, match in matches:
            if match.cell not in cell_probabilities:
                weights = rng.dirichlet(np.ones(len(match.donors)))
                if log_odds:
                    event_donor = np.array([_category(d.target) == event for d in match.donors])
                    if event_donor.any() and not event_donor.all():
                        tilt = np.where(event_donor, log_odds, 0)
                        log_weight = np.log(weights) + (tilt - tilt.max())
                        weights = np.exp(log_weight - log_weight.max())
                        weights /= weights.sum()
                cumulative = weights.cumsum()
                cumulative[-1] = 1.0
                cell_probabilities[match.cell] = cumulative
            cumulative = cell_probabilities[match.cell]
            donor = match.donors[np.searchsorted(cumulative, rng.random(), side="right")]
            value = _finite(donor.target + shift, "shifted target") if shift else donor.target
            draws.append({"unit_id": unit.unit_id, "value": value, "donor_unit_id": donor.unit_id})
        datasets.append({"dataset_id": f"{scenario_id}/{number}", "draws": draws})
    return {
        "scenario_id": scenario_id,
        "scenario_kind": name,
        "sensitivity_shift": shift,
        "sensitivity_log_odds": log_odds,
        "datasets": datasets,
    }


def donor_sets(
    rows,
    *,
    target_kind,
    predictor_kinds,
    event=None,
    donor_group="none",
    imputations=30,
    seed=0,
    sensitivity_shift=0.0,
    sensitivity_log_odds=0.0,
    variance_cluster="none",
    selection="prespecified",
    required_predictors=(),
    selection_design=None,
):
    """Draw once per original unit without assuming a downstream analysis."""
    rows = tuple(rows)
    kind, predictors, units = _configuration(
        rows,
        target_kind,
        predictor_kinds,
        donor_group,
        variance_cluster,
    )
    if type(imputations) is not int or imputations < 2:
        raise ValueError("imputations must be an integer of at least two")
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a nonnegative integer")
    shift = _finite(sensitivity_shift, "sensitivity_shift")
    log_odds = _finite(sensitivity_log_odds, "sensitivity_log_odds")
    if kind == "numeric" and (event is not None or log_odds):
        raise ValueError("Numeric target means accept a sensitivity shift")
    if kind != "numeric" and (event is None or shift):
        raise ValueError("Categorical target proportions require a fixed event and accept log odds")
    event_key = None if event is None else _category(_value(event, kind, "event"))
    model, projected = _select_model(
        units,
        kind,
        predictors,
        donor_group,
        selection,
        seed,
        required_predictors,
        rows,
        selection_design,
    )
    observed = [unit for unit in units if unit.target is not None]
    matches = []
    unsupported = []
    for unit in projected:
        if unit.target is not None:
            continue
        match = _match(model, unit)
        if match.donors:
            matches.append((unit, match))
        else:
            unsupported.append({"unit_id": unit.unit_id, "reason": match.reason})
    # A cheaper predictor can win on known labels while discarding a coverage boundary.
    # This audit is computed after selection and never informs the training loss.
    bypassed = {}
    for index, (name, predictor_kind) in enumerate(predictors):
        if name in model.selection["selected_predictors"] or not matches:
            continue
        single = _project(units, (index,))
        single_model = _fit(single, kind, ((name, predictor_kind),), donor_group)
        supported_ids = {unit.unit_id for unit, _ in matches}
        reasons = Counter(
            match.reason
            for entry in single
            if entry.unit_id in supported_ids
            if not (match := _match(single_model, entry)).donors
        )
        if reasons:
            bypassed[name] = dict(reasons)
    event_overlap_ids = None
    if event_key is not None:
        event_overlap_ids = []
        varying_event = {}
        for unit, match in matches:
            if match.cell not in varying_event:
                states = {_category(donor.target) == event_key for donor in match.donors}
                varying_event[match.cell] = len(states) == 2
            if varying_event[match.cell]:
                event_overlap_ids.append(unit.unit_id)
    identity = dumps(
        [
            kind,
            predictors,
            donor_group,
            variance_cluster,
            event,
            seed,
            imputations,
            selection,
            model.selection["required_predictors"],
            model.selection["selected_predictors"],
            [
                (unit.unit_id, unit.target, unit.predictors, unit.groups, unit.clusters)
                for unit in units
            ],
        ],
        ensure_ascii=True,
        allow_nan=False,
    )
    analysis_id = sha256(identity.encode()).hexdigest()
    adjustments = []
    if matches:
        adjustments.append((0, 0))
        if shift or log_odds:
            adjustments.append((shift, log_odds))
    scenarios = [
        _draw_scenario(
            matches,
            imputations=imputations,
            seed=seed,
            shift=adjustment,
            log_odds=tilt,
            event=event_key,
            analysis_id=analysis_id,
        )
        for adjustment, tilt in adjustments
    ]
    return {
        "analysis_id": analysis_id,
        "target_kind": kind,
        "event": event,
        "donor_group": donor_group,
        "variance_cluster": variance_cluster,
        "status": (
            "imputed" if matches else "no_supported_missing" if unsupported else "no_missing"
        ),
        "selection": model.selection,
        "assumptions": {
            "donor_model": "within_cell_bayesian_bootstrap",
            "minimum_cell_donors": _MIN_DONORS,
            "numeric_overlap": "training_only_median_cell_and_convex_hull",
            "ordered_categories": "exact_labels",
            "mar": "exchangeability_of_observed_and_missing_outcomes_within_donor_cell",
        },
        "support": {
            "without_support_on_omitted_predictors": bypassed,
            "observed_unit_ids": [unit.unit_id for unit in observed],
            "supported_missing_unit_ids": [unit.unit_id for unit, _ in matches],
            "unsupported_missing": unsupported,
            "attempted_missing_count": len(matches) + len(unsupported),
            "eligible_unit_count": len(units),
            "supported_unit_count": len(observed) + len(matches),
            "covers_all_eligible_units": not unsupported,
            "same_units_as_complete_case": not matches,
            "missing_with_both_event_states_unit_ids": event_overlap_ids,
        },
        "scenarios": scenarios,
    }


def _summarize_draws(datasets, observed_values, groups, event, estimand):
    for dataset in datasets:
        imputed_values = [draw["value"] for draw in dataset["draws"]]
        if event is not None:
            imputed_values = [int(_category(value) == event) for value in imputed_values]
        summary = _summarize(observed_values + imputed_values, groups)
        dataset.update(summary)
    estimates = [result["estimate"] for result in datasets]
    within = [result["within_variance"] for result in datasets]
    if all(value is not None for value in within):
        pooled = pool_scalar_estimates(
            estimates,
            within,
            estimand=estimand,
            complete_df=datasets[0]["independent_cluster_count"] - 1,
        )
        pooled["uncertainty_status"] = "estimated"
    else:
        pooled = {
            "estimand": estimand,
            "imputations": len(datasets),
            "estimate": mean(estimates) if estimates[0] is not None else None,
            "between_variance": variance(estimates) if estimates[0] is not None else None,
            "within_variance": None,
            "total_variance": None,
            "interval": None,
            "uncertainty_status": "incomplete_within_variance",
        }
    return pooled


def multiple_imputation(
    rows,
    *,
    target_kind,
    predictor_kinds,
    event=None,
    donor_group="none",
    imputations=30,
    seed=0,
    sensitivity_shift=0.0,
    sensitivity_log_odds=0.0,
    variance_cluster="none",
    selection="prespecified",
    required_predictors=(),
    selection_design=None,
):
    """Impute supported missing targets and pool one supported-population scalar."""
    rows = tuple(rows)
    result = donor_sets(
        rows,
        target_kind=target_kind,
        predictor_kinds=predictor_kinds,
        event=event,
        donor_group=donor_group,
        imputations=imputations,
        seed=seed,
        sensitivity_shift=sensitivity_shift,
        sensitivity_log_odds=sensitivity_log_odds,
        variance_cluster=variance_cluster,
        selection=selection,
        required_predictors=required_predictors,
        selection_design=selection_design,
    )
    group = _GROUPS[result["variance_cluster"]]
    units = {r["unit_id"]: _unit(r, result["target_kind"], (), (), group) for r in rows}
    observed = [units[k] for k in result["support"]["observed_unit_ids"]]
    supported = observed + [units[k] for k in result["support"]["supported_missing_unit_ids"]]
    event_key = None if event is None else _category(event)
    observed_values = [
        unit.target if event_key is None else int(_category(unit.target) == event_key)
        for unit in observed
    ]
    groups = _analysis_groups(supported)
    estimand = (
        "Mean of the target among supported original target units"
        if event is None
        else f"Proportion of supported original target units at fixed event {event!r}"
    )
    result["assumptions"].update(
        unit_weighting="equal_original_target_unit",
        analysis_dependence="independent_components_under_selected_variance_cluster",
        supported_population="observed_units_and_supported_missing_units",
    )
    complete_case = result["complete_case"] = _summarize(
        observed_values, _analysis_groups(observed)
    )
    for scenario in result["scenarios"]:
        scenario["pooled"] = _summarize_draws(
            scenario["datasets"], observed_values, groups, event_key, estimand
        )
        estimate = scenario["pooled"]["estimate"]
        scenario["point_difference_from_complete_case"] = (
            estimate - complete_case["estimate"] if estimate is not None else None
        )
    return result
