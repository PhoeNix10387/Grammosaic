"""Method-independent references to numerical results, their scope and support."""

import re
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
FieldName = Annotated[str, StringConstraints(pattern=r"\S")]
Index = Annotated[StrictInt, Field(ge=0)]
MemberKey = Annotated[str, StringConstraints(pattern=r"\S")]
Identity = MemberKey | Annotated[tuple[MemberKey, ...], Field(min_length=1)]
Scalar = str | int | float | bool | None


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Contribution(_Record):
    """One contributing record, with its analysis weight before normalization."""

    unit_key: Identity
    weight: float = Field(strict=True, gt=0)
    value: Scalar
    group: Scalar = None
    language_id: MemberKey | None = None
    assignment_key: MemberKey | None = None
    observation: Identity | None = None


class Calculation(_Record):
    """Script evidence about a point and its optional interval, saved separately."""

    statistic: dict[Text, Scalar] = Field(min_length=1)
    members: list[Contribution]
    interval: dict[Text, Scalar] | None = Field(default=None, min_length=1)
    randomness: dict[Text, Scalar] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({member.unit_key for member in self.members}) != len(self.members):
            raise ValueError("Each contributing record needs a distinct unit_key.")
        return self


class Part(_Record):
    """A saved file, original CSV records or a JSON Pointer. Absent run_id means here."""

    file: Text
    run_id: Text | None = None
    rows: list[Index] | None = Field(default=None, min_length=1)
    pointer: str | None = None

    @model_validator(mode="after")
    def location(self) -> Self:
        if self.rows is not None and (
            not self.file.lower().endswith(".csv")
            or self.pointer is not None
            or len(set(self.rows)) != len(self.rows)
        ):
            raise ValueError("Use distinct zero-based CSV record indices after the header.")
        if self.pointer is not None and (
            not self.file.lower().endswith(".json")
            or self.pointer
            and not self.pointer.startswith("/")
            or re.search(r"~(?![01])", self.pointer)
        ):
            raise ValueError("Use a JSON Pointer with ~0 and ~1 escapes.")
        return self


class Relation(_Record):
    """Where to inspect members, an alternative estimate, draws, a figure or another basis."""

    role: Text
    source: Part
    note: Text | None = None


class Diagnostic(_Record):
    affects: Literal["point", "interval", "membership", "prediction", "calculation", "unknown"]
    message: Text
    severity: Literal["note", "warning", "error"] = "warning"
    source: Part | None = None


class MethodReference(_Record):
    citation: Text
    url: Text
    supports: Text


class Result(_Record):
    """A named object or quantity. Field names map meanings to the original record."""

    key: Text
    label: Text
    kind: Text
    source: Part
    fields: dict[Text, FieldName] = Field(default_factory=dict)
    labels: dict[Text, Text] | None = None
    unit: Text | None = None
    target: Text | None = None
    contrast: Text | None = None
    focal: Text | None = None
    reference: Text | None = None
    weighting: Text | None = None
    method: Text | None = None
    interval_method: Text | None = None
    point_status: (
        Literal["reported", "no_finite_estimate", "not_converged", "not_estimable", "unknown"]
        | None
    ) = None
    interval_status: (
        Literal["reported", "unsupported", "unavailable", "not_requested", "unknown"] | None
    ) = None
    scope: Text | None = None
    relations: list[Relation] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    references: list[MethodReference] = Field(default_factory=list)


class ResultSet(_Record):
    """A reading of existing artifacts. Unassigned messages stay at run level."""

    title: Text
    items: list[Result] = Field(min_length=1)
    unassigned: list[Diagnostic] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({entry.key for entry in self.items}) != len(self.items):
            raise ValueError("Each result in one set needs a distinct key.")
        return self


def save_results(path: str | Path, *, title: str, items, unassigned=()) -> ResultSet:
    """Write a description only. Arrays, fitted objects and tables stay in their files."""
    record = ResultSet(title=title, items=list(items), unassigned=list(unassigned))
    Path(path).write_text(record.model_dump_json(exclude_none=True), encoding="utf-8")
    return record
