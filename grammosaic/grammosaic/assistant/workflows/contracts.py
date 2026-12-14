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


class LookupObject(Model):
    field: Literal["name", "iso639_3", "glottocode", "source_id"]
    value: str = Field(min_length=1)


class VariableRead(Model):
    ids: list[str] = Field(min_length=1)
    lookup_objects: list[LookupObject] = Field(
        default_factory=list,
        description="For a named sample, resolve each requested name (source spelling) or supplied "
        "ISO/Glottocode to candidate source row keys alongside the table layout. ISO resolution "
        "uses linked source identities even when the native ISO field is empty. Keep ambiguous "
        "and unmatched objects distinct. Implies for_table.",
    )
    for_table: bool = Field(
        default=False,
        description="For a source-row lookup or saved table, request the native table directory "
        "together with the definitions and open the available table execution contract.",
    )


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
    reason: str = Field(min_length=1, description="What uncertainty in the current evidence motivates this choice, in plain language.")
    consequence: str | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="When consequential, say how possible outcomes would affect the explanation or where this route stops. Make a change of phenomenon visible here. Avoid repeating the reason.",
    )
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
