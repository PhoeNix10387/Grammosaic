"""Freeze one likelihood observation per language and its contributing predictor rows."""

import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal, Self

from pydantic import Field, StrictInt, TypeAdapter, model_validator

from ...dependence.phylogeny import foundation_bm_branch_basis
from .predictors import build_predictors
from .terms import ScientificModel


class BernoulliLogit(ScientificModel):
    family: Literal["bernoulli"] = "bernoulli"
    link: Literal["logit"] = "logit"
    variable_id: str
    codes: dict[str, StrictInt]

    @model_validator(mode="after")
    def both_classes(self):
        if set(self.codes.values()) != {0, 1}:
            raise ValueError("Declare source codes for both the event and its complement")
        return self


class GaussianIdentity(ScientificModel):
    family: Literal["gaussian"] = "gaussian"
    link: Literal["identity"] = "identity"
    variable_id: str
    unit: str = Field(min_length=1)


class OrdinalLogit(ScientificModel):
    family: Literal["ordinal"] = "ordinal"
    link: Literal["cumulative_logit"] = "cumulative_logit"
    variable_id: str
    levels: list[str] = Field(min_length=2)

    @model_validator(mode="after")
    def distinct_levels(self):
        if len(set(self.levels)) != len(self.levels):
            raise ValueError("Outcome levels must be distinct and ordered from low to high")
        return self


Outcome = Annotated[BernoulliLogit | GaussianIdentity | OrdinalLogit, Field(discriminator="family")]


class DeviationScale(ScientificModel):
    """Fixed SD, or PC prior P(SD > sigma) = tail."""

    sigma: float = Field(gt=0)
    tail: float | None = Field(default=None, gt=0, lt=1)


class FamilyEffects(ScientificModel):
    """Independent varying intercept and/or varying effects of one observed term."""

    intercept: DeviationScale | None = None
    slope_variable: str | None = None
    slope: DeviationScale | None = None

    @model_validator(mode="after")
    def declared(self) -> Self:
        if (self.slope is None) != (self.slope_variable is None):
            raise ValueError("Specify both the slope and its predictor")
        if self.slope is None and self.intercept is None:
            raise ValueError("Choose at least one varying effect")
        return self


class SpatialSettings(ScientificModel):
    mesh_globe: int = Field(ge=1)
    range_km: float = Field(gt=0)
    range_probability: float = Field(gt=0, lt=1)
    sigma: float = Field(gt=0)
    sigma_probability: float = Field(gt=0, lt=1)
    point_role: Literal["society", "language"]


def _encode(declaration, raw):
    if isinstance(declaration, GaussianIdentity):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
            raise ValueError("Expected a finite Gaussian outcome in the declared unit")
        return raw
    codes = (
        declaration.codes
        if isinstance(declaration, BernoulliLogit)
        else {code: i for i, code in enumerate(declaration.levels, 1)}
    )
    if raw not in codes:
        raise ValueError(f"Undeclared source code {raw!r} for {declaration.variable_id}")
    return codes[raw]


def freeze_language_outcome(declaration, outcomes, language_keys):
    """Encode source values on the exact language axis shared by all model components."""
    keys = list(language_keys)
    values = [outcomes[k] for k in keys]
    return dict(
        outcome=declaration.model_dump(),
        language_keys=keys,
        source_outcomes=values,
        y=[_encode(declaration, value) for value in values],
    )


def _likelihood_settings(outcome, hyper):
    """Resolve fixed internal coordinates before assessing location identifiability."""
    if hyper is None or hyper == {}:
        return None, False
    if not isinstance(hyper, dict):
        raise ValueError("Supply named likelihood hyperparameters")
    if isinstance(outcome, GaussianIdentity):
        if len(hyper) != 1 or not set(hyper) <= {"prec", "theta1", "log precision"}:
            raise ValueError("Specify Gaussian log precision once as prec, theta1 or log precision")
        hyper = {"prec": next(iter(hyper.values()))}
    elif isinstance(outcome, OrdinalLogit):
        names = {f"theta{i}" for i in range(1, len(outcome.levels))}
        if not set(hyper) <= names:
            raise ValueError("Ordinal coordinates must match the declared cutpoints")
    else:
        raise ValueError("Bernoulli logit has no likelihood hyperparameters")
    fixed = set()
    for name, spec in hyper.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("fixed", False), bool):
            raise ValueError("Supply a hyperparameter mapping with a boolean fixed flag")
        if spec.get("fixed"):
            value = spec.get("initial")
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError("Declare a finite fixed initial value on the internal scale")
            fixed.add(name)
    if isinstance(outcome, OrdinalLogit) and fixed and fixed != names:
        raise ValueError("INLA POM requires all cutpoints fixed or all free")
    return hyper, bool(fixed)


