"""Bind explicit research choices to real prepared source locations, without fitting."""

from typing import Annotated, Literal

from pydantic import Field, StrictInt, model_validator

from grammosaic.modeling.methods import additive_contracts as scientific
from grammosaic.modeling.methods.model_construction import NaturalScale, WeightedSD
from grammosaic.platform.contracts import Model


class DesignTerm(Model):
    variable_id: str
    representation_reason: str = Field(min_length=1)


class IndexDesignTerm(DesignTerm):
    kind: Literal["nominal", "ordinal"]
    code_ids: list[str] = Field(min_length=2)
    prior: scientific.CenteredIndexPrior
    ordered_code_ids: list[str] | None = None

    @model_validator(mode="after")
    def explicit_codes(self):
        if len(set(self.code_ids)) != len(self.code_ids):
            raise ValueError("Duplicate source category")
        if self.kind == "nominal" and self.ordered_code_ids is not None:
            raise ValueError("Nominal choices cannot impose an order")
        if self.kind == "ordinal" and (
            self.ordered_code_ids is None
            or len(self.ordered_code_ids) != len(self.code_ids)
            or set(self.ordered_code_ids) != set(self.code_ids)
        ):
            raise ValueError("Ordinal choices require each chosen source category in order")
        return self


class ContinuousDesignTerm(DesignTerm):
    kind: Literal["continuous"]
    transform: Literal["identity"] = "identity"
    unit: str = Field(min_length=1)
    scale: Annotated[WeightedSD | NaturalScale, Field(discriminator="kind")]
    prior: scientific.GaussianPrior


class ResearchDesign(Model):
    """Complete method choices, independent of a future preparation's identity."""

    y_id: str
    y_codes: dict[str, Annotated[StrictInt, Field(ge=0, le=1)]]
    society_collection_id: str | None
    terms: list[Annotated[IndexDesignTerm | ContinuousDesignTerm, Field(discriminator="kind")]] = (
        Field(default_factory=list)
    )
    intercept_prior: scientific.GaussianPrior
    scope: scientific.Scope
    parameters: scientific.DependenceParameters
    family_heterogeneity: scientific.FamilyHeterogeneity | None = None
    family_decomposition: scientific.FamilyDecomposition | None = None

    @model_validator(mode="after")
    def explicit_roles(self):
        ids = [term.variable_id for term in self.terms]
        if len(set(ids)) != len(ids) or self.y_id in ids:
            raise ValueError("Each variable has one explicit role")
        if (
            self.family_heterogeneity
            and self.family_heterogeneity.coefficient
            and self.family_heterogeneity.coefficient.focal_variable_id not in ids
        ):
            raise ValueError("Family focal variable must be a specified X")
        scientific.validate_family_decomposition(
            self.terms,
            self.family_decomposition,
            self.family_heterogeneity,
            allow_missing_focal=False,
        )
        if (self.parameters.spatial is not None) and self.society_collection_id is None:
            raise ValueError("Society SPDE requires a society collection")
        if len(self.y_codes) != 2 or set(self.y_codes.values()) != {0, 1}:
            raise ValueError("Choose two original Y codes and their binary mapping")
        return self


def bind_design(design: ResearchDesign, options):
    """Add original labels/locations only; preserve all actual analytical choices."""
    binding = options.value.binding
    measurements = {item.variable_id: item for item in options.measurements}
    if (
        design.society_collection_id is not None
        or design.parameters.spatial is not None
        or any(
            measurements[term.variable_id].variable.object_kind == "society"
            for term in design.terms
            if term.variable_id in measurements
        )
    ) and binding.actual_society_collection_id != design.society_collection_id:
        raise ValueError("Prepared society collection differs from the research design")
    codes = {
        (item.variable_id, item.code_id): item
        for item in options.value.codes
        if item.semantic == "substantive"
    }
    if design.y_id not in measurements or any(
        (design.y_id, code) not in codes for code in design.y_codes
    ):
        raise ValueError("Y mapping must use substantive codes in the actual preparation")
    terms = []
    for term in design.terms:
        if term.variable_id not in measurements:
            raise ValueError("Predictor is absent from the actual preparation")
        measurement = measurements[term.variable_id]
        if measurement.variable.object_kind == "society" and design.society_collection_id is None:
            raise ValueError("Society predictors require the actual society collection")
        source_type = measurement.variable.value_domain.declared_scale
        value = term.model_dump(mode="json")
        value.update(
            source=measurement.source.model_dump(mode="json"),
            source_declared_type=source_type,
            source_role=measurement.variable.object_kind,
        )
        if isinstance(term, IndexDesignTerm):
            selected = []
            for code in value.pop("code_ids"):
                actual = codes.get((term.variable_id, code))
                if actual is None:
                    raise ValueError("Predictor category is not an original substantive code")
                selected.append(
                    dict(
                        code_id=actual.code_id,
                        label=actual.label,
                        source=actual.source.model_dump(mode="json"),
                    )
                )
            value.update(
                levels=selected, order_source=value["source"] if term.kind == "ordinal" else None
            )
        terms.append(value)
    return scientific.Specification.model_validate(
        {
            **design.model_dump(mode="json"),
            "terms": terms,
            "source_preparation_id": binding.source_preparation_id,
            "observation_model": scientific.OBSERVATION_MODEL,
        }
    )
