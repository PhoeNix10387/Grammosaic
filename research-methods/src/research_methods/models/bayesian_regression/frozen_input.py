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
    family_effects=None,
):
    """Write a new JSON snapshot. Outcomes and optional references are keyed by language.
    Coordinates are keyed by (language, society) for society points or language for language
    points. Supply eligible predictor contributions. Missing outcomes leave before X scaling.
    """
    outcome = TypeAdapter(Outcome).validate_python(outcome)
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
        free_threshold_location=isinstance(outcome, OrdinalLogit),
    )
    if result["issues"]:
        raise ValueError("; ".join(i.message for i in result["issues"]))
    design = result["design"]
    languages = design["language_keys"]
    keys = result["contribution_keys"]
    result.update(
        version="bayesian-regression-input-v1",
        **freeze_language_outcome(outcome, outcomes, languages),
        aggregation="joint_exposure",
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
            if not math.isfinite(lat) or abs(lat) > 90 or not math.isfinite(lon):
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
