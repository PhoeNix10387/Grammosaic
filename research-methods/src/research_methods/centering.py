"""Population moments on a common origin, reusable on held-out measurements."""

from dataclasses import dataclass
from math import fsum, sqrt

import numpy as np


@dataclass(frozen=True)
class Center:
    origin: float
    offset: float
    sd: float

    @property
    def mean(self):
        return self.origin + self.offset

    def center(self, values):
        # Adding the offset to a large origin first can lose a fractional increment.
        return (np.asarray(values, dtype=float) - self.origin) - self.offset


def fit_center(values, weights=None):
    """Fit one finite column, with optional relative weights and population SD."""
    x = np.asarray(values, dtype=float)
    if x.ndim != 1 or not x.size or not np.isfinite(x).all():
        raise ValueError("Use a nonempty column of finite measurements")
    w = np.ones(len(x)) if weights is None else np.asarray(weights, dtype=float)
    if w.shape != x.shape or not np.isfinite(w).all() or w.min() < 0 or w.max() <= 0:
        raise ValueError("Use nonnegative finite weights with positive total mass")
    if w.min() == 0:
        x, w = x[w > 0], w[w > 0]
    low, high = float(x.min()), float(x.max())
    if low == high:
        return Center(low, 0.0, 0.0)
    # Use the endpoint nearest zero. For mixed signs keep zero as origin so
    # subtraction cannot destroy a small contribution between large opposites.
    origin = min(max(0.0, low), high)
    w = w / w.max()
    total = fsum(w)
    with np.errstate(over="ignore"):
        delta = x - origin
    if not np.isfinite(delta).all():
        raise ValueError("Measurement differences exceed floating-point range")
    try:
        offset = fsum(delta * w) / total
    except OverflowError:
        offset = fsum(delta * (w / total))
    residual = delta - offset
    scale = float(np.max(np.abs(residual)))
    sd = scale * sqrt(fsum(w * (residual / scale) ** 2) / total)
    if not 0 < sd < float("inf"):
        raise ValueError("Measurement SD exceeds floating-point precision")
    return Center(origin, offset, sd)


def center_scale(values, weights=None):
    """Return the population mean, SD and deviations on the fitting rows."""
    fitted = fit_center(values, weights)
    return fitted.mean, fitted.sd, fitted.center(values)
