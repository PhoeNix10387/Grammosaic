"""Check replicated observations against their aligned empirical distribution."""

from collections import defaultdict

import numpy as np

from .measurement_values import _check_key_collisions, _cluster_key
from .posterior import (
    _ordered_levels,
    bernoulli_probability,
    observation_draws,
    ordinal_probabilities,
)
from .predictive import summarize_draws


def inclusion_outcomes(eligible_keys, included_keys):
    """Binary inclusion event on a declared eligible frame. Never infer eligibility."""
    keys = list(eligible_keys)
    _check_key_collisions(keys, "Eligible keys")
    selected = set(map(_cluster_key, included_keys))
    if len(keys) != len(set(keys)) or not keys or not selected.issubset(map(_cluster_key, keys)):
        raise ValueError("Supply distinct eligible units and a subset that participated")
    return {key: int(_cluster_key(key) in selected) for key in keys}


def replicate(eta, *, family, seed, sigma=None, thresholds=None, levels=None):
    """Simulate one conditionally independent outcome per joint draw and unit.

    Any latent dependence must already have been drawn jointly in eta.
    """
    x = np.asarray(eta, dtype=float)
    if x.ndim != 2 or not x.size or not np.isfinite(x).all():
        raise ValueError("Supply a finite joint draw-by-observation matrix")
    rng = np.random.default_rng(seed)
    if family == "bernoulli":
        return rng.binomial(1, bernoulli_probability(x))
    if family == "gaussian":
        sd = np.asarray(sigma, dtype=float)
        if sd.shape not in ((), (len(x),)) or not np.isfinite(sd).all() or (sd <= 0).any():
            raise ValueError("Use a positive fixed or draw-specific residual SD")
        return rng.normal(x, sd.reshape(-1, 1))
    if family == "ordinal":
        p = ordinal_probabilities(x, thresholds)
        levels = _ordered_levels(levels, p.shape[-1])
        rank = np.sum(rng.random(x.shape)[..., None] >= p.cumsum(axis=-1)[..., :-1], axis=-1)
        return np.asarray(levels, dtype=object)[rank]
    raise ValueError("Unrecognized response distribution")


def _distribution(values):
    actual = float(values[0]) if np.isfinite(values[0]) else None
    good = values[1:][np.isfinite(values[1:])]
    return dict(
        observed=actual,
        defined_draws=len(good),
        undefined_draws=len(values) - len(good) - 1,
        distribution=summarize_draws(good, actual) if len(good) else None,
    )


def _spatial(data, keys, locations, neighbors):
    """Directed unit-weight k-nearest neighbors on the sphere; ties follow the key order."""
    _check_key_collisions((*keys, *locations), "Location keys")
    indices = sorted(
        (i for i, k in enumerate(keys) if locations.get(k) is not None),
        key=lambda i: _cluster_key(keys[i]),
    )
    used = [keys[i] for i in indices]
    k = min(neighbors, max(len(indices) - 1, 0))
    excluded = [key for key in keys if locations.get(key) is None]
    result = dict(statistic="Moran_I", keys=used, unlocated=excluded, neighbors=k)
    if not k:
        return result | _distribution(np.full(len(data), np.nan))
    coords = np.asarray([locations[j] for j in used], dtype=float)
    if (
        coords.shape != (len(used), 2)
        or not np.isfinite(coords).all()
        or np.any(np.abs(coords[:, 0]) > 90)
    ):
        raise ValueError("Supply coordinates as latitude and longitude in degrees")
    return result | _moran_distribution(data[:, indices], coords, k)


def _moran_distribution(data, coords, k):
    """Rows start with the observation. Column order resolves equal distances."""
    lat, lon = np.radians(coords).T
    sphere = np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    nearest = []
    for start in range(0, len(coords), 256):
        distance = -(sphere[start : start + 256] @ sphere.T)
        distance[np.arange(len(distance)), np.arange(len(distance)) + start] = np.inf
        nearest.append(np.argsort(distance, axis=1, kind="stable")[:, :k])
    near = np.vstack(nearest)
    # Moran's I is invariant to translation and scale. Remove both before
    # forming products, including for tiny but genuinely varying measurements.
    centered = data - data.min(axis=1, keepdims=True)
    scale = centered.max(axis=1, keepdims=True)
    centered /= np.where(scale > 0, scale, 1)
    centered -= centered.mean(axis=1, keepdims=True)
    variance = (centered**2).sum(axis=1)
    averages = sum(centered[:, near[:, j]] for j in range(k)) / k
    cross = (centered * averages).sum(axis=1)
    scores = np.divide(cross, variance, out=np.full(len(data), np.nan), where=variance > 0)
    return _distribution(scores)


def replication_checks(observed, replicated, keys, *, groups=None, locations=None, neighbors=5):
    """Compare scalar outcomes or event indicators, including inclusion indicators.

    No simulation is implied by stored probabilities. Unclassified units remain
    in the overall comparison, and are listed separately for each breakdown.
    """
    if replicated is None:
        return dict(status="no_replicates", replications=0)
    sample = list(observed)
    values = observation_draws(replicated, keys, sample)
    data = np.vstack([list(observed.values()), values]).astype(float)
    if not sample or not len(values) or not np.isfinite(data).all():
        raise ValueError("Use observed and replicated values on a complete common axis")
    origin = data.min(axis=1)
    shifted = data - origin[:, None]
    result = dict(
        status="checked",
        replications=len(values),
        units=sample,
        overall=_distribution(origin + shifted.mean(axis=1)),
        groups={},
    )
    for dimension, assignment in (groups or {}).items():
        _check_key_collisions((*sample, *assignment), "Group assignment keys")
        _check_key_collisions(
            (assignment[key] for key in sample if assignment.get(key) is not None),
            "Group labels",
        )
        indices = defaultdict(list)
        for i, key in enumerate(sample):
            indices[assignment.get(key)].append(i)
        excluded = [sample[i] for i in indices.pop(None, [])]
        estimates = {}
        means = []
        for group, rows in indices.items():
            members = shifted[:, rows]
            local = members.min(axis=1)
            m = local + (members - local[:, None]).mean(axis=1)
            means.append(m)
            estimates[group] = dict(members=[sample[i] for i in rows], **_distribution(origin + m))
        spread = None
        if len(means) > 1:
            mass = [len(rows) for rows in indices.values()]
            offsets = np.asarray(means) - np.min(means, axis=0)
            center = np.average(offsets, axis=0, weights=mass)
            spread = _distribution(np.average((offsets - center) ** 2, axis=0, weights=mass))
        result["groups"][dimension] = dict(
            unclassified=excluded, levels=estimates, between_group_variance=spread
        )
    if locations is not None:
        if type(neighbors) is not int or neighbors < 1:
            raise ValueError("Specify a positive number of neighbors")
        result["spatial"] = _spatial(data, sample, locations, neighbors)
    return result
