"""Pure PCA/MCA/FAMD encoding, fitting and projection on complete input columns.

These functions access no installed assets or research state. Callers select complete,
unambiguous observations and preserve their object identities and scientific scope.
"""

from math import sqrt

import numpy as np

from .centering import fit_center
from .measurement_values import _identifier


def fit_reduction_values(columns, numeric, *, algorithm, names=None, category_labels=None):
    """Fit ordered columns; return JSON-compatible fixed features, axes and inertia.

    columns maps unique input names to equally sized complete value sequences;
    numeric is a boolean sequence in the same order. Names and category_labels
    optionally provide display labels. Scaling uses population standard deviation.
    """
    ids = list(columns)
    numeric = list(numeric)
    if len(ids) < 2 or len(numeric) != len(ids):
        raise ValueError("Reduction requires at least two columns and their numeric kinds")
    if any(type(v) is not bool for v in numeric):
        raise ValueError("Numeric kinds must be booleans")
    size = len(columns[ids[0]])
    if size < 2 or any(len(columns[i]) != size for i in ids):
        raise ValueError("Reduction requires equal columns of at least two complete values")
    if any(v is None for i in ids for v in columns[i]):
        raise ValueError("Reduction columns must contain complete values")
    if algorithm not in {"pca", "mca", "famd"}:
        raise ValueError("Unknown reduction algorithm")
    if algorithm == "pca" and not all(numeric):
        raise ValueError("PCA requires continuous inputs")
    if algorithm == "mca" and any(numeric):
        raise ValueError("MCA requires categorical inputs")
    if algorithm == "famd" and (all(numeric) or not any(numeric)):
        raise ValueError("FAMD requires continuous and categorical inputs")
    names, category_labels = names or {}, category_labels or {}
    features, specs = [], []
    q = sum(not v for v in numeric)
    for i, continuous in zip(ids, numeric, strict=True):
        values = columns[i]
        if continuous:
            a = np.asarray(values, dtype=float)
            if not np.isfinite(a).all():
                raise ValueError(f"Continuous input {i} is constant or nonfinite in fitting scope")
            fitted = fit_center(a)
            if fitted.sd == 0:
                raise ValueError(f"Continuous input {i} is constant or nonfinite in fitting scope")
            specs.append(
                dict(
                    variable_id=i,
                    category=None,
                    label=names.get(i, i),
                    center=fitted.mean,
                    origin=fitted.origin,
                    offset=fitted.offset,
                    scale=fitted.sd,
                )
            )
            features.append(fitted.center(a) / fitted.sd)
        else:
            codes = list(map(_identifier, values))
            categories = sorted(set(codes))
            if len(categories) < 2:
                raise ValueError(f"Categorical input {i} has fewer than two fitted categories")
            labels = {_identifier(k): str(v) for k, v in category_labels.get(i, {}).items()}
            for category in categories:
                a = np.asarray([v == category for v in codes], dtype=float)
                p = float(a.mean())
                scale = sqrt(p * (q if algorithm == "mca" else 1))
                specs.append(
                    dict(
                        variable_id=i,
                        category=category[1],
                        label=labels.get(category, str(category[1])),
                        center=p,
                        scale=scale,
                    )
                )
                features.append((a - p) / scale)
    matrix = np.column_stack(features)
    _, singular, vt = np.linalg.svd(matrix / sqrt(size), full_matrices=False)
    tolerance = np.finfo(float).eps * max(matrix.shape) * singular[0]
    vt, singular = vt[singular > tolerance], singular[singular > tolerance]
    for axis in vt:
        if axis[np.argmax(np.abs(axis))] < 0:
            axis *= -1
    eigenvalues = singular**2
    total = float(eigenvalues.sum())
    if total <= 0:
        raise ValueError("Reduction has no positive-rank components")
    return {
        "algorithm": algorithm,
        "features": specs,
        "components": vt.tolist(),
        "eigenvalues": eigenvalues.tolist(),
        "total_inertia": total,
        "tied_eigenvalue_axes": [
            [j + 1, j + 2]
            for j in range(len(eigenvalues) - 1)
            if np.isclose(eigenvalues[j], eigenvalues[j + 1], rtol=1e-10, atol=0)
        ],
    }


def project_reduction_values(values, parameters):
    """Project one complete object using the original fitted features and axes.

    values maps fitted input names to values; unseen categories and nonfinite
    projections are undefined and raise ValueError.
    """
    specs = parameters["features"]
    observed, matched = {}, set()
    encoded = []
    for feature in specs:
        identifier = feature["variable_id"]
        value = values[identifier]
        if feature["category"] is None:
            deviation = (float(value) - feature["origin"]) - feature["offset"]
        else:
            observed[identifier] = _identifier(value)
            present = observed[identifier] == _identifier(feature["category"])
            if present:
                matched.add(identifier)
            deviation = float(present) - feature["center"]
        encoded.append(deviation / feature["scale"])
    for identifier in observed:
        if identifier not in matched:
            raise ValueError("unseen_category:" + identifier + ":" + str(values[identifier]))
    with np.errstate(over="ignore", invalid="ignore"):
        projected = np.asarray(encoded) @ np.asarray(parameters["components"]).T
    if not np.isfinite(projected).all():
        raise ValueError("nonfinite_projection")
    return projected.tolist()
