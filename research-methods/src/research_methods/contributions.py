"""Align contributions, distinguish combined exposures from uncertain alternatives."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.special import logsumexp

from .measurement_values import _check_key_collisions, _cluster_key, _native, valid_cluster_label
from .method_references import method_references
from .posterior import (
    bernoulli_log_likelihood,
    bernoulli_probability,
    gaussian_log_likelihood,
    ordinal_log_likelihood,
    ordinal_probabilities,
)
from .sampling import frame_records

Interpretation = Literal["joint_exposure", "exclusive_candidates"]


def _member_key(key):
    """Keep a stable record identity, including a pair of original endpoint keys."""
    if isinstance(key, str) and key.strip():
        return key
    if (
        isinstance(key, tuple | list)
        and key
        and all(isinstance(part, str) and part.strip() for part in key)
    ):
        return tuple(key)
    raise ValueError("Use nonempty string unit keys or tuples of nonempty strings")


def _positions(positions, available):
    """An explicit restriction selects a subset in frame order, without replication."""
    if positions is None:
        return list(available)
    if isinstance(positions, str | bytes) or not isinstance(positions, Iterable):
        raise ValueError("Select distinct positions from the available rows")
    chosen = list(map(_native, positions))
    if (
        any(type(i) is not int for i in chosen)
        or len(set(chosen)) != len(chosen)
        or not set(chosen).issubset(available)
    ):
        raise ValueError("Select distinct positions from the available rows")
    return sorted(chosen)


def allocate_contributions(rows, *, unit, within=(), positions=None):
    """Give each unit one share, independently inside each specified partition.

    Positions address the original frame, even after restriction. Each unit_key
    identifies one original row. Explicit allocation replaces any earlier weight.
    """
    frame = frame_records(rows)
    if not isinstance(within, tuple | list):
        raise ValueError("Pass a sequence of partition columns")
    names = list(within)
    columns = [unit, *names]
    if any(not isinstance(k, str) or not k.strip() for k in columns):
        raise ValueError("Specify nonempty unit and partition columns")
    if len(set(columns)) != len(columns):
        raise ValueError("Specify distinct, nonempty unit and partition columns")
    if "weight" in columns:
        raise ValueError("The output weight cannot identify a unit or partition")
    keys = [_member_key(row["unit_key"]) for row in frame]
    if len(set(keys)) != len(keys):
        raise ValueError("Assign a unique unit_key to each original row")
    selected = _positions(positions, range(len(frame)))
    retained = set(selected)
    members = [dict(frame[i], unit_key=keys[i]) for i in selected]
    # Typed components keep categories such as True and 1 separate even inside tuples.
    axis = Contributions.align(
        (tuple(_cluster_key(row[k]) for k in columns), row["unit_key"]) for row in members
    )
    for member, weight in zip(members, axis.weights, strict=True):
        member["weight"] = float(weight)
    return dict(
        unit=unit,
        within=names,
        rows=selected,
        excluded_rows=[i for i in range(len(frame)) if i not in retained],
        members=members,
        method_references=method_references(
            "within-group-weighting" if names else "unit-weighting"
        ),
    )


def _allocated_rows(allocation, positions):
    """Select without reallocation, retaining the original positions across JSON round trips."""
    inherited = allocation["rows"]
    omitted = allocation["excluded_rows"]
    total = len(inherited) + len(omitted)
    if any(type(i) is not int for i in (*inherited, *omitted)) or set(inherited).union(
        omitted
    ) != set(range(total)):
        raise ValueError("Allocation requires distinct positions covering the original frame")
    records = {
        i: dict(row, unit_key=_member_key(row["unit_key"]))
        for i, row in zip(inherited, allocation["members"], strict=True)
    }
    selected = _positions(positions, records)
    keep = set(selected)
    scope = dict(
        allocation={k: allocation[k] for k in ("unit", "within", "rows")},
        selected_rows=selected,
        excluded_rows={
            "before_allocation": omitted,
            "after_allocation": [i for i in inherited if i not in keep],
        },
    )
    return records, scope


def within_between(values, groups, *, weights=None):
    """Split unit×feature values into within-group deviations and centered group means."""
    data = np.asarray(values, dtype=float)
    groups = tuple(groups)
    if data.ndim not in (1, 2) or len(groups) != len(data) or not len(groups):
        raise ValueError("Use one group per observation")
    if not np.isfinite(data).all() or not all(map(valid_cluster_label, groups)):
        raise ValueError("Supply complete measurements and group membership")
    w = np.ones(len(groups)) if weights is None else np.asarray(weights, dtype=float)
    if w.shape != (len(groups),) or not np.isfinite(w).all() or (w <= 0).any():
        raise ValueError("Each included observation needs one positive finite weight")
    _check_key_collisions(groups, "Group labels")
    origin = data.min(axis=0)
    overall = np.average(data - origin, axis=0, weights=w / w.max())
    members = {}
    for i, key in enumerate(groups):
        members.setdefault(key, []).append(i)
    means = {}
    within, between = np.empty_like(data), np.empty_like(data)
    for key, rows in members.items():
        local = data[rows].min(axis=0)
        shifted = data[rows] - local
        delta = np.average(shifted, axis=0, weights=w[rows] / w[rows].max())
        means[key] = local + delta
        within[rows] = shifted - delta
        between[rows] = (local - origin) + delta - overall
    return dict(within=within, between=between, mean=origin + overall, group_means=means)


@dataclass(frozen=True)
class Contributions:
    """Coordinates on an observation axis. Weights are relative within each unit only."""

    keys: tuple
    units: tuple
    unit_indices: np.ndarray
    weights: np.ndarray

    @classmethod
    def align(cls, keys, *, weights=None):
        """Key pairs are (unit, source). Omit weights to share each unit equally."""
        keys = tuple(tuple(key) for key in keys)
        if any(len(key) != 2 for key in keys):
            raise ValueError("Expected distinct (unit, source) keys")
        _check_key_collisions((key[0] for key in keys), "Unit keys")
        if len(set(keys)) != len(keys):
            raise ValueError("Expected distinct (unit, source) keys")
        units = tuple(sorted({key[0] for key in keys}, key=_cluster_key))
        lookup = {key: i for i, key in enumerate(units)}
        index = np.asarray([lookup[key[0]] for key in keys], dtype=int)
        if weights is None:
            values = np.ones(len(keys))
        else:

            def identity(pair):
                unit, source = pair
                return _cluster_key(unit), _cluster_key(source) if source is not None else None

            by_key = {identity(pair): value for pair, value in weights.items()}
            try:
                values = np.array([by_key[identity(key)] for key in keys], dtype=float)
            except KeyError as error:
                raise ValueError(f"Missing contribution weight for {error.args[0]}") from error
        if values.shape != (len(keys),) or not np.isfinite(values).all() or (values <= 0).any():
            raise ValueError("Keep only positive finite contributions")
        # Rescale before addition so a change in weight units cannot overflow the totals.
        largest = np.zeros(len(units))
        np.maximum.at(largest, index, values)
        values /= largest[index]
        values /= np.bincount(index, values)[index]
        if (values == 0).any():
            raise ValueError("The ratio of contribution weights exceeds numerical precision")
        values.flags.writeable = index.flags.writeable = False
        return cls(keys, units, index, values)

    def project(self, values):
        """Weighted means of source rows. The first axis follows keys, then units."""
        data = np.asarray(values, dtype=float)
        if not data.ndim or data.shape[0] != len(self.keys):
            raise ValueError("Supply one row per contribution")
        result = np.zeros((len(self.units), *data.shape[1:]))
        # Average deviations from the endpoint nearest zero, or from zero if
        # signs vary. A unit with repeated identical contributions stays exact.
        lower, upper = np.full_like(result, np.inf), np.full_like(result, -np.inf)
        np.minimum.at(lower, self.unit_indices, data)
        np.maximum.at(upper, self.unit_indices, data)
        origin = np.clip(0.0, lower, upper)
        np.add.at(
            result,
            self.unit_indices,
            (data - origin[self.unit_indices])
            * self.weights.reshape((-1,) + (1,) * (data.ndim - 1)),
        )
        return result + origin

    def _address(self, eta, interpretation):
        x = np.asarray(eta, dtype=float)
        if x.ndim != 2 or x.shape[1] != len(self.keys) or not np.isfinite(x).all():
            raise ValueError("Use a finite draw-by-contribution matrix")
        if interpretation == "joint_exposure":
            return self.project(x.T).T
        if interpretation == "exclusive_candidates":
            return x
        raise ValueError("Choose joint_exposure or exclusive_candidates")

    def expectations(self, eta, *, interpretation: Interpretation, family, thresholds=None):
        """Mean or category probability per draw and observation, given the sampled parameters."""
        x = self._address(eta, interpretation)
        match family:
            case "bernoulli":
                response = bernoulli_probability(x)
            case "gaussian":
                response = x
            case "ordinal":
                response = ordinal_probabilities(x, thresholds)
            case _:
                raise ValueError("Unknown response family")
        if interpretation == "exclusive_candidates":
            return self.project(response.swapaxes(0, 1)).swapaxes(0, 1)
        return response

    def log_likelihood(self, eta, observed, *, interpretation: Interpretation, family, **options):
        """One density or mass per draw and unit. Exclusive candidates mix likelihoods."""
        x = self._address(eta, interpretation)
        try:
            _check_key_collisions((*self.units, *observed), "Outcome keys")
            y = np.asarray(
                [observed[key] for key in self.units], dtype=object if family == "ordinal" else None
            )
        except KeyError as error:
            raise ValueError(f"No outcome for {error.args[0]}") from error
        if interpretation == "exclusive_candidates":
            y = y[self.unit_indices]
        density = {
            "bernoulli": bernoulli_log_likelihood,
            "gaussian": gaussian_log_likelihood,
            "ordinal": ordinal_log_likelihood,
        }.get(family)
        if density is None:
            raise ValueError("Unknown response family")
        values = density(x, y, **options)
        if interpretation == "joint_exposure":
            return values
        combined = values + np.log(self.weights)
        # Grouped log-sum-exp remains finite even when every candidate is very unlikely.
        order = np.argsort(self.unit_indices, kind="stable")
        groups = np.split(order, np.cumsum(np.bincount(self.unit_indices))[:-1])
        return np.column_stack([logsumexp(combined[:, loc], axis=1) for loc in groups])


@dataclass(frozen=True)
class ScopedObservation:
    """A source observation, not a row created by expanding possible links.

    origin identifies one actual attestation (including source version). scope
    identifies the measured variety, community, occasion or their combination.
    works are shared-source keys, which need not be unique to an observation.
    """

    origin: object
    language: object
    scope: object
    works: tuple = ()

    def __post_init__(self):
        if not all(map(valid_cluster_label, (self.origin, self.language, self.scope))):
            raise ValueError("Identify the original observation, language and measured scope")
        if not isinstance(self.works, tuple) or not all(map(valid_cluster_label, self.works)):
            raise ValueError("Give a tuple of work identities or leave source coverage unknown")


def scoped_components(records, values, *, comparability=None, weights=None):
    """Audit independent attestations before decomposing measured variables by language.

    Supply one (possibly multivariate) numeric row per attested scope. Distinct
    outcomes may be correlated. Shared works are returned, not treated as
    independent replications. Without a comparability argument only audit scope.
    """
    records = tuple(records)
    if not records or not all(isinstance(r, ScopedObservation) for r in records):
        raise ValueError("Supply the scoped source observations")
    for field in ("origin", "language", "scope"):
        _check_key_collisions((getattr(r, field) for r in records), field)
    _check_key_collisions((work for r in records for work in r.works), "Work identities")
    if len({r.origin for r in records}) != len(records):
        raise ValueError("Do not expand the same original observation across social matches")
    if len({(r.language, r.scope) for r in records}) != len(records):
        raise ValueError("Resolve repeated accounts of a scope or identify distinct occasions")
    data = np.asarray(values, dtype=float)
    if data.ndim not in (1, 2) or len(data) != len(records) or not np.isfinite(data).all():
        raise ValueError("Supply a complete numeric row per actual observation")
    sources, groups = {}, {}
    for i, record in enumerate(records):
        groups.setdefault(record.language, []).append(i)
        for work in dict.fromkeys(record.works):
            sources.setdefault(work, []).append(i)
    audit = {
        "origins": tuple(r.origin for r in records),
        "languages": tuple(groups),
        "within_languages": tuple(k for k, rows in groups.items() if len(rows) > 1),
        "shared_work_rows": {k: v for k, v in sources.items() if len(v) > 1},
        "unknown_work_rows": tuple(i for i, r in enumerate(records) if not r.works),
        "components": None,
    }
    if not audit["within_languages"]:
        return dict(audit, status="no_repeated_language")
    if not isinstance(comparability, str) or not comparability.strip():
        return dict(audit, status="comparability_unresolved")
    parts = within_between(data, [r.language for r in records], weights=weights)
    audit.update(
        status="decomposed",
        comparability=comparability,
        components=parts,
        within_variation=np.any(
            [np.ptp(data[rows], axis=0) > 0 for rows in groups.values()], axis=0
        ),
        between_variation=np.ptp(parts["between"], axis=0) > 0,
    )
    return audit
