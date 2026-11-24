"""Frozen language-equal within/between design on the existing common X scale."""

from __future__ import annotations

import math

import numpy as np


def observed_design_null_space(values):
    """Use the frozen design scale as a floor when a centered matrix is all roundoff."""
    matrix = np.asarray(values, dtype=float)
    _, singular, right = np.linalg.svd(matrix, full_matrices=matrix.shape[0] < matrix.shape[1])
    tolerance = max(matrix.shape) * np.finfo(float).eps * max(1.0, singular.max(initial=0.0))
    return right[np.count_nonzero(singular > tolerance) :]


def orthogonal_to_null_space(direction, null_space):
    direction = np.asarray(direction, dtype=float)
    return bool(np.linalg.norm(null_space @ direction) <= 1e-9 * np.linalg.norm(direction))


def identified_direction(values, direction):
    """Whether a contrast belongs to this particular observed design's row space."""
    return orthogonal_to_null_space(direction, observed_design_null_space(values))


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
    if any(not f for f in families):
        raise ValueError("Decomposition requires actual family classification for every language")
    names = (
        [f"beta:{focal}"]
        if term["kind"] == "continuous"
        else [m["parameter"] for m in term["index_variable_mapping"]]
    )
    indices = [columns.index(n) for n in names]
    original = np.column_stack([matrix_columns[i] for i in indices])
    language = np.stack(
        [
            weights[rows] @ original[rows]
            for k in keys
            for rows in [[i for i, r in enumerate(included) if r["identity"][0] == k]]
        ]
    )
    overall = language.mean(axis=0)
    family_means = {
        f: language[np.array(families) == f].mean(axis=0) for f in sorted(set(families))
    }
    within = language - np.stack([family_means[f] for f in families])
    between = np.stack([family_means[f] - overall for f in families])
    row_language = [keys.index(r["identity"][0]) for r in included]
    for j, i in enumerate(indices):
        matrix_columns[i] = within[row_language, j]
    first = len(columns)
    between_names = [n.replace("beta:", "beta_between:").replace("u:", "u_between:") for n in names]
    prior = config.between_prior
    continuous = term["kind"] == "continuous"
    sd = prior.sd if continuous else prior.pairwise_log_odds_sd / math.sqrt(2)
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
    for f in sorted(family_means):
        rows = np.array(families) == f
        w = within[rows]
        rank = w.shape[1] - len(observed_design_null_space(w))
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
    wrank = within.shape[1] - len(observed_design_null_space(within))
    brank = between.shape[1] - len(observed_design_null_space(between))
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
