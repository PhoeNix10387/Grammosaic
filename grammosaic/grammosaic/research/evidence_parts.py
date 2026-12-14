"""Positions within one immutable original. A sample ID names membership, not a statistic."""

from typing import Literal

from pydantic import Field, StrictInt, model_validator

from grammosaic.platform.contracts import Model


class SampleReading(Model):
    weighting: Literal["members", "equal_language"] = "members"
    axes: tuple[str, str] | None = None
    cell: tuple[str, str] | None = None
    member_index: StrictInt | None = Field(default=None, ge=0)
    metric: str | None = None

    @model_validator(mode="after")
    def coordinates(self):
        if self.cell and not self.axes:
            raise ValueError("A table cell needs both frozen column IDs.")
        if self.member_index is not None and self.axes:
            raise ValueError("A member index addresses the full frozen population.")
        return self

    def includes(self, other: "SampleReading") -> bool:
        return self.weighting == other.weighting and all(
            getattr(self, k) is None or getattr(self, k) == getattr(other, k)
            for k in ("axes", "cell", "member_index", "metric")
        )


class EvidencePart(Model):
    sample_reading: SampleReading | None = Field(default=None, exclude_if=lambda v: v is None)
    column: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    version: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    pointer: str | None = Field(default=None, pattern=r"^/", exclude_if=lambda v: v is None)

    def part(self):
        return {
            k: getattr(self, k) for k in EvidencePart.model_fields if getattr(self, k) is not None
        }
