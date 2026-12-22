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


class VariableSelection(Model):
    ids: list[str] = Field(min_length=1)


class VariableRead(VariableSelection):
    lookup_objects: list[LookupObject] = Field(
        default_factory=list,
        description="Resolve names (source spelling) or identifiers to source objects. "
        "Each candidate has a direct read of the requested observations. "
        "ISO can come from linked records. "
        "Keep ambiguous and unmatched objects distinct.",
    )
    for_table: bool = Field(
        default=False,
        description="Set true to prepare an export or computation. Adds native table schemas "
        "and opens table execution when permitted. Leave false for reading records.",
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
    wait_groups: list[list[str]] = Field(default_factory=list, exclude_if=lambda groups: not groups)


class ComparisonSketch(Model):
    scope: str = Field(
        min_length=1,
        description="Who or what enters this comparison and which cases it leaves out.",
    )
    groups: list[str] = Field(
        default_factory=list,
        description=(
            "Optional conceptual group names for this question, without counts. Omit if not useful."
        ),
    )
    from_group: str | None = Field(
        default=None,
        description=(
            "If this comparison focuses on one group of another option, copy that group name here."
        ),
    )
    preferred: bool = Field(
        default=False, description="Highlight a recommendation without changing the order."
    )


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
        description=(
            "An editable first-person request for one action within the researcher's "
            "current instructions. Preserve limits such as discussion only. Carry "
            "settings through saved context and references."
        ),
    )
    sketch: ComparisonSketch | None = Field(default=None, exclude_if=lambda value: value is None)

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
    definition_status: Literal["unread", "codes_only", "definition", "source_text"] = "unread"
    applicability: str | None = None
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
