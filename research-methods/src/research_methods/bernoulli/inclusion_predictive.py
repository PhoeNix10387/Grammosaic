"""Language-level inclusion predictive summaries from explicit frozen scientific inputs."""

import math
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from ..models.bayesian_regression.terms import ScientificModel
from .predictive import predictive_distribution
from .predictive_types import PredictiveDistribution, ProbabilityHistogram


class InclusionPosterior(ScientificModel):
    mean: float
    median: float
    q025: float
    q975: float

    @model_validator(mode="after")
    def ordered(self):
        if not self.q025 <= self.median <= self.q975:
            raise ValueError("Unordered inclusion posterior quantiles")
        return self


class InclusionPredictiveGroup(ScientificModel):
    dimension: Literal["overall", "y", "family", "language_area"]
    key: str | None
    languages: int = Field(ge=0)
    observed_included: int = Field(ge=0)
    observed_rate: float | None = Field(ge=0, le=1)
    included_count: PredictiveDistribution
    inclusion_rate: InclusionPosterior | None

    @model_validator(mode="after")
    def count_and_rate(self):
        if self.observed_included > self.languages or any(
            not 0 <= value <= self.languages or value != int(value)
            for value in self.included_count.draws
        ):
            raise ValueError("Simulated inclusion counts must use the group's language denominator")
        if self.languages == 0:
            if self.observed_rate is not None or self.inclusion_rate is not None:
                raise ValueError("Empty known groups have zero counts and unknown rates")
        elif self.observed_rate is None or self.inclusion_rate is None:
            raise ValueError("Populated predictive groups require their rate summaries")
        return self


class InclusionPredictiveMember(ScientificModel):
    language_key: str
    language_id: str
    y_code: str
    family_root: str | None
    language_area: str | None
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    observed_included: bool
    probability: InclusionPosterior


class InclusionSpatialCheck(ScientificModel):
    statistic: Literal["Moran_I"] = "Moran_I"
    neighbors: int = Field(ge=0)
    neighbor_rule: Literal["nearest_language_adopted_points_great_circle"] = (
        "nearest_language_adopted_points_great_circle"
    )
    weights: Literal["directed_row_standardized_equal_neighbors"] = (
        "directed_row_standardized_equal_neighbors"
    )
    ties: Literal["sorted_original_language_key"] = "sorted_original_language_key"
    distribution: PredictiveDistribution | None
    defined_draws: int = Field(ge=0)
    undefined_draws: int = Field(ge=0)
    observed: float | None
    unavailable_reason: str | None


def _posterior(values):
    q025, median, q975 = np.quantile(values, [0.025, 0.5, 0.975])
    return InclusionPosterior(
        mean=float(np.mean(values)), median=float(median), q025=float(q025), q975=float(q975)
    )


def _spatial_check(rows, replicated):
    """Directed five-nearest-language Moran I, with explicit constant-draw failures."""
    n = len(rows)
    k = min(5, n - 1)
    if k == 0:
        return InclusionSpatialCheck(
            neighbors=0,
            distribution=None,
            defined_draws=0,
            undefined_draws=len(replicated),
            observed=None,
            unavailable_reason="至少需要两个语言位置；不将不可计算记为零。",
        )
    lat = np.radians([float(r["latitude"]) for r in rows])
    lon = np.radians([float(r["longitude"]) for r in rows])
    unit = np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    neighbors = []
    for start in range(0, n, 256):
        # Cosine order equals great-circle distance order; rows are sorted by original key.
        distance = -(unit[start : start + 256] @ unit.T)
        distance[np.arange(len(distance)), np.arange(start, start + len(distance))] = np.inf
        neighbors.append(np.argsort(distance, axis=1, kind="stable")[:, :k])
    neighbors = np.vstack(neighbors)

    def moran(values):
        centered = values - values.mean(axis=1, keepdims=True)
        variance = np.sum(centered**2, axis=1)
        defined = variance > 0
        means = sum(centered[:, neighbors[:, j]] for j in range(k)) / k
        scores = np.sum(centered * means, axis=1)[defined] / variance[defined]
        return scores, int(np.sum(~defined))

    observed, _ = moran(np.array([[int(r["included"]) for r in rows]]))
    values, undefined = moran(replicated)
    actual = float(observed[0]) if len(observed) else None
    return InclusionSpatialCheck(
        neighbors=k,
        distribution=predictive_distribution(values, actual) if len(values) else None,
        defined_draws=len(values),
        undefined_draws=undefined,
        observed=actual,
        unavailable_reason=(
            "全部模拟状态相同或语言数不足，Moran I 的分母为零。"
            if not len(values)
            else "实际纳入状态无变异，观察 Moran I 不可计算。"
            if actual is None
            else None
        ),
    )