def freeze_regression_input(
    path,
    *,
    outcome,
    outcomes,
    terms,
    rows,
    intercept_prior=None,
    decomposition=None,
    family_roots=None,
    phylogeny=None,
    language_references=None,
    spatial=None,
    coordinates=None,
    bm_hyper=None,
    likelihood_hyper=None,
    contribution_weights=None,
    exposure_basis=None,
    family_effects=None,
):
    """Write a new JSON snapshot. Outcomes and optional references are keyed by language.
    Coordinates are keyed by (language, society) for society points or language for language
    points. Supply eligible predictor contributions. Missing outcomes leave before X scaling.
    """
    outcome = TypeAdapter(Outcome).validate_python(outcome)
    likelihood_hyper, fixed = _likelihood_settings(outcome, likelihood_hyper)
    rows = sorted(
        rows,
        key=lambda r: (
            r["language_object_key"],
            r.get("society_object_key") is not None,
            r.get("society_object_key") or "",
        ),
    )
    candidates = sorted({r["language_object_key"] for r in rows})
    available = {k for k in candidates if outcomes.get(k) is not None}
    kept = [r for r in rows if r["language_object_key"] in available]
    result = build_predictors(
        terms,
        kept,
        contribution_weights=contribution_weights,
        intercept_prior=intercept_prior,
        decomposition=decomposition,
        family_roots=family_roots,
        include_intercept=not isinstance(outcome, OrdinalLogit),
        free_threshold_location=isinstance(outcome, OrdinalLogit) and not fixed,
    )
    if result["issues"]:
        raise ValueError("; ".join(i.message for i in result["issues"]))
    design = result["design"]
    languages = design["language_keys"]
    keys = result["contribution_keys"]
    if exposure_basis is not None and (
        not isinstance(exposure_basis, str) or not exposure_basis.strip()
    ):
        raise ValueError("Explain the relation between the observations and the exposures")
    result.update(
        version="bayesian-regression-input-v1",
        **freeze_language_outcome(outcome, outcomes, languages),
        aggregation="joint_exposure",
        exposure_basis=exposure_basis,
        exposure_scale="linear_predictor",
        source_contribution_count=len(keys),
        outcome_observation_count=len(languages),
        weight_rule="equal_within_language"
        if contribution_weights is None
        else "relative_within_language",
        bm_hyper=bm_hyper,
        likelihood_hyper=likelihood_hyper,
        excluded_missing_outcome=[k for k in candidates if k not in available],
        family_roots=[family_roots[k] for k in languages] if family_roots is not None else None,
    )
    if family_effects is not None:
        settings = FamilyEffects.model_validate(family_effects)
        if not family_roots or not all(family_roots.get(k) for k in languages):
            raise ValueError("Classify the language rows before varying effects by family")
        if settings.slope_variable is not None and settings.slope_variable not in {
            term["variable_id"] for term in result["model_terms"]
        }:
            raise ValueError("The varying effect requires a declared predictor")
        result["family_effects"] = settings.model_dump(exclude_none=True)
    if (phylogeny is None) != (language_references is None):
        raise ValueError("Supply both the phylogeny and its language reference mapping")
    if phylogeny is not None:
        refs = [language_references[k] for k in languages]
        result["bm"] = foundation_bm_branch_basis(
            phylogeny, [{"phylogeny_reference_id": ref} for ref in refs]
        )
        result["bm"]["row_references"] = refs
    if (spatial is None) != (coordinates is None):
        raise ValueError("Supply both spatial settings and keyed coordinates")
    if spatial is not None:
        settings = SpatialSettings.model_validate(spatial)
        points = [coordinates[k if settings.point_role == "society" else k[0]] for k in keys]
        for lat, lon in points:
            numeric = all(
                isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
                for x in (lat, lon)
            )
            if not numeric or abs(lat) > 90:
                raise ValueError("Invalid latitude or longitude in degrees")
        result["spatial"] = dict(settings=settings.model_dump(), points=points)
    # Publish the entire snapshot atomically without replacing an earlier freeze.
    path = Path(path)
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as staged:
        try:
            json.dump(result, staged, allow_nan=False, ensure_ascii=False)
            staged.close()
            os.link(staged.name, path)
        finally:
            Path(staged.name).unlink(missing_ok=True)
    return path


def compare_regression_inputs(before, after):
    """Report observed differences between two loaded freezes, without inferring a cause.

    A match here describes input data and settings only. The event, profiles,
    standardization and estimand used in the result still need their own comparison.
    """

    def indexed(data):
        keys = list(data["language_keys"])
        design = data["design"]
        if keys != design["language_keys"] or len(keys) != len(set(keys)):
            raise ValueError("Align each outcome and design row by one language key")
        outcomes = dict(
            zip(keys, zip(data["source_outcomes"], data["y"], strict=True), strict=True)
        )
        links = list(map(tuple, data["contribution_keys"]))
        if len(set(links)) != len(links) or {k[0] for k in links} != set(keys):
            raise ValueError("Identify each contribution once on the observed language axis")
        return (
            outcomes,
            dict(zip(links, data["weights"], strict=True)),
            dict(zip(links, design["matrix"], strict=True)),
        )

    def compare(a, b):
        return {
            "removed": [k for k in a if k not in b],
            "added": [k for k in b if k not in a],
            "changed": [k for k in a if k in b and a[k] != b[k]],
        }

    (y0, w0, x0), (y1, w1, x1) = map(indexed, (before, after))
    settings = {
        "outcome": ("outcome",),
        "aggregation": ("aggregation", "exposure_basis", "exposure_scale", "weight_rule"),
        "term_metadata": ("model_terms",),
        "likelihood_prior": ("likelihood_hyper",),
        "branch_basis": ("bm",),
        "branch_hyperparameters": ("bm_hyper",),
        "family_roots": ("family_roots",),
        "family_effects": ("family_effects",),
    }
    differences = [
        label
        for label, fields in settings.items()
        if any(before.get(k) != after.get(k) for k in fields)
    ]
    for field in ("settings", "points"):
        if (before.get("spatial") or {}).get(field) != (after.get("spatial") or {}).get(field):
            differences.append("spatial_" + field)
    d0, d1 = before["design"], after["design"]
    for label, k in (
        ("columns", "columns"),
        ("family_decomposition", "family_decomposition"),
        ("coefficient_mean", "prior_mean"),
        ("coefficient_covariance", "prior_covariance"),
    ):
        if d0[k] != d1[k]:
            differences.append(label)
    return dict(
        outcomes=compare(y0, y1),
        contributions=compare(w0, w1),
        changed_design_rows=compare(x0, x1)["changed"] if d0["columns"] == d1["columns"] else None,
        settings_changed=differences,
    )
