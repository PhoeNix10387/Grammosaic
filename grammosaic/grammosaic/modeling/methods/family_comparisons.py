"""Selected family contrasts from the sealed joint posterior; reads never sample."""

import json
from pathlib import Path

import numpy as np
from research_methods.models.bayesian_regression.family_decomposition import identified_direction
from research_methods.models.binary.posterior import (
    normalized_category_basis,
    read_shared_posterior,
)
from research_methods.models.binary.probabilities import posterior_summary

from . import additive_contracts as c


class FamilyComparisonSelectionError(ValueError):
    """Requested identities or eligibility do not define a readable comparison."""


def contrast_codes(kind, codes, contrast_id):
    """Resolve the ordered pair identified by a saved family comparison."""
    if kind == "continuous":
        if contrast_id != "increment":
            raise FamilyComparisonSelectionError("Continuous family contrast must be increment")
        return None
    pairs = {(a + "→" + b): (a, b) for a in codes for b in codes if a != b}
    if contrast_id not in pairs:
        raise FamilyComparisonSelectionError("Unknown or identical category contrast codes")
    return pairs[contrast_id]


def comparison_options(family, *, input_id, result_id, contrast_id=None, decomposition=None):
    """The single categorical 10+3 eligibility rule, independent of posterior values."""
    codes = contrast_codes(family.kind, family.codes, contrast_id) if contrast_id is not None else None
    eligible = []
    if family.kind == "categorical" and codes:
        eligible = [
            s.family_root
            for s in family.support
            if s.languages >= 10
            and all((s.category_support or {}).get(code, 0) >= 3 - 1e-12 for code in codes)
        ]
    if decomposition is not None and codes:
        direction = (
            np.eye(len(family.codes))[family.codes.index(codes[1])]
            - np.eye(len(family.codes))[family.codes.index(codes[0])]
        )
        values = np.asarray(decomposition["within_values"])
        roots = np.asarray(decomposition["language_family_roots"])
        eligible = [
            root for root in eligible if identified_direction(values[roots == root], direction)
        ]
    return c.FamilyComparisonOptions(
        estimand="within_family" if decomposition else "overall",
        decomposition_support=decomposition,
        input_id=input_id,
        result_id=result_id,
        focal_variable_id=family.focal_variable_id,
        kind=family.kind,
        codes=family.codes,
        support=family.support,
        contrast_id=contrast_id,
        eligible_family_roots=eligible,
        pair_comparison_status="available" if family.kind == "categorical" else "not_supported",
        reason=None
        if family.kind == "categorical"
        else "Continuous family pair eligibility is not confirmed",
    )


def derive_comparison(family, term, joint, request, *, input_id, result_id, decomposition=None):
    """Preserve draw pairing for category direction and second-minus-first family difference."""
    options = comparison_options(
        family,
        input_id=input_id,
        result_id=result_id,
        contrast_id=request.contrast_id,
        decomposition=decomposition,
    )
    roots = [s.family_root for s in family.support]
    if len(set(roots)) != len(roots) or any(
        root not in roots
        for root in [request.family_root]
        + ([request.comparison_family_root] if request.comparison_family_root else [])
    ):
        raise FamilyComparisonSelectionError("Unknown or duplicate family identities")
    if request.comparison_family_root is not None:
        if request.family_root == request.comparison_family_root:
            raise FamilyComparisonSelectionError("Comparison requires distinct families")
        if options.pair_comparison_status != "available":
            raise FamilyComparisonSelectionError(options.reason)
        if any(
            root not in options.eligible_family_roots
            for root in (request.family_root, request.comparison_family_root)
        ):
            raise FamilyComparisonSelectionError(
                "Family pair does not meet categorical 10+3 support"
                + (" and identifiable within-family composition direction" if decomposition else "")
            )
    codes = contrast_codes(family.kind, family.codes, request.contrast_id)
    if joint.get("input_id") != input_id:
        raise ValueError("Joint posterior input identity differs")
    draws = joint["draws"]
    ordered_roots = sorted(roots)  # family_design uses sorted unique roots
    q = 1 if codes is None else len(family.codes) - 1
    coefficients = np.asarray(joint["family_coefficients"]["coefficient"], dtype=float)
    if (
        coefficients.shape != (draws, len(roots) * q)
        or draws < 2
        or not np.isfinite(coefficients).all()
    ):
        raise ValueError("Joint family coefficient dimensions differ")
    if codes is None:
        global_values = np.asarray(
            joint["focal_global_coefficients"]["continuous"][term["parameter"]], dtype=float
        )
        multiplier = (
            term["resolved_scale"]["original_delta"] / term["resolved_scale"]["amount"]
            if decomposition
            else 1.0
        )
        global_values = global_values * multiplier
        direction = np.ones(1) * multiplier
    else:
        mapping = {m["code_id"]: m["parameter"] for m in term["index_variable_mapping"]}
        if list(mapping) != family.codes:
            raise ValueError("Focal category identity differs from input")
        h = normalized_category_basis(len(family.codes))
        first, second = codes
        direction = h[family.codes.index(second)] - h[family.codes.index(first)]
        global_coefficients = joint["focal_global_coefficients"]["category"]
        global_values = np.asarray(global_coefficients[mapping[second]], dtype=float) - np.asarray(
            global_coefficients[mapping[first]], dtype=float
        )
    if global_values.shape != (draws,) or not np.isfinite(global_values).all():
        raise ValueError("Joint focal coefficients differ from saved draws")

    def values(root):
        i = ordered_roots.index(root)
        return global_values + coefficients[:, i * q : (i + 1) * q] @ direction

    v = values(request.family_root)
    if request.comparison_family_root is not None:
        v = values(request.comparison_family_root) - v
    information_reason = None
    if decomposition is not None:
        d = (
            np.ones(1)
            if codes is None
            else (
                np.eye(len(family.codes))[family.codes.index(codes[1])]
                - np.eye(len(family.codes))[family.codes.index(codes[0])]
            )
        )
        design_values = np.asarray(decomposition["within_values"])
        family_roots = np.asarray(decomposition["language_family_roots"])
        if not identified_direction(design_values[family_roots == request.family_root], d):
            information_reason = (
                "Selected family has no identifiable observed within-family contrast; "
                "estimate uses pooling and prior information."
            )
    return c.FamilyComparisonRead(
        unit=(
            term["resolved_scale"]["original_unit"]
            if codes is None
            else "unit_category_composition_transfer"
        )
        if decomposition
        else None,
        original_delta=term["resolved_scale"]["original_delta"]
        if decomposition and codes is None
        else None,
        conditioning=(
            "Frozen family composition, other predictors and dependence effects held fixed; "
            "selected family within coefficient includes its saved deviation."
        )
        if decomposition
        else None,
        estimand="within_family" if decomposition else "overall",
        information_reason=information_reason,
        input_id=input_id,
        result_id=result_id,
        focal_variable_id=family.focal_variable_id,
        comparison=c.FamilyContrast(
            **request.model_dump(),
            log_odds=c.Posterior.model_validate(posterior_summary(v).model_dump()),
            odds_ratio=c.Posterior.model_validate(posterior_summary(np.exp(v)).model_dump()),
        ),
    )


