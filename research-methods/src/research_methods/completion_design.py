"""Training encodings and prediction support on the original society axis."""

from __future__ import annotations

from collections import defaultdict
from math import hypot

import numpy as np
from scipy.linalg import helmert

from .centering import fit_center
from .imputation import _kind, in_numeric_hull
from .measurement_values import _category, _finite, _value


def _domain(train, test, numeric):
    if not numeric:
        return True
    point = tuple(test[j] for j in numeric)
    coordinates = [tuple(row[j] for j in numeric) for row in train]
    return in_numeric_hull(coordinates, point)


def _support(train, missing, columns, groups):
    """Check fixed predictors first, then their support within the joint group."""
    categorical = [k for k, v in columns.items() if _kind(v) == "categorical"]
    numeric = [k for k in columns if k not in categorical]

    def pattern(row):
        return tuple(k for k in columns if row[k] is None)

    def key(row, fields):
        return tuple(_category(row[k]) for k in fields)

    cells, patterns, by_group = defaultdict(list), defaultdict(list), defaultdict(list)
    available = {k: {_category(r[k]) for r in train} for k in [*categorical, *groups]}
    for r in train:
        cell = pattern(r), key(r, categorical)
        patterns[cell[0]].append(r)
        cells[cell].append(r)
        if groups:
            by_group[cell, key(r, groups)].append(r)
    candidates, unsupported, checks = [], {}, {}
    for k, r in missing.items():
        cell = pattern(r), key(r, categorical)
        peers = patterns.get(cell[0])
        exact = cells.get(cell)
        active = [j for j in numeric if r[j] is not None]
        fixed = group = None
        if not peers:
            fixed = "absent_auxiliary_pattern"
        elif any(_category(r[col]) not in available[col] for col in categorical):
            fixed = "unseen_level"
        elif not exact:
            fixed = "unseen_combination"
        elif not _domain(exact, r, active):
            fixed = "outside_joint_hull"
        if any(r[col] is None or _category(r[col]) not in available[col] for col in groups):
            group = "no_observed_group"
        elif groups and fixed is None:
            within = by_group.get((cell, key(r, groups)))
            if not within:
                group = "unseen_group_combination"
            elif not _domain(within, r, active):
                group = "outside_group_hull"
        # Unknown codes, patterns, groups or marginal ranges preclude encoding here.
        checks[k] = dict(
            predictor_issue=fixed, group_issue=group, row_space_residual=None, outside_terms=[]
        )
        if group == "no_observed_group":
            unsupported[k] = group
        elif fixed in ("absent_auxiliary_pattern", "unseen_level") or (
            fixed and any(not _domain(peers, r, [j]) for j in active)
        ):
            unsupported[k] = fixed
        else:
            candidates.append(k)
    return candidates, unsupported, checks


def _block(values, n, kind, name):
    if kind == "numeric":
        observed = [v for v in values[:n] if v is not None]
        center = fit_center(observed or [0.0])
        present = np.array([v is not None for v in values])
        x = np.zeros(len(values))
        if center.sd:
            x[present] = center.center([v for v in values if v is not None]) / center.sd
        design = [(name, x)]
        if 0 < len(observed) < n:
            design.append((f"missing({name})", (~present).astype(float)))
        return design, dict(
            center=center.mean,
            origin=center.origin,
            offset=center.offset,
            scale=center.sd,
            missing=n - len(observed),
        )
    lookup = {label: i for i, label in enumerate(sorted(set(map(_category, values[:n]))))}
    contrast = helmert(len(lookup), full=False).T
    codes = [lookup[_category(v)] for v in values]
    block = [(f"{name}[{i}]", c) for i, c in enumerate(contrast[codes].T, 1)]
    # Keep a zero block until interactions and their omissions have been recorded.
    return block or [(name, np.zeros(len(values)))], {"levels": [v for _, v in lookup]}


def _matrix(rows, n, meta):
    """Build each requested column on the same training and candidate rows."""
    prior_sd = meta["prior_sd"]
    matrix, scales = [np.ones(len(rows))], [prior_sd]
    columns = [dict(label="intercept", kind="intercept", fields=[])]
    blocks = {}

    def add(label, kind, fields, values):
        term = dict(label=label, kind=kind, fields=fields)
        if values.min() == values.max():
            meta["omitted_columns"].append(dict(term, reason="constant_on_train_and_prediction"))
            return
        center = fit_center(values[:n])
        matrix.append(center.center(values))
        columns.append(dict(term, center=center.mean, training_constant=center.sd == 0))
        scales.append(prior_sd)

    for name, kind in meta["predictors"].items():
        block, info = _block([r[name] for r in rows], n, _kind(kind), name)
        blocks[name] = block
        meta["encoding"][name] = info
        for label, col in block:
            add(label, "predictor", [name], col)
        if name in meta["squares"]:
            add(f"{name}²", "square", [name], block[0][1] ** 2)
    for a, b in meta["interactions"]:
        for left, x in blocks[a]:
            for right, y in blocks[b]:
                add(f"{left} × {right}", "interaction", [a, b], x * y)
    for name, sd in meta["groups"].items():
        # Independent offsets are uncentered. Even a single level has a prior.
        entries = [_category(r[name]) for r in rows]
        index = {k: i for i, k in enumerate(sorted(set(entries[:n])))}
        offsets = np.eye(len(index))[[index[k] for k in entries]].T
        matrix.extend(offsets)
        scales.extend([sd] * len(offsets))
        meta["encoding"][name] = {"offsets": [label for _, label in index]}
        columns.extend(
            dict(label=f"{name}[{level!r}]", kind="group", fields=[name]) for _, level in index
        )
    mat = np.column_stack(matrix)
    if not np.isfinite(mat).all():
        raise ValueError("Re-express predictors on a finite scale")
    meta.update(columns=len(columns), design_columns=columns)
    return mat[:n], mat[n:], np.array(scales)


