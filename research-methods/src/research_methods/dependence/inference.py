"""Dependence checks at a fixed estimand. No automatic clustering or model selection."""

from collections.abc import Mapping
from math import isfinite

import numpy as np
from scipy.sparse import csr_matrix

from ..measurement_values import _cluster_key
from ..method_references import method_references


def _membership(labels):
    codes = {}
    if not labels:
        raise ValueError("Give a nonmissing cluster identity for every contribution")
    try:
        group = [codes.setdefault(_cluster_key(label), len(codes)) for label in labels]
    except ValueError as error:
        raise ValueError("Give a nonmissing cluster identity for every contribution") from error
    return csr_matrix(
        (np.ones(len(group)), (group, np.arange(len(group)))), shape=(len(codes), len(group))
    )


class ClusterDesign:
    """Sum scalar influence contributions within one or two crossed partitions.

    Rows stay in original analysis order. Two-way dependence means that two
    observations may be dependent when they share *either* label. The
    intersection is subtracted once. No independence test is implicit here.
    """

    def __init__(self, first, second=None):
        first = tuple(first)
        matrices = [_membership(first)]
        if second is not None:
            second = tuple(second)
            if len(first) != len(second):
                raise ValueError("Both partitions must cover the same contributions")
            matrices.extend(
                (_membership(second), _membership(tuple(zip(first, second, strict=True))))
            )
        self._blocks = tuple(matrices)
        self.size = len(first)
        self.counts = tuple(g.shape[0] for g in self._blocks)
        self.df = min(self.counts) - 1
        self.references = method_references(
            "cluster-variance", *(["multiway-clustering"] if second is not None else [])
        )

    def concentration(self, mass=None):
        """Report shares of nonnegative contribution mass, not information or residual df."""
        w = np.ones(self.size) if mass is None else np.asarray(mass, float)
        if w.shape != (self.size,) or not np.isfinite(w).all() or w.min() < 0 or w.max() <= 0:
            raise ValueError("Use nonnegative finite mass with a positive total")
        w = w / w.max()
        out = []
        for matrix in self._blocks:
            fractions = (matrix @ w) / w.sum()
            out.append(
                dict(
                    groups=len(fractions),
                    positive_groups=int(np.count_nonzero(fractions)),
                    largest_share=float(fractions.max()),
                    squared_shares=float(fractions @ fractions),
                )
            )
        return out

    def variances(self, scores):
        """One column per replicate. Unavailable variances are NaN, never clipped to zero."""
        x = np.asarray(scores, dtype=float)
        if x.ndim != 2 or x.shape[0] != self.size or not np.isfinite(x).all():
            raise ValueError("Supply a finite contribution-by-repetition score matrix")
        if self.df < 1:
            return np.full(x.shape[1], np.nan)
        scale = np.abs(x).max(axis=0)
        z = x / np.where(scale > 0, scale, 1)
        terms = []
        for block in self._blocks:
            n = block.shape[0]
            summed = block @ z
            terms.append(n / (n - 1) * np.sum(summed * summed, axis=0))
        total = terms[0] if len(terms) == 1 else terms[0] + terms[1] - terms[2]
        # Loss of precision may occur within groups, or between the three terms.
        eps = 32 * np.finfo(float).eps
        floor = np.maximum((eps * np.abs(z).sum(axis=0)) ** 2, eps * sum(terms))
        with np.errstate(over="ignore", invalid="ignore"):
            u = total * scale * scale
        return np.where((total > floor) & (u > 0) & np.isfinite(u), u, np.nan)

    def variance(self, scores):
        """Return the variance, working degrees of freedom and any failure reason."""
        (v,) = self.variances(np.asarray(scores, float)[:, None])
        if self.df < 1:
            return None, None, "insufficient_groups"
        if not isfinite(v):
            return None, self.df, "invalid_sampling_variance"
        return float(v), self.df, None


def _aligned(mapping, keys):
    if not isinstance(mapping, Mapping) or set(map(_cluster_key, mapping)) != set(
        map(_cluster_key, keys)
    ):
        raise ValueError("Each relationship needs the same contribution keys as the coefficients")
    return [mapping[k] for k in keys]


