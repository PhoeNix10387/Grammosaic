"""Audit nominated information without using recipient outcomes to decide support."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from math import isfinite
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .measurement_values import _identifier, _native, _present
from .missing import auxiliary_coverage

type Kind = Literal["numeric", "categorical"]


class Auxiliary(BaseModel):
    """A declared nomination. The study, not a correlation threshold, supplies the rationale."""

    model_config = ConfigDict(extra="forbid")
    kind: Kind
    rationale: str = Field(min_length=1)
    available: Literal["at_prediction", "later", "unknown"]
    relation: Literal[
        "distinct",
        "target_recoding",
        "same_record",
        "derived_from_target",
        "conditioning",
        "near_copy",
        "different_level",
        "unresolved",
    ]
    group: str | None = None
    sources: list[str] = Field(default_factory=list)


def eligible_auxiliaries(nominations: Mapping[str, Auxiliary], target: str):
    """Return explicit limitations. Excluded nominations remain available for audit."""
    dependents = defaultdict(list)
    excluded = {}
    for key, item in nominations.items():
        reasons = []
        for source in item.sources:
            dependents[source].append(key)
        todo = set(item.sources)
        upstream = set()
        while todo:
            source = todo.pop()
            upstream.add(source)
            if source in nominations:
                todo.update(set(nominations[source].sources) - upstream)
        if (
            key == target
            or target in upstream
            or any(
                nominations[s].relation in {"same_record", "derived_from_target", "target_recoding"}
                for s in upstream
                if s in nominations
            )
        ):
            reasons.append("target_lineage")
        elif key in upstream:
            reasons.append("circular_lineage")
        elif any(source not in nominations for source in item.sources):
            reasons.append("unresolved_source")
        if item.available != "at_prediction":
            reasons.append("availability_" + item.available)
        if item.relation != "distinct":
            reasons.append(item.relation)
        if reasons:
            excluded[key] = reasons

    # Propagate all failed checks, including cycles that do not contain the child.
    # A shared, eligible ancestor in a diamond does not create a cycle.
    lineage = {"target_lineage", "circular_lineage", "unresolved_upstream"}
    pending = list(excluded)
    while pending:
        for child in dependents[pending.pop()]:
            if child not in excluded:
                pending.append(child)
            reasons = excluded.setdefault(child, [])
            if lineage.isdisjoint(reasons):
                reasons.insert(0, "unresolved_upstream")
    eligible = {k: item.kind for k, item in nominations.items() if k not in excluded}
    return eligible, excluded


def _numeric(x):
    x = _native(x)
    if isinstance(x, bool) or not isfinite(float(x)):
        raise ValueError("Use finite numeric values")
    return float(x)


def _nearest(columns, observed, recipients):
    # Limit temporary matrices. Leave a known row out of its own comparison.
    if not columns or not len(observed):
        return {}
    matrix = {}
    for block in range(0, len(recipients), 128):
        ids = np.array(recipients[block : block + 128])
        distances = np.zeros((len(ids), len(observed)))
        for vector, scale in columns:
            if scale is None:
                distances += vector[ids, None] != vector[observed]
            else:
                distances += np.abs(vector[ids, None] - vector[observed]) / scale
        distances[ids[:, None] == observed] = np.inf
        for i, value in zip(ids, distances.min(axis=1), strict=True):
            if isfinite(value):
                matrix[int(i)] = float(value / len(columns))
    return matrix


def profile_support(records, *, unit: str, target: str, kinds: Mapping[str, Kind]):
    """Coverage, domain overlap and nearest joint profiles in two disjoint populations.

    Complete profiles use mean range-scaled absolute distance and category mismatch.
    Distances can exceed one outside observed numeric support. A coordinate constant
    in training uses equality or mismatch. No incomplete row is silently dropped.
    """
    rows = list(records)
    ids = [_native(r[unit]) for r in rows]
    if not all(map(_present, ids)) or len(set(map(_identifier, ids))) != len(rows):
        raise ValueError("Compute support once per original target unit")
    known = [i for i, r in enumerate(rows) if _present(r[target])]
    missing = [i for i, r in enumerate(rows) if not _present(r[target])]
    complete = set(range(len(rows))) if kinds else set()
    coordinates = []
    available = {}
    limits = {}
    beyond = defaultdict(list)
    for name, kind in kinds.items():
        if kind not in ("numeric", "categorical") or name == target:
            raise ValueError("Provide numeric or categorical auxiliary measurements")
        cast = _numeric if kind == "numeric" else _identifier
        values = {i: cast(r[name]) for i, r in enumerate(rows) if _present(r[name])}
        complete.intersection_update(values)
        available[name] = set(values)
        training = {values[i] for i in known if i in values}
        if not training:
            for i in values:
                beyond[i].append(name)
            limits[name] = dict(status="no_observed_support")
            continue
        if kind == "numeric":
            lo, hi = min(training), max(training)
            limits[name] = dict(low=lo, high=hi)
            for i, v in values.items():
                if not lo <= v <= hi:
                    beyond[i].append(name)
            scale = hi - lo or None
            vector = np.array([values.get(i, 0) for i in range(len(rows))], dtype=float)
            if scale and not isfinite(scale):
                vector = vector / 2
                scale = hi / 2 - lo / 2
        else:
            limits[name] = dict(levels=len(training))
            for i, v in values.items():
                if v not in training:
                    beyond[i].append(name)
            labels = {v: i for i, v in enumerate(set(values.values()))}
            vector = np.array([labels.get(values.get(i), -1) for i in range(len(rows))])
            scale = None
        coordinates.append((vector, scale))

    original = np.array(sorted(complete.intersection(known)), dtype=int)
    distances = _nearest(coordinates, original, sorted(complete))

    def cohort(indices):
        d = [distances[i] for i in indices if i in distances]
        return dict(
            units=len(indices),
            complete=len(complete.intersection(indices)),
            outside_any=sum(i in beyond for i in indices),
            comparable=len(d),
            exact_joint_match=d.count(0.0),
            median_nearest=float(np.median(d)) if d else None,
            max_nearest=max(d, default=None),
        )

    coverage = auxiliary_coverage(known, missing, available)
    for name, profile in limits.items():
        profile["outside_in_missing"] = sum(name in beyond.get(i, []) for i in missing)
    return dict(
        coverage=coverage,
        domains=limits,
        observed=cohort(known),
        missing=cohort(missing),
        units=[
            dict(
                unit_id=identity,
                complete=i in complete,
                nearest=distances.get(i),
                outside=beyond.get(i, []),
            )
            for i, identity in enumerate(ids)
        ],
    )


def training_similarity(training, *, target, kind: Kind, kinds: Mapping[str, Kind]):
    """Describe reconstructibility within training. This cannot prove semantic dependence."""
    summary = {}
    for key, predictor_kind in kinds.items():
        joint = [
            (r[key], r[target]) for r in training if _present(r[key]) and _present(r[target])
        ]
        info = summary[key] = {"paired": len(joint)}
        if not joint:
            continue
        if predictor_kind == "categorical" and kind == "categorical":
            table = defaultdict(Counter)
            for x, y in joint:
                table[_identifier(x)][_identifier(y)] += 1
            repeated = [c for c in table.values() if c.total() > 1]
            support = sum(c.total() for c in repeated)
            info.update(
                repeated_rows=support,
                minimum_recode_errors=sum(c.total() - max(c.values()) for c in repeated),
                levels=len(table),
                target_levels=len({_identifier(y) for _, y in joint}),
            )
        elif kind == "numeric" and predictor_kind == "numeric" and len(joint) > 1:
            x, y = np.asarray(joint, dtype=float).T
            if np.ptp(x) > 0 and np.ptp(y) > 0:
                info["linear_correlation"] = float(np.corrcoef(x, y)[0, 1])
    return summary
