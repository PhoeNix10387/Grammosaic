"""Language-equal support, scaling, constrained design and prior calculations."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter

import numpy as np

from .. import bayesian_regression as regression
from ..bayesian_regression.predictors import _assemble, language_weights
from .family_decomposition import predictor_decomposition, predictor_prior
from .schema import (
    VERSION,
    CandidateRow,
    ConstructionIssue,
    ConstructionPreview,
    ConstructionRequest,
    IndexTerm,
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
    weights = language_weights([kept["identity"] for kept in included])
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

    # Keep the binary archive contract while sharing the actual design computation.
    shared_terms = []
    for term in terms:
        if isinstance(term, IndexTerm):
            raw = term.model_dump(mode="json")
            predictor_prior(raw["prior"])
            term = regression.IndexTerm.model_validate(raw)
        shared_terms.append(term)
    if decomposition is not None:
        decomposition = predictor_decomposition(decomposition)
    if included and len({kept["y"] for kept in included}) < 2:
        issues.append(
            ConstructionIssue(
                code="single_y_level",
                message="The common sample must contain both binary outcome levels.",
            )
        )
    built = _assemble(
        shared_terms,
        included,
        weights,
        request.intercept_prior,
        decomposition,
        family_roots,
        issues,
    )
    model_terms, contrasts = built["model_terms"], built["planned_contrasts"]
    for term in model_terms:
        for field in ("prior", "centered_prior"):
            if term.get(field) and "pairwise_sd" in term[field]:
                term[field]["pairwise_log_odds_sd"] = term[field].pop("pairwise_sd")
    for contrast in contrasts:
        if "prior_sd" in contrast:
            contrast["prior_log_odds_sd"] = contrast.pop("prior_sd")
    design = None if issues else built["design"]
    if design is not None:
        cov, means = np.asarray(design["prior_covariance"]), np.asarray(design["prior_mean"])
        matrix = dict(
            zip(design["language_keys"], np.asarray(design["language_matrix"]), strict=True)
        )
        design["fixed_part_prior_predictive"] = [
            prior_probability_summary(float(row @ means), float(row @ cov @ row))
            for r in contributions
            for row in [matrix[r["language_object_key"]]]
        ]
        design["prior_predictive_scope"] = "fixed_terms_only_dependence_prior_not_integrated"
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
        scientific_decisions_pending=[],
        model_terms=model_terms,
        sample=sample,
        contributions=contributions,
        design=design,
        planned_contrasts=contrasts,
    )
