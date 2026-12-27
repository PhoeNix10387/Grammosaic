"""Shared scalar semantics for measurement identities and grouping variables."""

from math import isfinite

import numpy as np

type Scalar = str | int | float | bool


def _native(value):
    """Unbox scalar data only. An integer code, a float and a boolean stay distinct."""
    if isinstance(value, np.generic) and value.dtype.kind in "biufU":
        return value.item()
    return value


def _present(value):
    return value is not None and not (isinstance(value, str) and not value.strip())


def valid_cluster_label(label):
    """A composite group exists only if every component of its key is known."""
    try:
        _cluster_key(label)
    except ValueError:
        return False
    return True


def _identifier(value):
    """One identity rule for grouping, overlap removal and probability scoring."""
    value = _native(value)
    if type(value) not in (str, int, float, bool) or not _present(value):
        raise ValueError("Use a nonempty scalar identity")
    if type(value) is float and not isfinite(value):
        raise ValueError("Use a finite scalar identity")
    return _category(value)


def _cluster_key(value):
    """Typed identity for an observation, cluster or nonempty tuple of such keys."""
    if isinstance(value, tuple) and value:
        return "tuple", tuple(map(_cluster_key, value))
    return _identifier(value)


def _check_key_collisions(labels, name):
    """Reject typed identities that a public mapping keyed by original values would merge."""
    seen = {}
    for label in labels:
        identity = _cluster_key(label)
        if seen.setdefault(label, identity) != identity:
            raise ValueError(f"{name} contain distinct codes equal as dictionary keys: {label!r}")


def _label(value, name):
    value = _native(value)
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError(f"{name} must be a nonempty string or null")
    return value


def _finite(value, name):
    value = _native(value)
    if type(value) not in (int, float):
        raise ValueError(f"{name} must contain finite numbers")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must contain finite numbers") from exc
    if not isfinite(number):
        raise ValueError(f"{name} must contain finite numbers")
    return number


def _value(value, kind, name):
    value = _native(value)
    if value is None:
        return None
    if kind == "numeric":
        return _finite(value, name)
    if type(value) not in (str, int, float, bool) or (type(value) is float and not isfinite(value)):
        raise ValueError(f"{name} must contain finite scalar categories or null")
    return value


def _category(value):
    value = _native(value)
    return type(value).__name__, value
