"""Explicit scientific reading requests, independent of screen state."""

from typing import Literal

from pydantic import Field, field_validator

from grammosaic.app.preparations.read_requests import WidePageRequest
from grammosaic.app.relationships.inclusion_reads import InclusionMembersRequest
from grammosaic.platform.contracts import Model


class WideDiscussion(Model):
    kind: Literal["wide"] = "wide"
    preparation_job_id: str
    read: WidePageRequest
    row_ids: list[str] | None = Field(default=None, min_length=1)

    @field_validator("row_ids")
    @classmethod
    def unique_members(cls, value):
        if value is not None and (
            len(value) != len(set(value)) or any(not k.strip() for k in value)
        ):
            raise ValueError("Original row IDs must be nonempty and unique")
        return value


class InclusionDiscussion(Model):
    kind: Literal["inclusion"] = "inclusion"
    job_id: str
    read: InclusionMembersRequest
    prediction_kind: Literal["prior", "posterior"] | None = None
