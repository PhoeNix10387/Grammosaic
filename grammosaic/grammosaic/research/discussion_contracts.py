"""Exact visual reading captured for a new assistant task, independent of later browsing."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, StrictInt, field_validator, model_validator

from grammosaic.data.exploration.types import (
    CoverageSelection,
    DescriptiveCell,
    DescriptiveDistribution,
    DescriptiveMissingPattern,
    DescriptiveSampleSite,
    ExplorationObservation,
    ExplorationQuery,
    ExplorationVariable,
    ReductionFit,
    TransformComparison,
)
from grammosaic.data.measurements.models import ContentReference
from grammosaic.platform.contracts import Model
from grammosaic.research.activities import Activity, ActivitySourceRef
from grammosaic.research.code import CodeRun
from grammosaic.research.code_views import CodeVisualSelection
from grammosaic.research.common_samples import CommonSampleView
from grammosaic.research.evidence_parts import SampleReading, SourceRecord
from grammosaic.research.files import ResearchFile
from grammosaic.research.objects import (
    CodeReference,
    CodeTableSelection,
    ExplorationReference,
    LiteratureAddress,
    LiteratureMaterial,
    Material,
    Measurement,
    ProcessingDraftContent,
    ResearchExplorationQuery,
    ResearchPathReference,
    VisualizationReference,
)
from grammosaic.research.path import PathSelection
from grammosaic.research.projects import ProjectSummary
from grammosaic.research.report_contracts import ReportDiscussion
from grammosaic.research.visualizations import VisualizationSummary


class VariableReference(Model):
    kind: Literal["variable"] = "variable"
    measurement: Measurement
    concept: str | None = None


class MaterialReference(Model):
    kind: Literal["material"] = "material"
    material_id: str = Field(min_length=1)
    adoption_digest: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda value: value is None
    )
    concept: str | None = None


class MaterialSnapshot(Model):
    kind: Literal["material"] = "material"
    request: MaterialReference
    value: Material
    measurement_reading: dict[str, JsonValue]


class ResearchPathSnapshot(Model):
    kind: Literal["research_path"] = "research_path"
    request: ResearchPathReference
    value: PathSelection


class ActivityReference(Model):
    kind: Literal["activity"] = "activity"
    activity_id: str | None = Field(default=None, min_length=1)
    source: ActivitySourceRef | None = None
    excerpt: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description="Selected words of the cited message. Omit for the whole message.",
    )

    @model_validator(mode="after")
    def check_excerpt(self):
        if self.excerpt is not None and (
            not self.excerpt.strip() or not self.source or self.source.kind != "message"
        ):
            raise ValueError("只能摘录原消息中的非空文字。")
        return self


def is_quotation(reference):
    request = reference.get("request", reference)
    return (
        request.get("kind") == "activity"
        and (request.get("source") or {}).get("kind") == "message"
    )


def evidence_references(references):
    """Quoted speech never selects the speaker's original attachments."""
    return [ref for ref in references if not is_quotation(ref)]


class ActivityDiscussion(Model):
    activity: Activity | None = None
    record_ids: list[str] = Field(default_factory=list)
    source_ref: ActivitySourceRef | None = None
    source_title: str | None = None
    original_message: dict[str, JsonValue] | None = None
    original_references: list[dict[str, JsonValue]] = Field(default_factory=list)
    changes_scope: Literal[False] = False


class ActivitySnapshot(Model):
    kind: Literal["activity"] = "activity"
    request: ActivityReference
    value: ActivityDiscussion


class ProcessingDraftReference(Model):
    kind: Literal["processing_draft"] = "processing_draft"
    draft: ProcessingDraftContent


class ProcessingDraftSnapshot(Model):
    measurement_readings: dict[str, dict[str, JsonValue]] = Field(default_factory=dict)
    kind: Literal["processing_draft"] = "processing_draft"
    request: ProcessingDraftReference
    read_query: ResearchExplorationQuery | None = None