def _read(input_directory, result_directory, expected_input_id, expected_result_id):
    from .additive_service import read_input, read_result

    meta = read_input(input_directory, expected_input_id=expected_input_id)
    result = read_result(
        result_directory, expected_input_id=expected_input_id, expected_result_id=expected_result_id
    )
    if result.specification != c.frozen_specification(meta["specification"]):
        raise ValueError("Family result specification differs from original input")
    config = result.specification.family_heterogeneity
    if config is None or config.coefficient is None:
        if result.family_heterogeneity is not None and (
            config is None or result.family_heterogeneity.coefficient_sigma is not None
        ):
            raise ValueError("Family coefficients differ from original specification")
        raise FamilyComparisonSelectionError(
            "Saved model has no family-varying coefficient; family_options and "
            "family_comparison are unavailable. Read analysis.result for its fitted "
            "overall contrasts. contrast_id must be an actual category direction "
            "(code→code) or increment, not an evidence path."
        )
    if result.family_heterogeneity is None or result.family_heterogeneity.coefficient_sigma is None:
        raise ValueError("Result has no family heterogeneity")
    contributions = json.loads((Path(result_directory) / "input-contributions.json").read_text())
    family = result.family_heterogeneity
    if (
        config is None
        or config.coefficient is None
        or family.focal_variable_id != config.coefficient.focal_variable_id
    ):
        raise ValueError("Family focal variable differs from original specification")
    term = next(t for t in meta["terms"] if t["variable_id"] == family.focal_variable_id)
    expected_codes = [m["code_id"] for m in term.get("index_variable_mapping", [])]
    expected_kind = "continuous" if term["kind"] == "continuous" else "categorical"
    if family.codes != expected_codes or family.kind != expected_kind:
        raise ValueError("Family category identities differ from original input")
    roots = sorted({row["family_root"] for row in contributions})
    if roots != [s.family_root for s in family.support]:
        raise ValueError("Saved family identities differ from frozen contributions")
    for support in family.support:
        rows = [row for row in contributions if row["family_root"] == support.family_root]
        if support.languages != len(
            {row["language_object_key"] for row in rows}
        ) or support.contributions != len(rows):
            raise ValueError("Saved family support differs from frozen contributions")
    for support in result.family_heterogeneity.support:
        names = {
            row["language_classification"].get("language_classification_root_name")
            for row in contributions
            if row["family_root"] == support.family_root
        }
        names.discard(None)
        if len(names) > 1:
            raise ValueError("Family names differ within frozen classification")
        support.family_name = next(iter(names), None)
    return meta, result, contributions


def read_family_options(
    input_directory, result_directory, *, expected_input_id, expected_result_id, contrast_id=None
):
    meta, result, _ = _read(
        input_directory, result_directory, expected_input_id, expected_result_id
    )
    return comparison_options(
        result.family_heterogeneity,
        input_id=expected_input_id,
        result_id=expected_result_id,
        contrast_id=contrast_id,
        decomposition=meta.get("design", {}).get("family_decomposition"),
    )


def read_family_comparison(
    input_directory,
    result_directory,
    *,
    expected_input_id,
    expected_result_id,
    request: c.FamilyComparisonRequest,
):
    meta, result, contributions = _read(
        input_directory, result_directory, expected_input_id, expected_result_id
    )

    joint = read_shared_posterior(
        result_directory,
        input_id=expected_input_id,
        binding=result.joint_posterior,
        contributions=contributions,
        specification=meta["specification"],
    )
    term = next(
        t
        for t in meta["terms"]
        if t["variable_id"] == result.family_heterogeneity.focal_variable_id
    )
    return derive_comparison(
        result.family_heterogeneity,
        term,
        joint,
        request,
        input_id=expected_input_id,
        result_id=expected_result_id,
        decomposition=meta.get("design", {}).get("family_decomposition"),
    )
