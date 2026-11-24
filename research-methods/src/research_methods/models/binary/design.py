"""Language-equal support, scaling, constrained design and prior calculations."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter

import numpy as np

from .family_decomposition import (
    decompose_design,
    observed_design_null_space,
    orthogonal_to_null_space,
)
from .schema import (
    VERSION,
    CandidateRow,
    ConstructionIssue,
    ConstructionPreview,
    ConstructionRequest,
    IndexTerm,
    WeightedSD,
)


def key(version, value):
    return (
        version
        + ":"
        + hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    )


def prior_probability_summary(mean: float, variance: float):
    """Exact one-point Gaussian-logit prior facts, not fitted probabilities or calibration."""
    if not math.isfinite(mean) or not math.isfinite(variance) or variance < 0:
        raise ValueError("Finite mean and nonnegative prior variance required")

    def logistic(value):
        if value >= 0:
            return 1 / (1 + math.exp(-value))
        exp_value = math.exp(value)
        return exp_value / (1 + exp_value)

    sd = math.sqrt(variance)
    if sd:
        cutoff = math.log(99)
        extreme = (
            math.erfc((cutoff + mean) / (math.sqrt(2) * sd))
            + math.erfc((cutoff - mean) / (math.sqrt(2) * sd))
        ) / 2
    else:
        extreme = float(logistic(mean) < 0.01 or logistic(mean) > 0.99)
    return dict(
        log_odds_mean=mean,
        log_odds_variance=variance,
        probability_q025=logistic(mean - 1.959963984540054 * sd),
        probability_median=logistic(mean),
        probability_q975=logistic(mean + 1.959963984540054 * sd),
        probability_outside_001_099=extreme,
        scope="conditional_one_point_gaussian_prior",
        fitted=False,
    )


def construct_preview(
    request: ConstructionRequest, rows: list[CandidateRow], *, decomposition=None, family_roots=None
):
    """Inspect common values and candidate matrix; never claim adopted/ready/fitted support."""
    from .schema import CenteredIndexPrior, FamilyDecomposition, GaussianPrior

    if decomposition is not None:
        if hasattr(decomposition, "model_dump"):
            decomposition = decomposition.model_dump(mode="json")
        decomposition = FamilyDecomposition.model_validate(decomposition)
        focal = next(
            (t for t in request.terms if t.variable_id == decomposition.focal_variable_id), None
        )
        if focal is None:
            raise ValueError("Decomposition focal variable must be a specified X")
        expected = GaussianPrior if focal.kind == "continuous" else CenteredIndexPrior
        if not isinstance(decomposition.between_prior, expected):
            raise ValueError("Between prior must match focal representation")
        if family_roots is None:
            raise ValueError("Decomposition requires language family classifications")
    terms = sorted(request.terms, key=lambda term: term.variable_id)
    ids = [request.y_id, *[term.variable_id for term in terms]]
    issues, included, exclusions, marginal = [], [], Counter(), Counter()
    seen, language_outcomes, society_assignments = {}, {}, {}
    for row in rows:
        if set(row.cells) != set(ids):
            raise ValueError("Every candidate row must explicitly contain every selected variable")
        locations = [
            *row.wide_locations,
            *[cell.observation for cell in row.cells.values() if cell.observation is not None],
        ]
        identity = (row.language_object_key, row.society_object_key)
        signature = {v: row.cells[v].model_dump(mode="json") for v in ids}
        old_outcome = language_outcomes.setdefault(identity[0], signature[request.y_id])
        if old_outcome != signature[request.y_id]:
            issues.append(
                ConstructionIssue(
                    code="language_outcome_conflict",
                    message="Outcome observations disagree for one language.",
                    variable_id=request.y_id,
                    locations=locations,
                )
            )
        assigned = (
            society_assignments.setdefault(identity[1], identity[0])
            if identity[1] is not None
            else identity[0]
        )
        if assigned != identity[0]:
            issues.append(
                ConstructionIssue(
                    code="matching_assignment_conflict",
                    message="A society is assigned to multiple languages.",
                    locations=locations,
                )
            )
        if identity in seen:
            if seen[identity] != signature:
                issues.append(
                    ConstructionIssue(
                        code="conflicting_contribution_facts",
                        message=(
                            "Repeated language/society contributions have conflicting observations."
                        ),
                        locations=locations,
                    )
                )
            else:
                exclusions["duplicate_expansion"] += 1
                # Retain all expansion provenance of a complete original pair.
                for kept in included:
                    if kept["identity"] == identity:
                        kept["wide_locations"].extend(loc for loc in row.wide_locations)
                        break
            continue
        seen[identity] = signature
        missing = []
        for variable_id in ids:
            cell = row.cells[variable_id]
            status = cell.status
            if status == "usable" and cell.value is None:
                status = "null_value"
            elif status == "usable" and cell.value == "":
                status = "empty_value"
            if status != "usable":
                missing.append((variable_id, status))
            else:
                marginal[variable_id] += 1
        if missing:
            for variable_id, status in missing:
                exclusions[variable_id + ":" + status] += 1
            continue
        y = request.y_codes.get(row.cells[request.y_id].code_id)
        if y is None:
            issues.append(
                ConstructionIssue(
                    code="outcome_code_unmapped",
                    message="A usable outcome code is absent from the binary mapping.",
                    variable_id=request.y_id,
                    locations=locations,
                )
            )
            continue
        values = {}
        invalid = False
        for term in terms:
            cell = row.cells[term.variable_id]
            if isinstance(term, IndexTerm):
                if cell.code_id not in {level.code_id for level in term.levels}:
                    issues.append(
                        ConstructionIssue(
                            code="original_code_unmapped",
                            message="A usable category code is absent from the supplied codebook.",
                            variable_id=term.variable_id,
                            locations=locations,
                        )
                    )
                    invalid = True
                values[term.variable_id] = cell.code_id
            else:
                # Coded categories cannot be silently interpreted as a numeric measurement.
                numeric = cell.numeric_value if cell.numeric_value is not None else cell.value
                if (
                    cell.code_id is not None
                    or isinstance(numeric, bool)
                    or not isinstance(numeric, (float, int))
                ):
                    value = None
                else:
                    value = float(numeric)
                if value is None or not math.isfinite(value):
                    issues.append(
                        ConstructionIssue(
                            code="continuous_measurement_required",
                            message=(
                                "Continuous terms require explicit numeric measurements, "
                                "not category codes."
                            ),
                            variable_id=term.variable_id,
                            locations=locations,
                        )
                    )
                    invalid = True
                values[term.variable_id] = value
        if not invalid:
            included.append(
                dict(
                    identity=identity,
                    row=row,
                    y=y,
                    values=values,
                    wide_locations=[loc for loc in row.wide_locations],
                )
            )

    languages = Counter(kept["identity"][0] for kept in included)
    weights = np.asarray([1 / languages[kept["identity"][0]] for kept in included])
    sample = dict(
        candidate_rows=len(rows),
        original_pairs=len(seen),
        contributions=len(included),
        languages=len(languages),
        weight_sum=float(weights.sum()),
        source_usable_pairs_before_analysis_validation={v: marginal[v] for v in ids},
        all_missing_reasons=dict(exclusions),
        missing_reason_counts_can_overlap=True,
        denominator="unique_caller_supplied_language_society_pairs",
    )
    index_terms = [term for term in terms if isinstance(term, IndexTerm)]
    # Adopted on 2026-10-12; explicit priors remain required for every actual specification.
    pending = []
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
    elif len({kept["y"] for kept in included}) < 2:
        issues.append(
            ConstructionIssue(
                code="single_y_level",
                message="The common sample must contain both binary outcome levels.",
            )
        )
    prior = request.intercept_prior
    if prior is None:
        issues.append(
            ConstructionIssue(
                code="intercept_prior_unset", message="An intercept prior is required."
            )
        )
    else:
        parameter("alpha", np.ones(len(included)), prior.center, prior.sd)
    for term in terms:
        info = term.model_dump(mode="json")
        if isinstance(term, IndexTerm):
            if term.kind == "ordinal" and (term.ordered_code_ids is None):
                issues.append(
                    ConstructionIssue(
                        code="ordinal_order_unset",
                        message="Ordinal terms require a complete order and its provenance.",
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
                tau = term.prior.pairwise_log_odds_sd / math.sqrt(2)
                projection = np.eye(k) - np.ones((k, k)) / k if k else np.zeros((0, 0))
                covariance = tau**2 * projection
                info["centered_prior"] = dict(
                    center_policy="equal_weight_over_included_categories",
                    constraint="sum_category_effects_equals_zero",
                    covariance=covariance.tolist(),
                    marginal_sd=float(math.sqrt(tau**2 * (1 - 1 / k))) if k else None,
                    pairwise_log_odds_sd=term.prior.pairwise_log_odds_sd,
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
            values = np.asarray([kept["values"][term.variable_id] for kept in included])
            if included:
                mean = float(weights @ values / weights.sum())
                variance = float(weights @ ((values - mean) ** 2) / weights.sum())
                if isinstance(term.scale, WeightedSD):
                    center, scale = mean, math.sqrt(variance)
                else:
                    center, scale = term.scale.reference, term.scale.amount
                info["resolved_scale"] = dict(
                    reference=center,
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
                    mean=mean,
                    sd=math.sqrt(variance),
                    points=points,
                    posterior_available=False,
                )
                if variance == 0 or scale == 0:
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
                    parameter(name, (values - center) / scale, term.prior.center, term.prior.sd)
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
    contributions = [
        dict(
            language_object_key=kept["identity"][0],
            society_object_key=kept["identity"][1],
            y=kept["y"],
            weight=float(weight),
            values=kept["values"],
            original_cells={v: kept["row"].cells[v].model_dump(mode="json") for v in ids},
            wide_locations=kept["wide_locations"],
        )
        for kept, weight in zip(included, weights, strict=True)
    ]
    design = None
    if not issues:
        matrix = np.column_stack(matrix_columns)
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
        coordinate_transform = np.column_stack(transform_columns)
        language_keys = sorted({r["language_object_key"] for r in contributions})
        language_matrix = np.stack(
            [
                weights[indices] @ matrix[indices]
                for key in language_keys
                for indices in [
                    [i for i, r in enumerate(contributions) if r["language_object_key"] == key]
                ]
            ]
        )
        effective = language_matrix @ coordinate_transform
        weighted = effective  # One likelihood observation per language, no power weights.
        null_space = observed_design_null_space(weighted)
        rank = weighted.shape[1] - len(null_space)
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
            decomposition_metadata["unidentified_parameter_directions"] = (
                null_space @ coordinate_transform.T
            ).tolist()
        for contrast in contrasts:
            c = np.asarray([contrast["parameter_weights"].get(name, 0.0) for name in columns])
            contrast["identified_by_fixed_design"] = orthogonal_to_null_space(
                coordinate_transform.T @ c, null_space
            )
            contrast["prior_log_odds_sd"] = float(math.sqrt(c @ covariance @ c))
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
            raw_rank=int(np.linalg.matrix_rank(language_matrix)),
            nullity=effective.shape[1] - rank,
            structural_modes_removed_by_constraints=len(index_blocks),
            additional_nullity=effective.shape[1] - rank,
            fixed_prior_proper_on_constraint_subspace=True,
            whole_model_posterior_propriety_checked=False,
            latent_dependence_checked=False,
            free_global_intercept=True,
            fitted=False,
            fixed_part_prior_predictive=[
                prior_probability_summary(float(row @ means), float(row @ covariance @ row))
                for r in contributions
                for row in [language_matrix[language_keys.index(r["language_object_key"])]]
            ],
            prior_predictive_scope="fixed_terms_only_dependence_prior_not_integrated",
        )
    identity = key(
        VERSION,
        dict(
            request=request.model_dump(mode="json"),
            rows=[row.model_dump(mode="json") for row in rows],
        ),
    )
    return ConstructionPreview(
        preview_id=identity,
        status="blocked" if issues else "candidate",
        issues=issues,
        scientific_decisions_pending=pending,
        model_terms=model_terms,
        sample=sample,
        contributions=contributions,
        design=design,
        planned_contrasts=contrasts,
    )
