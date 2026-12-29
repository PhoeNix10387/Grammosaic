"""Original reading and return positions for original documents, figures and code."""

from typing import Annotated, Literal

from pydantic import Field

from grammosaic.errors import ConflictError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import (
    CodeReference,
    Operation,
    VisualizationReference,
)


class ReferencePosition(Model):
    kind: Literal["reference"] = "reference"
    task_id: str = Field(min_length=1)
    reference: str = Field(min_length=1)
    scroll: float = Field(default=0, ge=0)


class CodePosition(CodeReference):
    scroll: float = Field(default=0, ge=0)


class VisualizationPosition(VisualizationReference):
    scroll: float = Field(default=0, ge=0)


class SourcePosition(Model):
    kind: Literal["source"] = "source"
    task_id: str = Field(min_length=1)
    reference: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    release: str = Field(min_length=1)
    identity: str | None = None
    mode: Literal["text", "pdf"] = "text"
    page: int = Field(default=1, ge=1)
    zoom: float = Field(default=1, ge=0.25, le=4)
    scroll: float = Field(default=0, ge=0)
    offset: int = Field(default=0, ge=0)


ReadingPosition = Annotated[
    ReferencePosition | SourcePosition | CodePosition | VisualizationPosition,
    Field(discriminator="kind"),
]


class ResearchContinuity(Model):
    version: Literal["research-continuity-v1"] = "research-continuity-v1"
    reading: ReadingPosition | None = None
    return_to: ReadingPosition | None = None


class ReportPlace(Model):
    """A position inside the exact HTML edition, independent of its viewport width."""

    report_id: str = Field(min_length=1)
    anchor: int = Field(default=-1, ge=-1)
    top: float = 0
    scroll: float = Field(default=0, ge=0)
    expanded: list[bool] = Field(default_factory=list)
    review: str | None = None


class DiscussionPlace(Model):
    task_id: str = Field(min_length=1)
    generation: int = Field(ge=1)


class WorkbenchPlace(Model):
    """Last active reading. An explicit continuity bookmark is a separate user choice."""

    report: ReportPlace | None = None
    discussion: DiscussionPlace | None = None
    reviewed_changes: list[str] = Field(default_factory=list, exclude_if=lambda values: not values)


class SaveContinuity(Operation):
    expected_view_version: int = Field(ge=1)
    continuity: ResearchContinuity


class ContinuityOut(Model):
    version: Literal["owned-research-continuity-v1"] = "owned-research-continuity-v1"
    research_id: str
    view_version: int
    value: ResearchContinuity


def preserve_view_continuity(existing_view, incoming_view, *, continuity_explicit):
    """Full-view writers cannot erase or mutate the dedicated reading state."""
    existing = existing_view.get("continuity")
    incoming = incoming_view.get("continuity")
    if continuity_explicit and incoming != existing:
        raise ConflictError("Use the dedicated continuity command to change important state")
    return {**incoming_view, "continuity": existing}