def summarize_inclusion_predictive(
    y_codes,
    rows,
    areas,
    area_options,
    probabilities,
    *,
    kind,
    result_id,
    seed,
):
    """Keep one original language per draw; no matching or outcome-probability averaging."""
    if kind not in {"prior", "posterior"} or (kind == "posterior") != (result_id is not None):
        raise ValueError("Only posterior checks bind an original inclusion result")
    p = np.asarray(probabilities, dtype=float)
    if (
        not rows
        or p.ndim != 2
        or p.shape[0] < 1
        or p.shape[1] != len(rows)
        or not np.isfinite(p).all()
        or np.any((p < 0) | (p > 1))
    ):
        raise ValueError("Joint probabilities must align with all original languages in [0,1]")
    order = sorted(range(len(rows)), key=lambda i: rows[i]["language_object_key"])
    rows, p = [rows[i] for i in order], p[:, order]
    if len({r["language_object_key"] for r in rows}) != len(rows):
        raise ValueError("Repeated original language in predictive input")
    observed = np.asarray([r["included"] for r in rows], dtype=float)
    if not np.isfinite(observed).all() or not np.isin(observed, [0, 1]).all():
        raise ValueError("Original inclusion states must be binary")
    draws, n = p.shape
    replicated = np.random.default_rng(seed).binomial(1, p)
    members = []
    for i, r in enumerate(rows):
        area = areas[r["language_object_key"]]
        if any(
            area[name] is None
            or not math.isclose(area[name], float(r[name]), rel_tol=1e-12, abs_tol=1e-12)
            for name in ("latitude", "longitude")
        ):
            raise ValueError("Predictive Area coordinates differ from the frozen model points")
        members.append(
            InclusionPredictiveMember(
                language_key=r["language_object_key"],
                language_id=r["language_id"],
                y_code=r["y_code"],
                family_root=r["family_root"] or None,
                language_area=area["area"],
                latitude=float(r["latitude"]),
                longitude=float(r["longitude"]),
                observed_included=bool(observed[i]),
                probability=_posterior(p[:, i]),
            )
        )
    groups = []

    def group(dimension, label, indices):
        size = len(indices)
        actual = int(np.sum(observed[indices]))
        counts = replicated[:, indices].sum(axis=1)
        groups.append(
            InclusionPredictiveGroup(
                dimension=dimension,
                key=label,
                languages=size,
                observed_included=actual,
                observed_rate=actual / size if size else None,
                included_count=predictive_distribution(counts, actual),
                inclusion_rate=_posterior(counts / size) if size else None,
            )
        )

    group("overall", None, list(range(n)))
    for dimension, values, options in (
        ("y", [m.y_code for m in members], sorted(y_codes)),
        (
            "family",
            [m.family_root for m in members],
            sorted({m.family_root for m in members}, key=lambda s: (s is None, s or "")),
        ),
        (
            "language_area",
            [m.language_area for m in members],
            [*area_options, *([None] if any(m.language_area is None for m in members) else [])],
        ),
    ):
        for option in options:
            group(dimension, option, [i for i, value in enumerate(values) if value == option])
    edges = np.linspace(0, 1, 11)
    clustering = _spatial_check(rows, replicated)
    return dict(
        draw_count=draws,
        seed=seed,
        groups=[g.model_dump(mode="json") for g in groups],
        members=[m.model_dump(mode="json") for m in members],
        probability_histogram=ProbabilityHistogram(
            edges=tuple(edges),
            denominator=n,
            counts_by_draw=tuple(
                tuple(int(v) for v in np.histogram(row, bins=edges)[0]) for row in p
            ),
        ).model_dump(mode="json"),
        extreme_probability_share=predictive_distribution(
            np.mean((p < 0.01) | (p > 0.99), axis=1)
        ).model_dump(mode="json"),
        geographic_clustering=clustering.model_dump(mode="json"),
    )
