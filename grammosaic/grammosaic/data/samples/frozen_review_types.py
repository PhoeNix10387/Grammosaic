"""Current single-wide identities, groups, code options and public issues."""

from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from grammosaic.platform.contracts import Model


class ReviewModel(Model):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class GroupScope(Model):
    excluded_family_roots: list[str] | None = None
    excluded_society_areas: list[str] | None = None
    glottocodes: list[str] | None = None
    family_roots: list[str] | None = None
    society_areas: list[str] | None = None


class RequestIntent(ReviewModel):
    mode: Literal["unknown", "automatic", "explicit", "not_applicable"] = "unknown"
    society_collection_id: str | None = None

    @model_validator(mode="after")
    def consistent(self):
        if (self.mode == "explicit") != (self.society_collection_id is not None):
            raise ValueError("Only an explicit original request has a requested collection")
        return self


class FrozenLocation(ReviewModel):
    source_preparation_id: str
    catalog_context_id: str | None = None
    artifact: Literal["preparation", "catalog"]
    pointer: str = Field(pattern=r"^/")


class PublicIssue(ReviewModel):
    code: str
    stage: str
    category: Literal["binding", "method", "support", "source_conflict", "context"]
    message: str
    unit: str
    reference: str
    affected_count: int | None = Field(default=None, ge=0)
    locations: list[FrozenLocation] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    responsibility: Literal["host", "researcher", "data_modeling"]


class FrozenBinding(ReviewModel):
    version: Literal["frozen-preparation-binding-v1"] = "frozen-preparation-binding-v1"
    source_preparation_id: str
    source_version: str
    population_id: str | None
    matching_id: str | None
    catalog_context_id: str | None
    request: RequestIntent
    actual_society_collection_id: str | None
    actual_society_collection_name: str | None
    selection_method: str | None
    state: Literal["verified", "incomplete", "conflict"]
    evidence: list[FrozenLocation]
    issues: list[PublicIssue]


class GroupOption(ReviewModel):
    key: str
    label: str | None
    dimension: Literal["family_roots", "society_areas"]
    role: Literal["language", "society"]
    catalog_members: int = Field(ge=0)


class CodeOption(ReviewModel):
    variable_id: str
    code_id: str
    label: str | None
    definition: str | None
    semantic: str
    source: FrozenLocation


class PreparationOptions(ReviewModel):
    binding: FrozenBinding
    codes: list[CodeOption]
    groups: list[GroupOption]
    conditions: list[str]
