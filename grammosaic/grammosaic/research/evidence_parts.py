"""Positions within one immutable original. A sample ID names membership, not a statistic."""

import json
from typing import Annotated, Literal

from pydantic import BeforeValidator, ConfigDict, Field, StrictInt, model_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_target import DesignUse
from grammosaic.research.estimate_contract import Allocation, EstimatePosition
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
    weighting: Allocation = "members"
    estimate: EstimatePosition | None = Field(default=None, exclude_if=lambda v: v is None)
    axes: SampleCoordinates | None = None
    cell: SampleCoordinates | None = None
    member_index: StrictInt | None = Field(default=None, ge=0)
    metric: str | None = None

    @model_validator(mode="after")
    def coordinates(self):
        if self.weighting == "equal_language_within_group" and not self.estimate:
            raise ValueError("Identify the grouping in estimate before weighting inside groups.")
        if (
            self.estimate and self.estimate.allocation_scope == "compared"
            and self.weighting != "equal_language"
        ):
            raise ValueError("Use equal_language to allocate across the compared groups.")
        if self.estimate and (
            self.audit or self.axes or self.cell or self.metric or self.member_index is not None
        ):
            raise ValueError("A comparison and a raw cell or observation are separate positions.")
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
            for k in ("axes", "cell", "member_index", "metric", "audit", "design", "estimate")
        )

    def title(self, sample="共同样本", *, exact=False):
        prefix = "仅精确匹配　" if exact else ""
        if self.audit:
            return prefix + ("样本核查的其余记录" if self.audit.complement else "样本核查选区")
        if self.estimate:
            spec = self.estimate
            weighting = {
                "members": "逐条计数",
                "equal_language": (
                    "两组并集内语言条目等权"
                    if spec.allocation_scope == "compared" else "全样本语言条目等权"
                ),
                "equal_language_within_group": "组内语言条目等权",
            }[self.weighting]
            part = {
                "reference": "参照组分母",
                "comparison": "比较组分母",
                "reference_event": "参照组分子",
                "comparison_event": "比较组分子",
                "other_group": "其他组",
                "shared_languages": "两组共有的语言条目",
                "repeated_languages": "两组中重复使用的语言条目",
                "removed": "退出的配对",
                "reweighted": "重分后权重改变的配对",
            }.get(spec.part, "两组比较")
            details = [weighting]
            if spec.retain_parent_weights:
                details.append("沿用原权重")
            if spec.search:
                details.append("查找 " + spec.search)
            if spec.parent_index is not None:
                details.append(f"原表第 {spec.parent_index + 1} 条")
            return prefix + part + "（" + "，".join(details) + "）"
        metric = {
            "row_proportion": "行内占比",
            "column_proportion": "列内占比",
            "joint_proportion": "全表占比",
        }.get(self.metric)
        if self.cell:
            sample = metric or "交叉表选格"
        if self.member_index is not None:
            sample += f"第 {self.member_index + 1} 条"
        rule = "（按语言条目等权）" if self.weighting == "equal_language" else ""
        return prefix + sample + rule


class ChartUpload(Model):
    """An original table, independent of the name under which it was mounted."""

    model_config = ConfigDict(frozen=True)
    file_id: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    filename: str = Field(min_length=1)

    def target(self, rows):
        from grammosaic.research.objects import RecordTarget

        return RecordTarget(kind="upload", id=self.file_id, version=self.sha256, row_indices=rows)


class ChartTable(Model):
    """Exactly one original, either an output or a verified upload."""

    run_id: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    artifact_name: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    upload: ChartUpload | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def original(self):
        if self.upload is None:
            if not self.run_id or not self.artifact_name:
                raise ValueError("Identify the original table by run and filename or by upload.")
        elif self.run_id is not None or self.artifact_name is not None:
            raise ValueError("An uploaded table is not a calculation artifact.")
        return self

    def table_key(self):
        return self.upload or (self.run_id, self.artifact_name)

    def target(self, rows):
        from grammosaic.research.objects import RecordTarget

        if self.upload:
            return self.upload.target(rows)
        return RecordTarget(kind="code", id=self.run_id, artifact_name=self.artifact_name,
                            row_indices=rows)


class ChartMemberFocus(ChartTable):
    """The selected records and their precise reference set in a chart's source."""

    row_indices: list[Annotated[StrictInt, Field(ge=0)]]
    role: Literal["numerator", "remainder", "denominator", "records", "excluded"]
    reference_rows: list[Annotated[StrictInt, Field(ge=0)]] | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description="Original records used as the denominator of a selected subgroup."
    )

    def key(self):
        # The order of a displayed list may differ without changing its membership.
        return (
            self.table_key(), self.role,
            tuple(sorted(self.row_indices)), tuple(sorted(self.reference_rows or ())),
        )

    def scope_rows(self):
        """A named denominator includes non-events. An implicit one requires the chart."""
        if self.reference_rows:
            return self.reference_rows
        if self.role in {"records", "denominator", "excluded"}:
            return self.row_indices
        return None

    def role_label(self):
        return {
            "numerator": "分子", "denominator": "完整分母",
            "remainder": "分母中的其余记录", "records": "所选记录", "excluded": "排除记录",
        }[self.role]

    def title(self):
        text = f"{self.role_label()} {len(self.row_indices)} 条"
        if self.reference_rows and self.role != "denominator":
            text += f"，参照 {len(self.reference_rows)} 条"
        return text


class SourceRecord(Model):
    """A source row before pairing or filtering, addressed within a frozen sample."""

    column_id: str = Field(min_length=1)
    object_key: str = Field(min_length=1)
    observation_id: str | None = Field(default=None, min_length=1)
    ordinal: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def identified(self):
        if self.observation_id is None and self.ordinal is None:
            raise ValueError("Select an original observation, not just its object.")
        return self


class EvidencePart(Model):
    source_record: SourceRecord | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description=(
            "For a frozen observation, id is the sample reference. Preserve the original "
            "column, object key, observation ID and ordinal."
        ),
    )
    member_focus: ChartMemberFocus | None = Field(default=None, exclude_if=lambda v: v is None)
    sample_reading: SampleReading | None = Field(default=None, exclude_if=lambda v: v is None)
    column: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    version: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    pointer: str | None = Field(default=None, pattern=r"^/", exclude_if=lambda v: v is None)

    def part(self):
        return {
            k: getattr(self, k) for k in EvidencePart.model_fields if getattr(self, k) is not None
        }

    def location_key(self) -> str:
        """Compare the same saved reading independently of the selection's display order."""
        data = self.model_dump(mode="json", exclude_none=True)
        address = data.get("location", data)
        for field in ("selection_ids", "row_indices"):
            if field in address:
                address[field].sort()
        focus = address.get("member_focus", {})
        for field in ("row_indices", "reference_rows"):
            if field in focus:
                focus[field].sort()
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
