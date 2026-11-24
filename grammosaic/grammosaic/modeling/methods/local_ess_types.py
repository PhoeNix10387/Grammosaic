"""Application locations and contrast views for independently calculated ESS."""

from typing import Literal

from pydantic import Field, model_validator
from research_methods.models.binary import ess_types as scientific

from .relationship_types import ArtifactLocation, ContrastDefinition

ESSReason = scientific.ESSReason
LanguageESSPoint = scientific.LanguageESSPoint
ESSConditions = scientific.ESSConditions


class ESSValue(scientific.ESSValue):
    source: ArtifactLocation


class ContrastESS(ESSValue):
    definition: ContrastDefinition


class ParameterESS(ESSValue):
    parameter: str
    variable_id: str | None
    code_id: str | None
    role: Literal["global_intercept", "centered_category", "continuous_slope"]


class ConditionalLocalESS(scientific.ConditionalLocalESS):
    display_label: Literal["近似 ESS"] = "近似 ESS"
    input_id: str
    result_id: str
    estimates: list[ContrastESS]
    parameter_estimates: list[ParameterESS] = Field(default_factory=list)

    @model_validator(mode="after")
    def source_binding(self):
        for item in [*self.estimates, *self.parameter_estimates]:
            if (
                item.source.input_id != self.input_id
                or item.source.result_id != self.result_id
                or item.source.artifact != "ess"
            ):
                raise ValueError("ESS source differs from its original input/result")
        return self
