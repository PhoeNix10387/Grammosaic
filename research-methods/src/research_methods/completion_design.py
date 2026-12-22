"""Observed-pattern conditional designs and support on the original society axis."""

from __future__ import annotations

from collections import defaultdict

import numpy as np
from scipy.linalg import helmert

from .imputation import _kind, in_numeric_hull
from .measurement_values import _category, _finite, _value


def _domain(train, test, numeric):
    if not numeric:
        return True
    point = tuple(test[j] for j in numeric)
    coordinates = [tuple(row[j] for j in numeric) for row in train]
    return in_numeric_hull(coordinates, point)


def _support(train, missing, columns, groups, mode):
    """Exact missingness pattern is required in both designs."""
    categorical = [k for k, v in columns.items() if _kind(v) == "categorical"]
    numeric = [k for k in columns if k not in categorical]

    def pattern(row):
        return tuple(k for k in columns if row[k] is None)

    def key(row):
        return tuple(_category(row[k]) for k in categorical)

    cells = defaultdict(list)
    patterns = defaultdict(list)
    available = {k: {_category(r[k]) for r in train} for k in [*categorical, *groups]}
    for r in train:
        patterns[pattern(r)].append(r)
        cells[pattern(r), key(r)].append(r)
    supported, unsupported, extrapolated = [], {}, {}
    for k, r in missing.items():
        if any(r[col] is None or _category(r[col]) not in available[col] for col in groups):
            unsupported[k] = "no_observed_group"
            continue
        if not (peers := patterns.get(pattern(r))):
            unsupported[k] = "absent_auxiliary_pattern"
            continue
        if any(_category(r[col]) not in available[col] for col in categorical):
            unsupported[k] = "unseen_level"
            continue
        active = [j for j in numeric if r[j] is not None]
        exact = cells.get((pattern(r), key(r)))
        if not exact or not _domain(exact, r, active):
            reason = "unseen_combination" if not exact else "outside_joint_hull"
            if mode == "joint" or any(not _domain(peers, r, [j]) for j in active):
                unsupported[k] = reason
                continue
            extrapolated[k] = reason
        supported.append(k)
    return supported, unsupported, extrapolated


def _block(values, n, kind):
    if kind == "numeric":
        observed = np.array([v for v in values[:n] if v is not None])
        center = float(observed.mean()) if observed.size else 0.0
        scale = float(observed.std()) if observed.size else 0.0
        x = np.array([(v - center) / scale if v is not None and scale else 0.0 for v in values])
        design = [x] if scale else []
        if 0 < len(observed) < n:
            design.append(np.array([float(v is None) for v in values]))
        return design, {"center": center, "scale": scale, "missing": n - len(observed)}, x
    lookup = {label: i for i, label in enumerate(sorted(set(map(_category, values[:n]))))}
    contrast = helmert(len(lookup), full=False).T
    codes = [lookup[_category(v)] for v in values]
    return list(contrast[codes].T), {"levels": [v for _, v in lookup]}, None


def design(frame, predictors, *, groups, squares, interactions, support, prior_sd):
    if support not in ("joint", "marginal"):
        raise ValueError(
            "Use joint categorical profiles with numeric hulls or explicit marginal support"
        )
    predictors = dict(sorted(predictors.items()))
    groups = dict(sorted(groups.items()))
    frame.check_predictors([*predictors, *groups])
    if set(groups) & set(predictors):
        raise ValueError("Enter a grouping variable either as a group or a fixed predictor")
    if (
        any(_kind(predictors[k]) != "numeric" for k in squares if k in predictors)
        or set(squares) - predictors.keys()
    ):
        raise ValueError("Square named numeric predictors")
    if any(
        len(pair) != 2 or len(set(pair)) != 2 or not set(pair) <= predictors.keys()
        for pair in interactions
    ):
        raise ValueError("Use distinct named predictors for interactions")
    if len(set(map(frozenset, interactions))) != len(interactions) or len(set(squares)) != len(
        squares
    ):
        raise ValueError("Each extra term must be distinct")
    data = {
        k: {
            j: _value(frame.row(k)[j], _kind(kind), j)
            for j, kind in (predictors | dict.fromkeys(groups, "categorical")).items()
        }
        for k in frame.values
    }
    train = [data[k] for k in frame.observed]
    if any(any(r[g] is None for g in groups) for r in train):
        raise ValueError("Resolve missing training group labels or omit that grouping term")
    supported, unsupported, extrapolated = _support(
        train, {k: data[k] for k in frame.missing}, predictors, groups, support
    )
    n = len(train)
    rows = train + [data[k] for k in supported]
    features, blocks = [], {}
    meta = dict(
        predictors=predictors,
        groups=groups,
        squares=list(squares),
        interactions=list(interactions),
        prior_sd=prior_sd,
        encoding={},
        support=support,
        extrapolation=extrapolated,
    )
    if not supported:
        return supported, unsupported, meta, None
    for name, kind in predictors.items():
        block, info, x = _block([r[name] for r in rows], n, _kind(kind))
        features.extend(block)
        blocks[name] = block
        meta["encoding"][name] = info
        if name in squares:
            features.append(x**2)
    for a, b in interactions:
        features.extend(x * y for x in blocks[a] for y in blocks[b])
    matrix = [np.ones(len(rows))]
    scales = [prior_sd]
    for col in features:
        if np.ptp(col[:n]):
            matrix.append(col - col[:n].mean())
            scales.append(prior_sd)
    for name, sd in groups.items():
        if _finite(sd, "group prior sd") <= 0:
            raise ValueError("Use positive group prior scales")
        # Proper independent normal offsets. Shared levels borrow the same offset
        # in each realization. No group variance is learned implicitly.
        entries = [_category(r[name]) for r in rows]
        levels = sorted(set(entries[:n]))
        offsets = np.eye(len(levels))[[levels.index(k) for k in entries]].T
        matrix.extend(offsets)
        scales.extend([sd] * len(offsets))
        meta["encoding"][name] = {"offsets": [label for _, label in levels]}
    mat = np.column_stack(matrix)
    if not np.isfinite(mat).all():
        raise ValueError("Re-express predictors on a finite scale")
    meta["columns"] = len(matrix)
    meta["rank"] = int(np.linalg.matrix_rank(mat[:n]))
    return supported, unsupported, meta, (mat[:n], mat[n:], np.array(scales))
