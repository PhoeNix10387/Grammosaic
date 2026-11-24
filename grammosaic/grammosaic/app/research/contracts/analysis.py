"""Shared explicit relationship target; browsing alone does not choose a discussion."""

from typing import Literal

from pydantic import Field, model_validator

from grammosaic.platform.contracts import Model


class RelationshipFocus(Model):
    analysis_contract: Literal["wide-additive-binary-relationship-v3",]
    analysis_plan: str = Field(min_length=1)
    analysis_revision: int = Field(ge=1, strict=True)
    analysis_input_job: str | None = None
    analysis_input_id: str | None = None
    analysis_result: str | None = None
    analysis_content_result_id: str | None = None

    @model_validator(mode="after")
    def complete_binding(self):
        for left, right in (
            (self.analysis_input_job, self.analysis_input_id),
            (self.analysis_result, self.analysis_content_result_id),
        ):
            if (left is None) != (right is None) or left == "" or right == "":
                raise ValueError("Relationship handles and content identities must be complete")
        if self.analysis_result is not None and self.analysis_input_job is None:
            raise ValueError("A relationship result requires its original input")
        return self
