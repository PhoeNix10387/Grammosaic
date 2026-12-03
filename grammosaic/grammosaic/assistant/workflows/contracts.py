"""Versioned research workflow artifacts. They confer no write or execution authority."""

from typing import Literal

from pydantic import Field, field_validator

from grammosaic.app.research.contracts import Measurement, Model
from grammosaic.app.research.discussion_contracts import ResearchObjectReference
from grammosaic.data.measurements.models import (
    ContentReference,
    Interpretation,
    MeasurementDefinition,
)


class VariableRead(Model):
    ids: list[str] = Field(min_length=1)


class DeliveryItem(Model):
    id: str
    description: str
    state: Literal["fulfilled", "missing", "blocked"]
    evidence_refs: list[str] = Field(default_factory=list)
    expected_ids: list[str] = Field(default_factory=list)
    read_ids: list[str] = Field(default_factory=list)
    missing_ids: list[str] = Field(default_factory=list)


class Delivery(Model):
    status: Literal["complete", "partial", "blocked"]
    items: list[DeliveryItem]


class NextStepText(Model):
    title: str = Field(min_length=1, description="Short name of the research choice")
    reason: str = Field(min_length=1, description="Which uncertainty this choice would resolve, in terms meaningful to the researcher")
    message: str = Field(
        min_length=1,
        max_length=20000,
        description="A short editable message the researcher can send to the assistant. Write from the researcher’s perspective and ask for one immediate action the assistant can take with the available materials. Keep rationale in reason and carry settings through saved context and references.",
    )

    @field_validator("title", "reason", "message")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Recommendation text cannot be blank")
        return value


class NextStepRecommendation(NextStepText):
    references: list[ResearchObjectReference] = Field(default_factory=list)


class QueryBranch(Model):
    id: str
    concept: str
    rationale: str
    queries: list[str] = Field(min_length=1)


class SearchPlan(Model):
    branches: list[QueryBranch] = Field(min_length=1)


class Candidate(Model):
    source_summary: str
    match_note: str
    data_gaps: list[str] = Field(default_factory=list)
    read_status: Literal["read", "unread", "unknown"] = "unknown"
    measurement: Measurement
    name: str
    database: str
    unit: str
    definition: str
    evidence_refs: list[str] = Field(default_factory=list)
    matched_queries: list[str] = Field(default_factory=list)
    card: dict = Field(default_factory=dict)
    measurement_definition: MeasurementDefinition | None = None
    measurement_ref: ContentReference | None = None
    interpretations: list[Interpretation] = Field(default_factory=list)
    interpretation_refs: list[ContentReference] = Field(default_factory=list)


PENDING_SCREENING_GAP = "Candidate screening not completed; these are recalled source cards"


class CandidateGroup(Model):
    branch: QueryBranch
    candidates: list[Candidate]
    adjacent_candidates: list[Candidate] = Field(default_factory=list)
    status: Literal["available", "no_matches", "partial", "unavailable"]
    gaps: list[str] = Field(default_factory=list)