class LiteratureReference(LiteratureAddress):
    kind: Literal["literature"] = "literature"
    document_id: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    identity: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def pinned_passage(self):
        if (self.document_id is None) != (self.identity is None) or (
            self.identity and self.source_ref
        ):
            raise ValueError("A reading position requires an installed work, document and passage")
        return self


class LiteratureSnapshot(Model):
    kind: Literal["literature"] = "literature"
    request: LiteratureReference
    value: LiteratureMaterial


class ProjectReference(Model):
    kind: Literal["project"] = "project"
    project_id: str = Field(min_length=1)
    revision: str = Field(min_length=1)


class SelectedCodeRun(Model):
    scope: Literal["selection"] = "selection"
    id: str
    title: str
    status: str
    artifacts: list[dict[str, JsonValue]]
    project: ProjectReference | None = Field(default=None, exclude_if=lambda v: v is None)


class CodeSnapshot(Model):
    kind: Literal["code"] = "code"
    request: CodeReference
    value: SelectedCodeRun | CodeRun
    selection: CodeTableSelection | None = None
    visual_selection: CodeVisualSelection | None = None


class ProjectSnapshot(Model):
    kind: Literal["project"] = "project"
    request: ProjectReference
    value: ProjectSummary

    @model_validator(mode="after")
    def same_revision(self):
        if self.request.project_id != self.value.id or self.request.revision != self.value.revision:
            raise ValueError("项目与所引用的版本不一致。")
        return self