def _check_rows(train, new, candidates, meta, unsupported):
    """Only the component orthogonal to the training rows needs prior extrapolation."""
    _, singular, right = np.linalg.svd(train, full_matrices=False)
    eps = np.finfo(float).eps * max(train.shape)
    tolerance = singular[0] * eps
    basis = right[singular > tolerance]
    relative = 32 * eps
    meta.update(
        rank=len(basis), rank_tolerance=float(tolerance), projection_tolerance=float(relative)
    )
    # Test coordinate vectors by the same residual norm as predictions. Checking
    # only 1 - leverage loses small, meaningful departures through cancellation.
    identified = np.ones(train.shape[1], dtype=bool)
    if len(basis) < train.shape[1]:
        identified[:] = False
        near = np.flatnonzero((basis**2).sum(axis=0) >= 1 - relative)
        deviations = basis[:, near].T @ basis
        deviations[np.arange(len(near)), near] -= 1
        identified[near] = np.linalg.norm(deviations, axis=1) <= relative
    for term, known in zip(meta["design_columns"], identified, strict=True):
        term["identified"] = bool(known)
    residuals = new - (new @ basis.T) @ basis
    zero = (train == 0).all(axis=0)
    residuals[:, zero] = new[:, zero]
    selected = []
    for i, k in enumerate(candidates):
        check = meta["prediction_support"][k]
        issue = check["predictor_issue"] or check["group_issue"]
        residual = residuals[i]
        norm = hypot(*residual)
        check["row_space_residual"] = norm
        cutoff = relative * np.linalg.norm(new[i])
        # A structurally zero training column has no projection uncertainty.
        if norm > cutoff or np.any(residual[zero]):
            component_cutoff = cutoff / np.sqrt(len(residual))
            check["outside_terms"] = [
                dict(column=j, label=term["label"], component=float(residual[j]))
                for j, term in enumerate(meta["design_columns"])
                if abs(residual[j]) > component_cutoff or (zero[j] and residual[j])
            ]
        if issue and meta["support"] == "joint":
            unsupported[k] = issue
        elif check["outside_terms"] and not meta["allow_prior_extrapolation"]:
            unsupported[k] = "outside_training_row_space"
        else:
            selected.append(i)
            if issue or check["outside_terms"]:
                meta["extrapolation"][k] = issue or "outside_training_row_space"
    return selected


def design(
    frame,
    predictors,
    *,
    groups,
    squares,
    interactions,
    support,
    prior_sd,
    allow_prior_extrapolation=False,
):
    if support not in ("joint", "marginal"):
        raise ValueError(
            "Use joint categorical profiles with numeric hulls or explicit marginal support"
        )
    if type(allow_prior_extrapolation) is not bool:
        raise ValueError("State whether to permit prior extrapolation with a boolean")
    predictors = dict(sorted(predictors.items()))
    groups = {k: _finite(v, "group prior sd") for k, v in sorted(groups.items())}
    if any(sd <= 0 for sd in groups.values()):
        raise ValueError("Use positive group prior scales")
    frame.check_predictors([*predictors, *groups])
    if set(groups) & set(predictors):
        raise ValueError("Enter a grouping variable either as a group or a fixed predictor")
    squares = list(squares)
    interactions = [tuple(pair) for pair in interactions]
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
    candidates, unsupported, checks = _support(
        train, {k: data[k] for k in frame.missing}, predictors, groups
    )
    meta = dict(
        predictors=predictors,
        groups=groups,
        squares=squares,
        interactions=interactions,
        prior_sd=prior_sd,
        encoding={},
        support=support,
        allow_prior_extrapolation=allow_prior_extrapolation,
        prediction_support=checks,
        omitted_columns=[],
        extrapolation={},
    )
    if not candidates:
        return [], unsupported, meta, None
    x, new, scales = _matrix(train + [data[k] for k in candidates], len(train), meta)
    indices = _check_rows(x, new, candidates, meta, unsupported)
    return [candidates[i] for i in indices], unsupported, meta, (x, new[indices], scales)
