"""Positions within one immutable original. A sample ID names membership, not a statistic."""

from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StrictInt, model_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_target import DesignUse
from grammosaic.research.sample_filters import AuditPosition

# Tool calls and persisted messages use JSON arrays. Restore only the container,
# keeping strict validation of the two codes and their order in both directions.
SampleCoordinates = Annotated[
    tuple[str, str],
    BeforeValidator(lambda value: tuple(value) if isinstance(value, list) else value),
]


class SampleReading(Model):
    design: DesignUse | None = Field(default=None, exclude_if=lambda v: v is None)
    audit: AuditPosition | None = Field(default=None, exclude_if=lambda v: v is None)
    weighting: Literal["members", "equal_language"] = "members"
    axes: SampleCoordinates | None = None
    cell: SampleCoordinates | None = None
    member_index: StrictInt | None = Field(default=None, ge=0)
    metric: str | None = None

    @model_validator(mode="after")
    def coordinates(self):
        if self.audit is not None and (
            self.weighting != "members"
            or self.design
            or self.axes
            or self.cell
            or self.metric
            or self.member_index is not None
        ):
            raise ValueError(
                "A candidate selection counts original units before weighting a joint table."
            )
        if self.cell and not self.axes:
            raise ValueError("A table cell needs both frozen column IDs.")
        if self.member_index is not None and self.axes:
            raise ValueError("A member index addresses the full frozen population.")
        return self

    def includes(self, other: "SampleReading") -> bool:
        return self.weighting == other.weighting and all(
            getattr(self, k) is None or getattr(self, k) == getattr(other, k)
            for k in ("axes", "cell", "member_index", "metric", "audit", "design")
        )

    def title(self, sample="共同样本"):
        if self.audit:
            return "样本核查选区" + ("（其余对象）" if self.audit.complement else "")
        metric = {
            "row_proportion": "行内占比",
            "column_proportion": "列内占比",
            "joint_proportion": "全表占比",
        }.get(self.metric)
        if self.cell:
            sample = metric or "交叉表选格"
        if self.member_index is not None:
            sample += f"第 {self.member_index + 1} 条"
        return sample + ("（每种语言等权）" if self.weighting == "equal_language" else "")


class EvidencePart(Model):
    sample_reading: SampleReading | None = Field(default=None, exclude_if=lambda v: v is None)
    column: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    version: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    pointer: str | None = Field(default=None, pattern=r"^/", exclude_if=lambda v: v is None)

    def part(self):
        return {
            k: getattr(self, k) for k in EvidencePart.model_fields if getattr(self, k) is not None
        }
