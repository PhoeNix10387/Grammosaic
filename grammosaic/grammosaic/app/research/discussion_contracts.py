"""Exact visual reading captured for a new assistant task, independent of later browsing."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, field_validator

from grammosaic.app.preparations.wide_contracts import OwnedWidePage, OwnedWideSummary
from grammosaic.app.relationships.comparison import ModelComparisonRequest
from grammosaic.app.relationships.contracts import (
    OwnedInput,
    OwnedPredictiveReview,
    OwnedResult,
    PlanOut,
)
from grammosaic.app.relationships.inclusion_contracts import (
    OwnedInclusion,
    OwnedInclusionMembers,
    OwnedInclusionPredictive,
)
from grammosaic.app.report_contracts import ReportDiscussion
from grammosaic.app.research.contracts import Measurement
from grammosaic.app.research.contracts.data_discussions import InclusionDiscussion, WideDiscussion
from grammosaic.app.research.contracts.diagnostic_requests import (
    PredictiveDiscussion as PredictiveDiscussion,
)
from grammosaic.app.research.contracts.diagnostic_requests import (
    PredictiveGroupSelection as PredictiveGroupSelection,
)
from grammosaic.data.exploration.types import (
    CoverageSelection,
    DescriptiveSampleSite,
    DescriptiveMissingPattern,
    ExplorationObservation,
    ExplorationQuery,
    ExplorationVariable,
    ReductionFit,
    TransformComparison,
)
from grammosaic.modeling.methods.additive_contracts import (
    CategoryProbabilityDifference,
    FamilyComparisonRead,
)
from grammosaic.modeling.methods.model_comparison import ModelComparison
from grammosaic.platform.contracts import Model
from grammosaic.app.research.contracts.analysis import RelationshipFocus
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.common_samples import CommonSampleView
from grammosaic.research.activities import Activity, ActivitySourceRef
from grammosaic.research.code import CodeRun
from grammosaic.research.code_views import CodeVisualSelection
from grammosaic.research.objects import (
    LiteratureAddress,
    CodeReference,
    CodeTableSelection,
    ExplorationReference,
    LiteratureMaterial,
    Material,
    ResearchExplorationQuery,
    ResearchPathReference,
    TrialContent,
    VisualizationReference,
    WorkspacePlan,
)
from grammosaic.research.objects import ExplorationReading as ExplorationReading
from grammosaic.research.objects import ResultDiscussion as ResultDiscussion
from grammosaic.research.path import PathSelection
from grammosaic.research.visualizations import VisualizationSummary

DiscussionRequest = Annotated[
    ResultDiscussion | PredictiveDiscussion | WideDiscussion | InclusionDiscussion,
    Field(discriminator="kind"),
]


class SelectedResult(Model):
    scope: Literal["selection"] = "selection"
    id: str
    binding: RelationshipFocus
    value: dict[str, JsonValue]
    contrast: dict[str, JsonValue] | None = None
    outcome_reading: dict[str, JsonValue] | None = None


class ResultDiscussionSnapshot(Model):
    kind: Literal["result"] = "result"
    request: ResultDiscussion
    value: SelectedResult | OwnedResult
    family_comparison: FamilyComparisonRead | None = None
    category_differences: list[CategoryProbabilityDifference] | None = None
    changes_scope: Literal[False] = False


class PredictiveDiscussionSnapshot(Model):
    kind: Literal["predictive"] = "predictive"
    request: PredictiveDiscussion
    value: OwnedPredictiveReview
    selected_group_index: int | None = None
    selected_check_id: str | None = None
    changes_scope: Literal[False] = False
    target: dict | None = None


class WideDiscussionSnapshot(Model):
    kind: Literal["wide"] = "wide"
    request: WideDiscussion
    value: OwnedWideSummary
    members: OwnedWidePage
    summary_scope: Literal["query"] = "query"
    changes_scope: Literal[False] = False


class InclusionDiscussionSnapshot(Model):
    kind: Literal["inclusion"] = "inclusion"
    request: InclusionDiscussion
    value: OwnedInclusion
    members: OwnedInclusionMembers
    predictive: OwnedInclusionPredictive | None = None
    changes_scope: Literal[False] = False


DiscussionSnapshot = Annotated[
    ResultDiscussionSnapshot
    | PredictiveDiscussionSnapshot
    | WideDiscussionSnapshot
    | InclusionDiscussionSnapshot,
    Field(discriminator="kind"),
]


class VariableReference(Model):
    kind: Literal["variable"] = "variable"
    measurement: Measurement
    concept: str | None = None


class MaterialReference(Model):
    kind: Literal["material"] = "material"
    material_id: str = Field(min_length=1)
    concept: str | None = None


class MaterialSnapshot(Model):
    kind: Literal["material"] = "material"
    request: MaterialReference
    value: Material
    measurement_reading: dict[str, JsonValue]


class PlanReference(Model):
    kind: Literal["plan"] = "plan"
    plan_id: str = Field(min_length=1)


class ResearchPathSnapshot(Model):
    kind: Literal["research_path"] = "research_path"
    request: ResearchPathReference
    value: PathSelection


class ActivityReference(Model):
    kind: Literal["activity"] = "activity"
    activity_id: str | None = Field(default=None, min_length=1)
    source: ActivitySourceRef | None = None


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


class TrialReference(Model):
    kind: Literal["trial"] = "trial"
    draft: TrialContent


class TrialSnapshot(Model):
    measurement_readings: dict[str, dict[str, JsonValue]] = Field(default_factory=dict)
    kind: Literal["trial"] = "trial"
    request: TrialReference
    value: TrialContent
    materials: list[Material]
    read_query: ResearchExplorationQuery | None = None


class InputReference(Model):
    kind: Literal["input"] = "input"
    input_job_id: str = Field(min_length=1)
    input_id: str = Field(min_length=1)


class InputSnapshot(Model):
    kind: Literal["input"] = "input"
    request: InputReference
    value: OwnedInput


class LiteratureReference(LiteratureAddress):
    kind: Literal["literature"] = "literature"


class LiteratureSnapshot(Model):
    kind: Literal["literature"] = "literature"
    request: LiteratureReference
    value: LiteratureMaterial


class SelectedCodeRun(Model):
    scope: Literal["selection"] = "selection"
    id: str
    title: str
    status: str
    artifacts: list[dict[str, JsonValue]]


class CodeSnapshot(Model):
    kind: Literal["code"] = "code"
    request: CodeReference
    value: SelectedCodeRun | CodeRun
    selection: CodeTableSelection | None = None
    visual_selection: CodeVisualSelection | None = None


class ReportReference(Model):
    kind: Literal["report"] = "report"
    report_id: str = Field(min_length=1)


class ComparisonReference(ModelComparisonRequest):
    kind: Literal["comparison"] = "comparison"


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


class ComparisonSnapshot(Model):
    kind: Literal["comparison"] = "comparison"
    request: ComparisonReference
    value: ModelComparison
    left: OwnedResult
    right: OwnedResult


class ReductionSnapshot(Model):
    kind: Literal["reduction"] = "reduction"
    request: ReductionReference
    value: ReductionFit


class CommonSampleReference(Model):
    sample_reading: SampleReading | None = Field(default=None, exclude_if=lambda v: v is None)
    kind: Literal["common_sample"] = "common_sample"
    sample_ref: str = Field(min_length=1)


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
    | ReportReference
    | ComparisonReference
    | ReductionReference
    | TransformReference
    | LiteratureReference
    | InputReference
    | VariableReference
    | MaterialReference
    | PlanReference
    | TrialReference
    | ExplorationReference
    | ResultDiscussion
    | PredictiveDiscussion
    | WideDiscussion
    | InclusionDiscussion,
    Field(discriminator="kind"),
]


class VariableSnapshot(Model):
    kind: Literal["variable"] = "variable"
    request: VariableReference
    value: Measurement


class PlanSnapshot(Model):
    kind: Literal["plan"] = "plan"
    request: PlanReference
    value: WorkspacePlan
    analysis_plan: PlanOut | None = None


class CoverageSelectionDetail(Model):
    selection: CoverageSelection
    group_label: str
    unit: Literal["language", "society"]
    count: int = Field(ge=0)


class ExplorationSelection(Model):
    """Exact originals; variable coverage describes the full original query."""

    coverage: CoverageSelectionDetail | None = None
    missing_pattern: DescriptiveMissingPattern | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    missing_diagnosis: dict[str, JsonValue] | None = Field(default=None, exclude_if=lambda v: v is None)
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
    materials: list[Material] = Field(default_factory=list)
    column_bindings: dict[str, str] = Field(default_factory=dict)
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
    | ReportSnapshot
    | ComparisonSnapshot
    | ReductionSnapshot
    | TransformSnapshot
    | LiteratureSnapshot
    | InputSnapshot
    | VariableSnapshot
    | MaterialSnapshot
    | PlanSnapshot
    | TrialSnapshot
    | ExplorationSnapshot
    | ResultDiscussionSnapshot
    | PredictiveDiscussionSnapshot
    | WideDiscussionSnapshot
    | InclusionDiscussionSnapshot,
    Field(discriminator="kind"),
]
