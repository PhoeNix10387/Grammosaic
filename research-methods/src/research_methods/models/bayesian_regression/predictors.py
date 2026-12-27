"""Build fixed effects on a caller-selected language/contribution sample."""

import math

import numpy as np

from ...centering import fit_center
from ...contributions import Contributions
from .family_decomposition import (
    decompose_design,
    design_diagnostics,
    orthogonal_to_null_space,
)
from .terms import (
    CenteredIndexPrior,
    ConstructionIssue,
    FamilyDecomposition,
    GaussianPrior,
    IndexTerm,
    WeightedSD,
)


def build_predictors(
    terms,
    rows,
    *,
    intercept_prior,
    decomposition=None,
    family_roots=None,
    include_intercept=True,
    free_threshold_location=False,
    contribution_weights=None,
):
    """Rows contain language_object_key, optional society_object_key and decoded X values.
    Each distinct language has weight one, shared using relative weights (equal by default).
    Supply the final eligible rows. No outcome values or family/link are required.
    For ordered outcomes, assess identification relative to the threshold location.
    """
    included = []
    keys = set()
    ids = {term.variable_id for term in terms}
    if len(ids) != len(terms):
        raise ValueError("Duplicate predictor identity")
    per_language = {term.variable_id: {} for term in terms if term.source_role == "language"}
    for row in rows:
        key = (row["language_object_key"], row.get("society_object_key"))
        if key in keys:
            raise ValueError("Expected distinct contribution keys")
        keys.add(key)
        values = row["values"]
        if set(values) != ids:
            raise ValueError("Expected the declared predictors in each contribution")
        for term in terms:
            value = values[term.variable_id]
            if term.variable_id in per_language:
                first = per_language[term.variable_id].setdefault(key[0], value)
                if value != first:
                    raise ValueError("Language-level value changed within " + key[0])
            if isinstance(term, IndexTerm):
                if value not in {level.code_id for level in term.levels}:
                    raise ValueError("Unknown category for " + term.variable_id)
            elif (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError("Expected a finite numeric measurement for " + term.variable_id)
        included.append(dict(identity=key, values=values))
    weights = language_weights([row["identity"] for row in included], contribution_weights)
    return _assemble(
        terms,
        included,
        weights,
        intercept_prior,
        decomposition,
        family_roots,
        [],
        include_intercept=include_intercept,
        free_threshold_location=free_threshold_location,
    )


def language_weights(keys, weights=None):
    return Contributions.align(keys, weights=weights).weights


def _assemble(
    terms,
    included,
    weights,
    intercept_prior,
    decomposition,
    family_roots,
    issues,
    *,
    include_intercept=True,
    free_threshold_location=False,
):
    terms = sorted(terms, key=lambda term: term.variable_id)
    if decomposition is not None:
        if hasattr(decomposition, "model_dump"):
            decomposition = decomposition.model_dump(mode="json")
        decomposition = FamilyDecomposition.model_validate(decomposition)
        focal = next((t for t in terms if t.variable_id == decomposition.focal_variable_id), None)
        if focal is None:
            raise ValueError("Decomposition focal variable must be a specified X")
        expected = GaussianPrior if focal.kind == "continuous" else CenteredIndexPrior
        if not isinstance(decomposition.between_prior, expected):
            raise ValueError("Between prior must match focal representation")
        if family_roots is None:
            raise ValueError("Decomposition requires language family classifications")
    index_terms = [term for term in terms if isinstance(term, IndexTerm)]
    model_terms, columns, matrix_columns, means, sds, contrasts = [], [], [], [], [], []
    index_blocks = []

    def parameter(name, values, prior_mean, prior_sd):
        columns.append(name)
        matrix_columns.append(values)
        means.append(prior_mean)
        sds.append(prior_sd)

    if not included:
        issues.append(
            ConstructionIssue(
                code="no_complete_records", message="No complete contributions are available."
            )
        )
    prior = intercept_prior
    if include_intercept and prior is None:
        issues.append(
            ConstructionIssue(
                code="intercept_prior_unset", message="An intercept prior is required."
            )
        )
    elif include_intercept:
        parameter("alpha", np.ones(len(included)), prior.center, prior.sd)
    for term in terms:
        info = term.model_dump(mode="json")
        if isinstance(term, IndexTerm):
            if term.kind == "ordinal" and (term.ordered_code_ids is None):
                issues.append(
                    ConstructionIssue(
                        code="ordinal_order_unset",
                        message="Ordinal terms require a complete order.",
                        variable_id=term.variable_id,
                        locations=[term.source] if term.source is not None else [],
                    )
                )
                model_terms.append(info)
                continue
            observed = {kept["values"][term.variable_id] for kept in included}
            codes = [
                c
                for c in (term.ordered_code_ids or sorted(level.code_id for level in term.levels))
                if c in observed
            ]
            info["index_variable_mapping"] = [
                dict(
                    code_id=code,
                    index=i + 1,
                    parameter=f"u:{term.variable_id}[{i + 1}]",
                    label=next(level.label for level in term.levels if level.code_id == code),
                )
                for i, code in enumerate(codes)
            ]
            info["category_support"] = [
                dict(
                    code_id=level.code_id,
                    label=level.label,
                    contribution_indices=[
                        i
                        for i, kept in enumerate(included)
                        if kept["values"][term.variable_id] == level.code_id
                    ],
                    languages=len(
                        {
                            kept["identity"][0]
                            for kept in included
                            if kept["values"][term.variable_id] == level.code_id
                        }
                    ),
                    weight_sum=float(
                        sum(
                            weight
                            for kept, weight in zip(included, weights, strict=True)
                            if kept["values"][term.variable_id] == level.code_id
                        )
                    ),
                    included_in_candidate=level.code_id in observed,
                    posterior_available=False,
                )
                for level in term.levels
            ]
            info["order_used_for_prior"] = False
            if len(codes) < 2:
                issues.append(
                    ConstructionIssue(
                        code="single_x_level",
                        message="A category term has fewer than two observed levels.",
                        variable_id=term.variable_id,
                        locations=[term.source] if term.source is not None else [],
                    )
                )
            if term.prior is None:
                issues.append(
                    ConstructionIssue(
                        code="index_prior_unset",
                        message="A centered category contrast prior is required.",
                        variable_id=term.variable_id,
                        locations=[term.source] if term.source is not None else [],
                    )
                )
            else:
                first_column = len(columns)
                k = len(codes)
                tau = term.prior.pairwise_sd / math.sqrt(2)
                projection = np.eye(k) - np.ones((k, k)) / k if k else np.zeros((0, 0))
                covariance = tau**2 * projection
                info["centered_prior"] = dict(
                    center_policy="equal_weight_over_included_categories",
                    constraint="sum_category_effects_equals_zero",
                    covariance=covariance.tolist(),
                    marginal_sd=float(math.sqrt(tau**2 * (1 - 1 / k))) if k else None,
                    pairwise_sd=term.prior.pairwise_sd,
                    within_block_independent=False,
                    between_blocks_prior_independent=True,
                )
                for item in info["index_variable_mapping"]:
                    parameter(
                        item["parameter"],
                        np.asarray(
                            [
                                float(kept["values"][term.variable_id] == item["code_id"])
                                for kept in included
                            ]
                        ),
                        0.0,
                        tau,
                    )
                if k >= 2:
                    basis, _ = np.linalg.qr(projection[:, :-1])
                    index_blocks.append((first_column, k, basis, covariance))
                for numerator in info["index_variable_mapping"]:
                    for denominator in info["index_variable_mapping"]:
                        if numerator != denominator:
                            contrasts.append(
                                dict(
                                    variable_id=term.variable_id,
                                    kind="category_comparison",
                                    numerator_code_id=numerator["code_id"],
                                    denominator_code_id=denominator["code_id"],
                                    unit="original_category_pair",
                                    parameter_weights={
                                        numerator["parameter"]: 1.0,
                                        denominator["parameter"]: -1.0,
                                    },
                                )
                            )
        else:
            values = np.asarray([kept["values"][term.variable_id] for kept in included], float)
            if included:
                fitted = fit_center(values, weights)
                if isinstance(term.scale, WeightedSD):
                    center, scale = fitted.mean, fitted.sd
                    origin, offset = fitted.origin, fitted.offset
                else:
                    center, scale = term.scale.reference, term.scale.amount
                    origin, offset = center, 0.0
                info["resolved_scale"] = dict(
                    reference=center,
                    origin=origin,
                    offset=offset,
                    amount=scale,
                    original_unit=term.unit,
                    scope="final_common_contributions",
                    weight_policy="one_per_original_language",
                    original_delta=scale,
                    transform="identity",
                )
                # Exact empirical points avoid introducing an automatic scientific binning rule.
                points = []
                cumulative = 0.0
                for value in sorted(set(values.tolist())):
                    indices = np.flatnonzero(values == value).tolist()
                    weight = float(weights[indices].sum())
                    cumulative += weight
                    points.append(
                        dict(
                            value=value,
                            contributions=len(indices),
                            language_weight=weight,
                            cumulative_weight_fraction=cumulative / weights.sum(),
                            contribution_indices=indices,
                        )
                    )
                info["distribution"] = dict(
                    method="language_weighted_empirical_distribution",
                    unit=term.unit,
                    scope="final_common_contributions",
                    mean=fitted.mean,
                    sd=fitted.sd,
                    points=points,
                    posterior_available=False,
                )
                if fitted.sd == 0:
                    issues.append(
                        ConstructionIssue(
                            code="zero_variance",
                            message="A continuous term has zero variance on the common support.",
                            variable_id=term.variable_id,
                            locations=[term.source] if term.source is not None else [],
                        )
                    )
                elif term.prior is None:
                    issues.append(
                        ConstructionIssue(
                            code="slope_prior_unset",
                            message="A continuous slope prior is required.",
                            variable_id=term.variable_id,
                            locations=[term.source] if term.source is not None else [],
                        )
                    )
                else:
                    name = "beta:" + term.variable_id
                    info["parameter"] = name
                    parameter(
                        name, ((values - origin) - offset) / scale, term.prior.center, term.prior.sd
                    )
                    contrasts.append(
                        dict(
                            variable_id=term.variable_id,
                            kind="continuous_increment",
                            original_delta=scale,
                            unit=term.unit,
                            parameter_weights={name: 1.0},
                        )
                    )
        model_terms.append(info)
    decomposition_metadata = None
    if decomposition is not None and not issues:
        decomposition_metadata = decompose_design(
            decomposition,
            included,
            weights,
            columns,
            matrix_columns,
            means,
            sds,
            index_blocks,
            model_terms,
            contrasts,
            family_roots,
        )
    design = None
    if not issues:
        matrix = np.column_stack(matrix_columns) if matrix_columns else np.empty((len(included), 0))
        # Retain the full original index matrix. Free coordinates are for rank inspection only.
        transform_columns, constraints = [], []
        category_columns = set()
        covariance = np.diag(np.asarray(sds) ** 2)
        for first, k, basis, category_covariance in index_blocks:
            category_columns.update(range(first, first + k))
            covariance[first : first + k, first : first + k] = category_covariance
            constraint = np.zeros(len(columns))
            constraint[first : first + k] = 1
            constraints.append(constraint.tolist())
            block = np.zeros((len(columns), k - 1))
            block[first : first + k] = basis
            transform_columns.extend(block.T)
        for index in range(len(columns)):
            if index not in category_columns:
                vector = np.zeros(len(columns))
                vector[index] = 1
                transform_columns.append(vector)
        coordinate_transform = (
            np.column_stack(transform_columns) if transform_columns else np.empty((0, 0))
        )
        keys = [r["identity"] for r in included]
        axis = Contributions.align(keys, weights=dict(zip(keys, weights, strict=True)))
        language_keys = list(axis.units)
        language_matrix = axis.project(matrix)
        effective = language_matrix @ coordinate_transform
        source_range = np.ptp(matrix, axis=0)
        if decomposition_metadata is not None:
            # A zero between-family contrast may have a floating residue. Judge
            # both components against the same input scale as their focal ranks.
            for layer in ("within_parameters", "between_parameters"):
                for parameter_name in decomposition_metadata[layer]:
                    source_range[columns.index(parameter_name)] = decomposition_metadata[
                        "focal_reference_scale"
                    ]
        null_space, diagnostics = design_diagnostics(
            language_matrix,
            coordinate_transform,
            source_range,
            category_columns,
            include_intercept=include_intercept,
            free_threshold_location=free_threshold_location,
        )
        rank = effective.shape[1] - len(null_space)
        if decomposition_metadata is not None:
            decomposition_metadata["full_fixed_design_rank"] = rank
            decomposition_metadata["full_fixed_design_parameters"] = effective.shape[1]
            decomposition_metadata["full_fixed_design_nullity"] = effective.shape[1] - rank
            decomposition_metadata["full_fixed_design_reason"] = (
                "Fixed design has unidentified parameter combinations; "
                "proper priors do not provide observed identification."
                if rank < effective.shape[1]
                else None
            )
            decomposition_metadata["unidentified_parameter_directions"] = null_space.tolist()
            decomposition_metadata.update(diagnostics)
        for contrast in contrasts:
            c = np.asarray([contrast["parameter_weights"].get(name, 0.0) for name in columns])
            contrast["identified_by_fixed_design"] = orthogonal_to_null_space(
                c, null_space, scales=diagnostics["diagnostic_scale"]
            )
            contrast["prior_sd"] = float(math.sqrt(c @ covariance @ c))
            contrast["conditioning"] = "other_predictors_and_dependence_effects_held_fixed"
            contrast["posterior_available"] = False
        design = dict(
            family_decomposition=decomposition_metadata,
            columns=columns,
            matrix=matrix.tolist(),
            likelihood_unit="original_language",
            language_keys=language_keys,
            language_matrix=language_matrix.tolist(),
            prior_mean=means,
            prior_precision_diagonal=[1 / sd**2 for sd in sds],
            within_category_block_prior_independent=False if index_terms else None,
            between_blocks_prior_independent=True,
            intercept_slope_block_prior_independent=True,
            prior_covariance=covariance.tolist(),
            prior_precision_representation="iid_gaussian_kernel_conditioned_on_sum_constraints",
            constraints=constraints,
            center_policy="equal_weight_over_included_categories",
            effective_matrix=effective.tolist(),
            rank=rank,
            parameters=effective.shape[1],
            raw_parameters=len(columns),
            raw_rank=int(np.linalg.matrix_rank(language_matrix)) if columns else 0,
            nullity=effective.shape[1] - rank,
            structural_modes_removed_by_constraints=len(index_blocks),
            additional_nullity=effective.shape[1] - rank,
            fixed_prior_proper_on_constraint_subspace=True,
            whole_model_posterior_propriety_checked=False,
            latent_dependence_checked=False,
            free_global_intercept=include_intercept,
            fitted=False,
            **diagnostics,
        )
    return dict(
        issues=issues,
        model_terms=model_terms,
        design=design,
        planned_contrasts=contrasts,
        contribution_keys=[k["identity"] for k in included],
        weights=weights.tolist(),
    )
