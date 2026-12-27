"""Frozen language-equal within/between design on the existing common X scale."""

from __future__ import annotations

import math

import numpy as np

from ...contributions import Contributions, within_between
from ...measurement_values import _cluster_key, valid_cluster_label


def observed_design_null_space(values, *, reference_scale=0.0):
    """Measure cancellation relative to the source column in its actual units."""
    matrix = np.asarray(values, dtype=float)
    _, singular, right = np.linalg.svd(matrix, full_matrices=matrix.shape[0] < matrix.shape[1])
    magnitude = max(reference_scale, singular.max(initial=0.0))
    tolerance = max(matrix.shape) * np.finfo(float).eps * magnitude
    return right[np.count_nonzero(singular > tolerance) :]


def orthogonal_to_null_space(direction, null_space, *, scales=None):
    direction = np.asarray(direction, dtype=float)
    if scales is not None:
        direction = direction / scales
        null_space = null_space * scales
    # Both the contrast and the null directions use the diagnostic coordinates.
    # Normalize before taking norms so a small measurement unit cannot overflow.
    direction = direction / (np.max(abs(direction), initial=0) or 1)
    tolerance = 8 * np.finfo(float).eps * max(1, len(direction))
    return bool(np.linalg.norm(null_space @ direction) <= tolerance * np.linalg.norm(direction))


def identified_direction(values, direction, *, reference_scale=1.0):
    """Whether a contrast belongs to this particular observed design's row space."""
    null = observed_design_null_space(values, reference_scale=reference_scale)
    return orthogonal_to_null_space(direction, null)


def _condition(matrix):
    if not matrix.shape[1] or matrix.shape[0] < matrix.shape[1]:
        return None
    value = float(np.linalg.cond(matrix))
    return value if math.isfinite(value) else None


def design_diagnostics(
    language_matrix,
    transform,
    source_range,
    category_columns,
    *,
    include_intercept,
    free_threshold_location,
):
    """Inspect a better-conditioned basis without changing the fitted design or priors."""
    x = language_matrix.copy()
    if include_intercept or free_threshold_location:
        # Work in differences first. A free threshold absorbs a common shift.
        # With a free intercept the change of origin must also be undone below.
        origin = x.min(axis=0)
        x -= origin
        offset = x.mean(axis=0)
        x -= offset
        if include_intercept and not free_threshold_location:
            x[:, 0] = 1
            origin[0] = 0
    scales = np.abs(x).max(axis=0)
    # A vanishing aggregate of nonzero contributions can be pure cancellation.
    # Compare to their range, so changing the measurement unit changes both.
    unresolved = scales <= np.finfo(float).eps * max(x.shape) * source_range
    x[:, unresolved] = 0
    scales[unresolved] = 1
    # Unequal scaling within a sum-constrained block changes its free subspace.
    scales[list(category_columns)] = 1
    diagnostic = (x / scales) @ transform
    null = observed_design_null_space(diagnostic, reference_scale=0.0)
    raw_null = (null @ transform.T) / scales
    if include_intercept and not free_threshold_location:
        raw_null[:, 0] -= raw_null @ (origin + offset)
    return raw_null, {
        "condition_number": _condition(language_matrix @ transform),
        "diagnostic_condition_number": _condition(diagnostic),
        "diagnostic_scale": scales.tolist(),
    }


def decompose_design(
    config,
    included,
    weights,
    columns,
    matrix_columns,
    means,
    sds,
    index_blocks,
    terms,
    contrasts,
    family_roots,
):
    focal = config.focal_variable_id
    term = next(t for t in terms if t["variable_id"] == focal)
    keys = sorted({r["identity"][0] for r in included})
    families = [family_roots.get(k) for k in keys]
    if not all(map(valid_cluster_label, families)):
        raise ValueError("Decomposition requires actual family classification for every language")
    names = (
        [f"beta:{focal}"]
        if term["kind"] == "continuous"
        else [m["parameter"] for m in term["index_variable_mapping"]]
    )
    indices = [columns.index(n) for n in names]
    original = np.column_stack([matrix_columns[i] for i in indices])
    pairs = [r["identity"] for r in included]
    axis = Contributions.align(pairs, weights=dict(zip(pairs, weights, strict=True)))
    language = axis.project(original)
    factors = within_between(language, families)
    overall = factors["mean"]
    family_means = factors["group_means"]
    within = factors["within"]
    between = factors["between"]
    reference_scale = float(np.ptp(language, axis=0).max())

    def rank_of(x):
        return x.shape[1] - len(observed_design_null_space(x, reference_scale=reference_scale))

    row_language = axis.unit_indices
    for j, i in enumerate(indices):
        matrix_columns[i] = within[row_language, j]
    first = len(columns)
    between_names = [n.replace("beta:", "beta_between:").replace("u:", "u_between:") for n in names]
    prior = config.between_prior
    continuous = term["kind"] == "continuous"
    sd = prior.sd if continuous else prior.pairwise_sd / math.sqrt(2)
    for j, name in enumerate(between_names):
        columns.append(name)
        matrix_columns.append(between[row_language, j])
        means.append(prior.center if continuous else 0.0)
        sds.append(sd)
    if not continuous:
        k = len(names)
        projection = np.eye(k) - np.ones((k, k)) / k
        basis, _ = np.linalg.qr(projection[:, :-1])
        index_blocks.append((first, k, basis, sd**2 * projection))
    contrasts[:] = [c for c in contrasts if c["variable_id"] != focal]
    support = []
    for f in sorted(family_means, key=_cluster_key):
        rows = np.asarray([member == f for member in families])
        w = within[rows]
        rank = rank_of(w)
        support.append(
            dict(
                family_root=f,
                languages=int(rows.sum()),
                mean=family_means[f].tolist(),
                within_min=w.min(axis=0).tolist(),
                within_max=w.max(axis=0).tolist(),
                within_rank=rank,
                has_within_variation=rank > 0,
            )
        )
    wrank = rank_of(within)
    brank = rank_of(between)
    return dict(
        focal_variable_id=focal,
        kind=term["kind"],
        within_parameters=names,
        between_parameters=between_names,
        overall_mean=overall.tolist(),
        language_keys=keys,
        language_family_roots=families,
        language_values=language.tolist(),
        within_values=within.tolist(),
        between_values=between.tolist(),
        focal_reference_scale=reference_scale,
        family_support=support,
        within_rank=wrank,
        between_rank=brank,
        within_information_reason=None
        if wrank
        else (
            "No language-level within-family variation; "
            "within parameters have no likelihood information."
        ),
        between_information_reason=None
        if brank
        else "No between-family variation; between parameters have no likelihood information.",
        weight_policy="equal_languages_within_family_and_overall",
        scaling="original_common_contribution_scale",
        resolved_scale=term.get("resolved_scale"),
        codes=None if continuous else [m["code_id"] for m in term["index_variable_mapping"]],
    )
