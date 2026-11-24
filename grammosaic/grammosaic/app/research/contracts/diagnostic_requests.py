"""Original diagnostic reading targets shared by discussion and continuity."""

from typing import Literal

from pydantic import JsonValue, model_validator

from grammosaic.platform.contracts import Model


class PredictiveGroupSelection(Model):
    dimension: Literal["overall", "family", "society_area", "nominal_x"]
    variable_id: str | None = None
    value: JsonValue = None


class PredictiveDiscussion(Model):
    kind: Literal["predictive"]
    input_job_id: str
    input_id: str
    prediction_kind: Literal["prior", "posterior"]
    result_handle: str | None = None
    content_result_id: str | None = None
    group: PredictiveGroupSelection | None = None
    check_id: str | None = None

    @model_validator(mode="after")
    def original_result(self):
        if self.group is not None and self.check_id is not None:
            raise ValueError("Select a predictive group or a check, not both")
        if self.check_id is not None and not self.check_id.strip():
            raise ValueError("Predictive check identity must be nonempty")
        if self.prediction_kind == "prior":
            if self.result_handle is not None or self.content_result_id is not None:
                raise ValueError("Prior prediction binds only its input")
        elif not self.result_handle or not self.content_result_id:
            raise ValueError("Posterior prediction requires its original result")
        return self