def _spatial_form(a, points, scale_km):
    # Haversine distance, evaluated by blocks to avoid retaining an n by n matrix.
    xy = np.asarray(points, float)
    if (
        not isfinite(scale_km)
        or scale_km <= 0
        or xy.shape != (a.size, 2)
        or not np.isfinite(xy).all()
        or (np.abs(xy) > [90, 180]).any()
    ):
        raise ValueError("Use coordinates in degrees and a positive exponential scale in km")
    lat, lon = np.radians(xy.T)
    total = 0.0
    for i in range(0, len(a), 256):
        s = slice(i, i + 256)
        h = np.sin((lat[s, None] - lat) / 2) ** 2 + (
            np.cos(lat[s, None]) * np.cos(lat) * np.sin((lon[s, None] - lon) / 2) ** 2
        )
        d = 2 * 6371.0088 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
        total += float(a[s] @ (np.exp(-d / scale_km) @ a))
    return total


def _phylogenetic_form(a, keys, ordered_keys, basis):
    order = list(ordered_keys)
    if (
        len(order) != len(keys)
        or set(map(_cluster_key, order)) != set(map(_cluster_key, keys))
        or basis["shape"][0] != len(order)
    ):
        raise ValueError("Identify each row of the phylogeny basis exactly once")
    i, j, x = zip(*basis["entries"], strict=True)
    if not np.isfinite(x).all():
        raise ValueError("Use finite branch loadings")
    b = csr_matrix((x, (i, j)), shape=basis["shape"])
    if not np.allclose(b.multiply(b).sum(axis=1), 1, rtol=1e-10, atol=1e-12):
        raise ValueError("Each branch row needs unit marginal variance")
    weights = dict(zip(keys, a, strict=True))
    projected = b.T @ np.array([weights[k] for k in order])
    return float(projected @ projected)


def variance_projection(coefficients, *, independent=0, grouped=None, phylogeny=None, spatial=None):
    """Propagate stated additive variance components through a fixed linear statistic.

    coefficients maps stable member keys to signed coefficients. grouped maps
    a term name to (variance, labels_by_key). phylogeny is (variance, basis_row_keys,
    normalized_branch_basis). spatial is (variance, exponential_scale_km,
    latitude_longitude_by_key). All variances concern outcomes on this scale.
    No variance component is estimated from the observations.
    """
    keys = list(coefficients)
    a = np.asarray(_aligned(coefficients, keys), float)
    if a.shape != (len(keys),) or not np.isfinite(a).all() or not np.any(a):
        raise ValueError("Use finite coefficients with at least one nonzero term")
    refs = []
    scale = float(a @ a)
    terms = {}

    def add(name, variance, form):
        if not isinstance(name, str) or not name.strip() or name in terms:
            raise ValueError("Give each source of covariance a distinct name")
        if not isfinite(variance) or variance < 0 or not isfinite(form) or form < -1e-12 * scale:
            raise ValueError("Expected finite nonnegative marginal and projected variances")
        terms[name] = {"marginal": float(variance), "projected": float(variance * max(form, 0))}

    add("independent", independent, scale)
    for name, (variance, labels) in (grouped or {}).items():
        projected = _membership(_aligned(labels, keys)) @ a
        add(name, variance, float(projected @ projected))
    if phylogeny is not None:
        variance, order, basis = phylogeny
        add("phylogeny", variance, _phylogenetic_form(a, keys, order, basis))
        refs.append("phylogenetic-bm")
    if spatial is not None:
        variance, scale_km, points = spatial
        add("spatial", variance, _spatial_form(a, _aligned(points, keys), scale_km))
        refs.append("spherical-exponential")
    total = sum(item["projected"] for item in terms.values())
    diagonal = scale * sum(item["marginal"] for item in terms.values())
    if not isfinite(total) or not isfinite(diagonal) or diagonal <= 0:
        raise ValueError("The proposed marginal variance must be positive and representable")
    return dict(
        variance=total,
        diagonal_only=diagonal,
        ratio=total / diagonal,
        terms=terms,
        method_references=method_references(*refs),
        interpretation="sensitivity_under_supplied_covariance",
    )
