"""Shared scalar semantics for measurement identities and grouping variables."""

from collections.abc import Hashable
from math import isfinite
from numbers import Real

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
    if isinstance(label, tuple):
        return bool(label) and all(map(valid_cluster_label, label))
    if label is None or not isinstance(label, Hashable) or not str(label).strip():
        return False
    if isinstance(label, Real):
        return isfinite(label)
    # Self-equality is false for NaT and indeterminate for nullable scalars.
    try:
        return bool(label == label)
    except (TypeError, ValueError):
        return False


def _identifier(value):
    """One identity rule for grouping, overlap removal and probability scoring."""
    value = _native(value)
    if type(value) not in (str, int, float, bool) or not _present(value):
        raise ValueError("Use a nonempty scalar identity")
    if type(value) is float and not isfinite(value):
        raise ValueError("Use a finite scalar identity")
    return _category(value)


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