class UploadReference(Model):
    kind: Literal["upload"] = "upload"
    file_id: str = Field(min_length=1)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    sheet: str | None = Field(default=None, exclude_if=lambda value: value is None)
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None
    )
    column: str | None = Field(default=None, min_length=1, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def selected_records(self):
        if self.column and not self.row_indices:
            raise ValueError("A column needs selected records")
        if self.row_indices and (
            self.sheet is not None or len(set(self.row_indices)) != len(self.row_indices)
        ):
            raise ValueError("Use distinct records in a CSV or TSV original")
        return self


class UploadedTableHeader(Model):
    format: Literal["csv", "tsv", "xlsx"]
    columns: list[str]
    encoding: str | None = Field(default=None, exclude_if=lambda value: value is None)


class UploadSnapshot(Model):
    """The file identity is frozen. Its contents stay in the private store."""

    kind: Literal["upload"] = "upload"
    request: UploadReference
    value: ResearchFile
    header: UploadedTableHeader | None = Field(default=None, exclude_if=lambda value: value is None)


class ReportReference(Model):
    kind: Literal["report"] = "report"
    report_id: str = Field(min_length=1)


class ReductionReference(Model):
    kind: Literal["reduction"] = "reduction"
    calculation_id: str = Field(min_length=1)
    component_index: int | None = Field(default=None, ge=1)


class TransformReference(Model):
    kind: Literal["transform"] = "transform"
    variable_id: str = Field(min_length=1)
    input_variable_id: str | None = Field(default=None, min_length=1)
    object_keys: list[str] | None = Field(default=None, min_length=1)

    @field_validator("object_keys")
    @classmethod
    def unique_members(cls, value):
        if value is not None and (
            len(value) != len(set(value)) or any(not key.strip() for key in value)
        ):
            raise ValueError("Original object keys must be nonempty and unique")
        return value


class TransformSnapshot(Model):
    """Selected details with distributions over the complete saved product."""

    kind: Literal["transform"] = "transform"
    request: TransformReference
    value: TransformComparison
    rows_scope: Literal["selection", "none"]
    distribution_scope: Literal["saved_product"] = "saved_product"
    total_objects: int = Field(ge=0)
    changes_scope: Literal[False] = False


class ReportSnapshot(Model):
    kind: Literal["report"] = "report"
    request: ReportReference
    value: ReportDiscussion


class ReductionSnapshot(Model):
    kind: Literal["reduction"] = "reduction"
    request: ReductionReference
    value: ReductionFit


class CommonSampleReference(Model):
    sample_reading: SampleReading | None = Field(default=None, exclude_if=lambda v: v is None)
    source_record: SourceRecord | None = Field(default=None, exclude_if=lambda v: v is None)
    kind: Literal["common_sample"] = "common_sample"
    sample_ref: str = Field(min_length=1)

    @model_validator(mode="after")
    def source_scope(self):
        if self.source_record and self.sample_reading and self.sample_reading.audit is None:
            raise ValueError("引用原始记录时，请使用候选选区或单独引用这一条原始记录。")
        return self


class CommonSampleSnapshot(Model):
    kind: Literal["common_sample"] = "common_sample"
    request: CommonSampleReference
    value: CommonSampleView


ResearchObjectReference = Annotated[
    ActivityReference
    | CommonSampleReference
    | ResearchPathReference
    | VisualizationReference
    | CodeReference
    | UploadReference
    | ProjectReference
    | ReportReference
    | ReductionReference
    | TransformReference
    | LiteratureReference
    | VariableReference
    | MaterialReference
    | ProcessingDraftReference
    | ExplorationReference,
    Field(discriminator="kind"),
]


class VariableSnapshot(Model):
    kind: Literal["variable"] = "variable"
    request: VariableReference
    value: Measurement
    original_definition: ContentReference | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class CoverageSelectionDetail(Model):
    selection: CoverageSelection
    group_label: str
    unit: Literal["language", "society"]
    count: int = Field(ge=0)


class SelectionMatrix(Model):
    column_ids: list[str] = Field(min_length=2, max_length=2)
    total_weight: float
    row_totals: dict[str, float]
    column_totals: dict[str, float]
    cells: list[DescriptiveCell]


class SelectionScope(Model):
    matrix: SelectionMatrix | None = Field(default=None, exclude_if=lambda v: v is None)
    candidate_units: int
    common_units: int
    variables: list[DescriptiveDistribution]


class SelectionStatistics(Model):
    full: SelectionScope
    selected: SelectionScope
    remainder: SelectionScope | None = Field(default=None, exclude_if=lambda v: v is None)
    shared_objects: int


class ExplorationSelection(Model):
    """Exact originals; variable coverage describes the full original query."""

    statistics: SelectionStatistics | None = Field(default=None, exclude_if=lambda v: v is None)
    coverage: CoverageSelectionDetail | None = None
    missing_pattern: DescriptiveMissingPattern | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    missing_diagnosis: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    coverage_scope: Literal["query"] = "query"
    read_assets_id: str
    object_keys: list[str]
    variables: list[ExplorationVariable]
    observations: list[ExplorationObservation]
    # Full-query counting context; visualization references keep it at snapshot.sample.
    sample: dict[str, JsonValue] | None = None
    # None means no joint information was captured; [] is a known empty selection.
    sample_sites: list[DescriptiveSampleSite] | None = None


class ExplorationSnapshot(Model):
    measurement_readings: dict[str, dict[str, JsonValue]] = Field(default_factory=dict)
    read_query: ResearchExplorationQuery
    kind: Literal["exploration"] = "exploration"
    request: ExplorationReference
    value: ExplorationQuery
    members: ExplorationSelection | None = None


class VisualizationSnapshot(Model):
    kind: Literal["visualization"] = "visualization"
    request: VisualizationReference
    value: VisualizationSummary
    materials: list[Material]
    sample: dict[str, JsonValue]
    members: ExplorationSelection | None = None


ResearchObjectSnapshot = Annotated[
    ActivitySnapshot
    | CommonSampleSnapshot
    | ResearchPathSnapshot
    | VisualizationSnapshot
    | CodeSnapshot
    | UploadSnapshot
    | ProjectSnapshot
    | ReportSnapshot
    | ReductionSnapshot
    | TransformSnapshot
    | LiteratureSnapshot
    | VariableSnapshot
    | MaterialSnapshot
    | ProcessingDraftSnapshot
    | ExplorationSnapshot,
    Field(discriminator="kind"),
]
