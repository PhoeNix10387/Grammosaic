"""Editable research objects, distinct from the inputs of an actual calculation."""

from typing import Annotated, Literal

from pydantic import (
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    ValidationError,
    field_validator,
    model_validator,
)

from grammosaic.research.evidence_parts import EvidencePart
from grammosaic.app.relationships.design import (
    ResearchDesign,
)
from grammosaic.data.exploration.types import (
    CoverageSelection,
    ExplorationQuery,
    ProductMethod,
    ReductionMethod,
    TransformDraft,
)
from grammosaic.data.measurements.models import ContentReference
from grammosaic.errors import ConflictError
from grammosaic.modeling.methods import additive_contracts as scientific
from grammosaic.modeling.methods.model_construction import WeightedSD
from grammosaic.platform.contracts import Model
from grammosaic.research.operation_basis import OperationBasis

VisualizationView = Literal["linked", "map", "phylogeny", "missing", "sample"]


class Operation(Model):
    operation_id: str = Field(min_length=8, max_length=80)


class Measurement(Model):
    id: str
    sha256: str


class LanguageMaterialScope(Model):
    kind: Literal["language"] = "language"
    family_roots: list[str] | None = None
    excluded_family_roots: list[str] = Field(default_factory=list)


class SocietyMaterialScope(Model):
    kind: Literal["society"] = "society"
    society_areas: list[str] | None = None
    excluded_society_areas: list[str] = Field(default_factory=list)


MaterialScope = Annotated[LanguageMaterialScope | SocietyMaterialScope, Field(discriminator="kind")]


class MaterialContent(Model):
    included_codes: list[JsonValue] | None = None
    measurement: Measurement
    name: str = Field(min_length=1)
    scope: MaterialScope
    adoption: ContentReference | None = None


class Material(MaterialContent):
    id: str = Field(min_length=1)


class CategoryDifferenceCell(Model):
    from_code_id: str = Field(min_length=1)
    to_code_id: str = Field(min_length=1)


class CategoryDifferenceSelection(Model):
    variable_id: str = Field(min_length=1)
    cells: list[CategoryDifferenceCell] = Field(min_length=1)

    @model_validator(mode="after")
    def directed_cells(self):
        pairs = {(cell.from_code_id, cell.to_code_id) for cell in self.cells}
        if len(pairs) != len(self.cells) or any(source == target for source, target in pairs):
            raise ValueError("Selected cells must be distinct directed category differences")
        return self


class ResultDiscussion(Model):
    kind: Literal["result"]
    result_handle: str
    input_id: str
    content_result_id: str
    contrast_index: int | None = Field(default=None, ge=0)
    family_comparison: scientific.FamilyComparisonRequest | None = None
    category_difference_selection: CategoryDifferenceSelection | None = None

    @model_validator(mode="after")
    def one_relationship(self):
        if sum(
            selection is not None
            for selection in (
                self.contrast_index, self.family_comparison, self.category_difference_selection
            )
        ) > 1:
            raise ValueError("Select one result reading")
        return self


class ChoiceOrigin(Model):
    actor: Literal["user", "assistant"]
    task_id: str | None = None
    message_event_id: int | None = None


class ResearchTarget(Model):
    """An existing research object to which guidance or delegated work applies."""

    kind: Literal["material", "plan", "trial"]
    id: str = Field(min_length=1)


RecordKind = Literal[
        "code",
        "visualization",
        "result",
        "plan",
        "analysis",
        "material",
        "trial",
        "task",
        "report",
        "job",
        "preparation",
        "reduction",
        "common_sample",
    ]


class RecordTarget(EvidencePart):
    """Actual saved work or material discussed by a research record."""

    kind: RecordKind | Literal["record", "message", "measurement", "passage", "observation", "input", "inquiry"]
    id: str = Field(min_length=1)
    artifact_name: str | None = None
    selection_ids: list[Annotated[str, Field(min_length=1)]] | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description="Optional exact mark IDs in this original native chart, from code.artifact(mark_query).",
    )

    row_indices: list[Annotated[StrictInt, Field(ge=0)]] | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
    )

    def overlaps(self, other: "RecordTarget") -> bool:
        """Whether two references share an addressed research object or part of it."""
        if (self.kind, self.id) != (other.kind, other.id):
            return False
        if self.kind == "code" and (self.pointer and other.artifact_name or other.pointer and self.artifact_name):
            return False
        if self.artifact_name and other.artifact_name and self.artifact_name != other.artifact_name:
            return False
        if self.version and other.version and self.version != other.version:
            return False
        if self.column and other.column and self.column != other.column:
            return False
        if self.pointer and other.pointer and not (
            (self.pointer + "/").startswith(other.pointer + "/")
            or (other.pointer + "/").startswith(self.pointer + "/")
        ):
            return False
        if self.sample_reading and other.sample_reading and not (
            self.sample_reading.includes(other.sample_reading)
            or other.sample_reading.includes(self.sample_reading)
        ):
            return False
        if self.row_indices and other.row_indices:
            return not set(self.row_indices).isdisjoint(other.row_indices)
        return (
            not self.selection_ids or not other.selection_ids
            or not set(self.selection_ids).isdisjoint(other.selection_ids)
        )

    def evidence_for(self, requested: "RecordTarget") -> bool:
        """A citation to a container cannot identify a particular file or mark inside it."""
        if requested.artifact_name and self.artifact_name != requested.artifact_name:
            return False
        if requested.version and requested.version != self.version:
            return False
        if requested.column and self.column != requested.column:
            return False
        if requested.pointer and (not self.pointer or not (self.pointer + "/").startswith(requested.pointer + "/")):
            return False
        if requested.sample_reading and (not self.sample_reading or not requested.sample_reading.includes(self.sample_reading)):
            return False
        if requested.row_indices and not self.row_indices:
            return False
        if requested.selection_ids and not self.selection_ids:
            return False
        return self.overlaps(requested)

    def covers(self, target: "RecordTarget") -> bool:
        return (self.evidence_for(target)
                and set(target.selection_ids or ()).issubset(self.selection_ids or ())
                and set(target.row_indices or ()).issubset(self.row_indices or ()))

    @model_validator(mode="after")
    def selected_marks(self):
        if self.kind == "code" and self.pointer and (self.pointer != "/stdout" or self.artifact_name):
            raise ValueError("Separate standard output from saved files.")
        if self.sample_reading and self.kind != "common_sample":
            raise ValueError("Sample coordinates require a frozen sample")
        if self.column and not self.row_indices:
            raise ValueError("A column addresses selected CSV records")
        if self.row_indices is not None and (
            self.kind != "code" or not (self.artifact_name or "").lower().endswith(".csv")
            or len(set(self.row_indices)) != len(self.row_indices)
        ):
            raise ValueError("Selected rows require distinct indices in the original CSV")
        if self.selection_ids is not None:
            if self.kind != "code" or not (self.artifact_name or "").endswith(".view.json"):
                raise ValueError("Selected marks require the original native chart file")
            if len(set(self.selection_ids)) != len(self.selection_ids):
                raise ValueError("Selected marks must be distinct")
        return self


class CodeLocation(Model):
    """An original saved file; indices address CSV records after its header."""

    run_id: str = Field(min_length=1)
    artifact_name: str | None = None
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] | None = Field(default=None, min_length=1)
    selection_ids: list[Annotated[str, Field(min_length=1)]] | None = Field(
        default=None, min_length=1
    )

    @model_validator(mode="after")
    def table_selection(self):
        if self.row_indices is not None:
            if not self.artifact_name:
                raise ValueError("Selected records require their original table")
            if len(set(self.row_indices)) != len(self.row_indices):
                raise ValueError("Selected records must be distinct")
        if self.selection_ids is not None:
            if not self.artifact_name or not self.artifact_name.endswith(".view.json"):
                raise ValueError("Visual selections require their original .view.json artifact")
            if self.row_indices is not None:
                raise ValueError("Select either visual objects or CSV records")
            if len(set(self.selection_ids)) != len(self.selection_ids):
                raise ValueError("Selected visual objects must be distinct")
        return self


class CodeReference(CodeLocation):
    kind: Literal["code"] = "code"


class CodeTableSelection(Model):
    columns: list[str]
    row_indices: list[int]
    rows: list[list[str]]


class SaveResearchGoal(Operation):
    expected_version: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=20000)


class MaterialExclusion(Model):
    kind: Literal["material", "measurement"]
    id: str = Field(min_length=1)
    reason: str
    origin: ChoiceOrigin


class ExcludeResearchObject(Operation):
    kind: Literal["material", "measurement"]
    id: str = Field(min_length=1)
    reason: str = ""


class RenameMaterial(Operation):
    name: str = Field(min_length=1, max_length=1000)


class PlanChoiceReason(Model):
    field: str
    variable_id: str | None = None
    reason: str
    evidence_refs: list[str] = Field(default_factory=list)
    origin: ChoiceOrigin


class PlanScope(Model):
    excluded_family_roots: list[str] | None = None
    excluded_society_areas: list[str] | None = None
    glottocodes: list[str] | None = None
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    family_roots: list[str] | None = None
    society_areas: list[str] | None = None


class PlanParameters(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    phylogeny: scientific.PhylogenyParameters | None = None
    spatial: scientific.SpatialParameters | None = None


class IndexPlanTerm(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    variable_id: str
    kind: Literal["nominal", "ordinal"]
    representation_reason: str = ""
    code_ids: list[str] = Field(default_factory=list)
    prior: scientific.CenteredIndexPrior | None = None
    ordered_code_ids: list[str] | None = None


class PlanGaussianPrior(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    version: Literal["independent-gaussian-v1"] = "independent-gaussian-v1"
    center: float | None = None
    sd: float | None = Field(default=None, gt=0)


class PlanNaturalScale(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    kind: Literal["natural_unit"]
    reference: float | None = None
    amount: float | None = Field(default=None, gt=0)
    unit: str | None = None


class ContinuousPlanTerm(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    variable_id: str
    kind: Literal["continuous"]
    representation_reason: str = ""
    transform: Literal["identity"] = "identity"
    unit: str | None = None
    scale: Annotated[WeightedSD | PlanNaturalScale, Field(discriminator="kind")] | None = None
    prior: PlanGaussianPrior | None = None


class PlanDefinition(Model):
    """Adopted choices; null/empty values mean not yet decided, never hidden defaults."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    y_id: str | None = None
    y_codes: dict[str, Annotated[StrictInt, Field(ge=0, le=1)]] = Field(default_factory=dict)
    society_collection_id: str | None = None
    terms: list[Annotated[IndexPlanTerm | ContinuousPlanTerm, Field(discriminator="kind")]] = Field(
        default_factory=list
    )
    intercept_prior: PlanGaussianPrior | None = None
    parameters: PlanParameters = Field(default_factory=PlanParameters)
    family_heterogeneity: scientific.FamilyHeterogeneity | None = None
    family_decomposition: scientific.FamilyDecomposition | None = None

    @model_validator(mode="after")
    def unique_roles(self):
        ids = [term.variable_id for term in self.terms]
        if len(ids) != len(set(ids)) or self.y_id in ids:
            raise ValueError("方案中每个变量只能采用一个角色")
        if not self.y_id and self.y_codes:
            raise ValueError("事件编码需要明确的 Y")
        scientific.validate_family_decomposition(
            self.terms,
            self.family_decomposition,
            self.family_heterogeneity,
            allow_missing_focal=True,
        )
        return self


class PlanObjective(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    kind: Literal["description", "association"] = "association"
    focus_variable_ids: list[str] = Field(default_factory=list)
    detail: str = ""


class PlanOutputs(Model):
    """Requested readings, not claims that a check has run or new numerical methods."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    interpretation_scale: Literal["probability", "log_odds"] = "probability"
    pairwise_contrasts: bool = True
    prior_predictive: bool = False
    posterior_predictive: bool = True
    ess: bool = True


class PlanContent(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    title: str = Field(default="新方案", min_length=1, max_length=200)
    question: str = Field(default="", max_length=20000)
    objective: PlanObjective = Field(default_factory=PlanObjective)
    variables: list[Material] = Field(default_factory=list)
    definition: PlanDefinition = Field(default_factory=PlanDefinition)
    outputs: PlanOutputs = Field(default_factory=PlanOutputs)


class WorkspacePlan(PlanContent):
    scope: PlanScope | None
    id: str
    version: int = Field(ge=1)
    preparation_job_id: str | None = None
    analysis_plan_id: str | None = None
    choice_reasons: list[PlanChoiceReason] = Field(default_factory=list)


class SaveWorkspacePlan(Operation, PlanContent):
    operation_basis: OperationBasis | None = None
    analysis_id: str | None = None
    expected_version: int | None = Field(default=None, ge=1)
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class PhylogenyUpdate(Model):
    field: Literal["phylogeny"]
    value: scientific.PhylogenyParameters | None


class SpatialUpdate(Model):
    field: Literal["spatial"]
    value: scientific.SpatialParameters | None


class FamilyHeterogeneityUpdate(Model):
    field: Literal["family_heterogeneity"]
    value: scientific.FamilyHeterogeneity | None


class FamilyDecompositionUpdate(Model):
    field: Literal["family_decomposition"]
    value: scientific.FamilyDecomposition | None


class DependenceRevisionBasis(Model):
    reason: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)


class UpdateWorkspacePlanDependence(Operation):
    plan_id: str = Field(min_length=1)
    expected_version: int = Field(ge=1)
    updates: list[
        Annotated[
            PhylogenyUpdate | SpatialUpdate | FamilyHeterogeneityUpdate | FamilyDecompositionUpdate,
            Field(discriminator="field"),
        ]
    ] = Field(min_length=1, max_length=4)
    rationale: DependenceRevisionBasis | None = None

    @model_validator(mode="after")
    def unique_fields(self):
        if len({update.field for update in self.updates}) != len(self.updates):
            raise ValueError("同一次修改中每种依赖配置只能出现一次")
        return self


def to_execution_design(
    definition: PlanDefinition, scope: PlanScope | None = None
) -> ResearchDesign:
    """Require complete method choices only at execution, without supplying defaults."""
    try:
        value = definition.model_dump(mode="json")
        value["scope"] = (scope or PlanScope()).model_dump(mode="json")
        return ResearchDesign.model_validate(value)
    except ValidationError as error:
        details = "；".join(
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in error.errors()
        )
        raise ConflictError("请补齐方案的方法选择后再构建模型输入：" + details) from error


class MethodReadiness(Model):
    complete: bool
    issues: list[str]
    meaning: str


def method_readiness(definition: PlanDefinition) -> dict:
    """Reuse execution validation without fitting, binding data, or rejecting a draft."""
    try:
        to_execution_design(definition)
    except ConflictError as error:
        cause = error.__cause__
        if not isinstance(cause, ValidationError):
            return {
                "complete": False,
                "issues": [str(error)],
                "meaning": "保存的选择尚未具备执行支持。",
            }
        issues = [
            f"{'.'.join(map(str, item['loc'])) or 'definition'}: {item['msg']}"
            for item in cause.errors()
        ]
    else:
        issues = []
    return {
        "complete": not issues,
        "issues": issues,
        "meaning": "仅检查当前方法设置是否完整；不证明样本支持、来源编码有效或科学适用性。",
    }


class AddBagVariables(Model):
    variables: list[Measurement] = Field(default_factory=list)
    material_ids: list[str] = Field(default_factory=list)
    restore_excluded: bool = False

    @model_validator(mode="after")
    def selected_materials(self):
        if not self.variables and not self.material_ids:
            raise ValueError("请选择测量或已保存材料")
        return self


class ResearchExplorationQuery(Model):
    """Select research materials; their saved scope determines the domain query."""

    variables: list[str] = Field(min_length=1, description="Selected saved material IDs (material.id).")
    input_materials: list[Material] | None = Field(default=None, description="Only supply exact working copies to preview changed adoptions; omit for shelf materials.")
    society_collection_id: str | None = Field(default=None, min_length=1)
    matching_language_source: Literal["grambank", "wals"] | None = None
    sample_variables: list[str] | None = Field(default=None, min_length=1)
    offset: int = Field(default=0, ge=0, strict=True)
    limit: int = Field(default=100, ge=1, le=1000, strict=True)

    @model_validator(mode="after")
    def bind_supplied_copies(self):
        if not self.input_materials:
            return self
        # The caller explicitly supplied these readings. A source ID can identify
        # one of those copies only when exactly one reading of that source exists.
        material_ids = {m.id for m in self.input_materials}
        by_measurement = {}
        for material in self.input_materials:
            by_measurement.setdefault(material.measurement.id, set()).add(material.id)

        def selected_id(identifier):
            if identifier in material_ids or identifier not in by_measurement:
                return identifier
            matches = by_measurement[identifier]
            if len(matches) != 1:
                raise ValueError(f"Choose the intended material ID for {identifier}: {sorted(matches)}")
            return next(iter(matches))

        self.variables = [selected_id(i) for i in self.variables]
        if self.sample_variables is not None:
            self.sample_variables = [selected_id(i) for i in self.sample_variables]
        return self


class ResearchPathReference(Model):
    kind: Literal["research_path"] = "research_path"
    node_id: str | None = Field(default=None, min_length=1)
    edge_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def one_selection(self):
        if self.node_id is not None and self.edge_id is not None:
            raise ValueError("Choose a research node or a relationship, not both")
        return self


class ExplorationReading(Model):
    column_id: str | None = Field(default=None, min_length=1)
    view: Literal["distribution", "missing", "map", "table", "phylogeny"]
    variable_id: str | None = Field(default=None, min_length=1)


class ExplorationReference(Model):
    common_sample_ref: str | None = Field(default=None, exclude_if=lambda value: value is None)
    kind: Literal["exploration"] = "exploration"
    coverage: CoverageSelection | None = None
    missing_pattern: dict[str, str] | None = Field(default=None, exclude_if=lambda v: v is None)
    query: ResearchExplorationQuery
    selection_label: str | None = Field(
        default=None,
        description="Display label only; object_keys remain authoritative.",
    )
    object_keys: list[str] | None = Field(default=None, min_length=1)
    reading: ExplorationReading | None = None

    @field_validator("object_keys")
    @classmethod
    def unique_members(cls, value):
        if value is not None and (
            len(value) != len(set(value)) or any(not k.strip() for k in value)
        ):
            raise ValueError("Original object keys must be nonempty and unique")
        return value


class VisualizationReference(Model):
    kind: Literal["visualization"] = "visualization"
    visualization_id: str = Field(min_length=1)
    coverage: CoverageSelection | None = None
    missing_pattern: dict[str, str] | None = Field(default=None, exclude_if=lambda v: v is None)
    selection_label: str | None = Field(
        default=None,
        description="Display label only; object_keys remain authoritative.",
    )
    object_keys: list[str] | None = Field(default=None, min_length=1)
    reading: VisualizationView | None = None
    observation_material_id: str | None = Field(
        default=None,
        description=(
            "Observed saved material ID; __common__ for common availability; "
            "null uses saved coloring."
        ),
    )

    @field_validator("object_keys")
    @classmethod
    def unique_members(cls, value):
        if value is not None and (
            len(value) != len(set(value)) or any(not k.strip() for k in value)
        ):
            raise ValueError("Original object keys must be nonempty and unique")
        return value


GuidanceReference = Annotated[
    CodeReference | ResearchPathReference | ExplorationReference | VisualizationReference,
    Field(discriminator="kind"),
]


class RequirementRevision(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    version: int = Field(ge=1)
    text: str
    targets: list[ResearchTarget] = Field(default_factory=list)
    references: list[GuidanceReference] = Field(default_factory=list)
    origin: ChoiceOrigin
    recorder: ChoiceOrigin | None = None
    source_message: str | None = None
    source_message_event_id: int | None = None
    status: Literal["active", "withdrawn"] = "active"
    withdrawal_reason: str | None = None


class ResearchRequirement(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    id: str
    version: int
    text: str
    origin: ChoiceOrigin
    recorder: ChoiceOrigin | None = None
    source_message: str | None = None
    source_message_event_id: int | None = None
    targets: list[ResearchTarget] = Field(default_factory=list)
    references: list[GuidanceReference] = Field(default_factory=list)
    status: Literal["active", "withdrawn"] = "active"
    withdrawal_reason: str | None = None
    history: list[RequirementRevision] = Field(default_factory=list)


class SaveExploration(Model):
    query: ResearchExplorationQuery | None


class PlanOperation(Operation):
    expected_version: int = Field(ge=1)


class PrepareWorkspacePlan(PlanOperation):
    operation_basis: OperationBasis | None = None


class StartWorkspacePlan(PlanOperation):
    operation_basis: OperationBasis | None = None


class CompileWorkspacePlan(PlanOperation):
    pass


class TrialChoice(MaterialContent):
    id: str = Field(min_length=1)
    source_material_id: str | None = None
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class TrialFocus(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    variable_ids: list[str] = Field(default_factory=list)
    sample_variables: list[str] | None = None


class TrialContent(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    variables: list[TrialChoice] = Field(default_factory=list)
    focus: TrialFocus = Field(default_factory=TrialFocus)
    transform_draft: TransformDraft | None = None

    @model_validator(mode="after")
    def focus_members(self):
        ids = [item.id for item in self.variables]
        if len(ids) != len(set(ids)):
            raise ValueError("试验区变量不能重复")
        for selected in (self.focus.variable_ids, self.focus.sample_variables):
            if selected is not None and (
                len(selected) != len(set(selected)) or not set(selected) <= set(ids)
            ):
                raise ValueError("focus 必须引用试验区中的不重复变量")
        if self.focus.sample_variables is not None and not set(self.focus.variable_ids) <= set(
            self.focus.sample_variables
        ):
            raise ValueError("共同样本变量须包含所查看变量")
        if self.transform_draft and not set(self.transform_draft.input_variable_ids) <= set(ids):
            raise ValueError("加工草稿须引用试验区中的变量")
        return self


class ResearchTrial(TrialContent):
    id: str
    version: int = Field(ge=1)


class DiscardResearchTrial(Operation):
    expected_trial_version: int = Field(ge=1)


class SaveTrialMaterials(DiscardResearchTrial):
    operation_basis: OperationBasis | None = None
    item_ids: list[str] = Field(min_length=1)
    save_as_new: bool = False

    @field_validator("item_ids")
    @classmethod
    def unique_items(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("保存项目不能重复")
        return values


class TransformMaterials(Operation, TransformDraft):
    """Input variable IDs are saved research material IDs, in scientific input order."""

    input_materials: list[Material] | None = None
    operation_basis: OperationBasis | None = None


class ScopeMaterials(Operation):
    operation_basis: OperationBasis | None = None
    material_ids: list[str] = Field(min_length=1)
    scope: MaterialScope
    save_as_new: bool = False
    input_materials: list[Material] | None = None

    @field_validator("material_ids")
    @classmethod
    def unique_materials(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Material IDs must be unique")
        return values


class SelectMaterialCategories(Operation):
    operation_basis: OperationBasis | None = None
    material_id: str = Field(min_length=1)
    included_codes: list[JsonValue] | None
    save_as_new: bool = False
    input_material: Material | None = None


class SelectMaterialReductionComponents(Operation):
    operation_basis: OperationBasis | None = None
    components: list[StrictInt] = Field(min_length=1)

    @field_validator("components")
    @classmethod
    def unique_components(cls, values):
        if len(set(values)) != len(values) or any(v < 1 for v in values):
            raise ValueError("Components must be distinct positive integers")
        return values


class ReductionOutput(Model):
    component: int
    measurement: Measurement


class ReductionSummary(Model):
    id: str
    name: str
    input_variable_ids: list[str]
    input_materials: list[MaterialContent]
    method: ReductionMethod
    component_count: int
    counts: dict[str, int]
    estimation_scope: ExplorationQuery | None
    outputs: list[ReductionOutput] = Field(default_factory=list)


class TransformSummary(Model):
    measurement: Measurement
    name: str
    definition: str | None = None
    input_variable_ids: list[str]
    input_materials: list[MaterialContent]
    method: ProductMethod
    fixed_parameters: dict | None
    estimation_status: Literal["estimated", "not_applicable", "not_declared"] = "not_declared"
    estimation_object_count: int | None = None
    application_object_count: int | None = None
    counts: dict
    estimation_scope: ExplorationQuery | None


class LiteratureAddress(Model):
    work_id: str | None = Field(default=None, min_length=1)
    release: str | None = Field(default=None, min_length=1)
    source_ref: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def source_location(self):
        if self.source_ref:
            if self.work_id is not None or self.release is not None:
                raise ValueError("Use source_ref or an installed work_id and release")
        elif not self.work_id or not self.release:
            raise ValueError("An installed work requires work_id and release")
        return self


class BibliographicFields(Model):
    title: str | None = Field(default=None, min_length=1)
    authors: list[str] | None = None
    year: int | None = None
    doi: str | None = None
    venue: str | None = None
    chapter: str | None = None
    pages: str | None = None


class CitationLocation(Model):
    """A reported position in a publication, separate from the acquired text range."""

    page_label: str | None = Field(default=None, description="Printed page or page range.")
    section: str | None = None
    table: str | None = None
    example: str | None = None


class OtherReading(Model):
    source_ref: str = Field(min_length=1)
    locator: CitationLocation | None = None


class AddLiterature(LiteratureAddress):
    metadata: BibliographicFields | None = Field(
        default=None, description="Set or correct fields of the cited work, not its container."
    )
    locator: CitationLocation | None = None
    other_readings: list[OtherReading] = Field(
        default_factory=list, description="Other exact selections of this same work only."
    )
    same_work_as: str | None = Field(
        default=None, description="Retained work_id or retained source_ref for the same work."
    )
    basis_refs: list[str] = Field(
        default_factory=list, description="Additional saved sources supporting the attribution."
    )
    reason: str | None = Field(
        default=None, description="Basis for correcting metadata or identifying the same work."
    )


class LiteratureReading(Model):
    source_id: str
    source_ref: str | None = None
    origin: Literal["library", "web", "upload"]
    url: str | None = None
    release: str | None = None
    document_id: str | None = None
    upload_id: str | None = None
    library_work_id: str | None = None
    scope: str
    received: dict[str, JsonValue]
    location: dict[str, JsonValue] = Field(default_factory=dict)
    locator: CitationLocation | None = None


class LiteratureRevision(Model):
    basis_refs: list[str]
    reason: str | None = None
    fields: dict[str, JsonValue]
    positions: dict[str, CitationLocation] = Field(default_factory=dict)


class LiteratureMaterial(Model):
    work_id: str
    release: str | None = None
    source_ref: str | None = None
    origin: Literal["library", "web", "upload"] = "library"
    url: str | None = None
    reading_scope: str | None = None
    document_id: str | None = None
    title: str
    authors: list
    year: int | None = None
    doi: str | None = None
    file_sha256: str | None = None
    readable: bool
    venue: str | None = None
    chapter: str | None = None
    pages: str | None = None
    readings: list[LiteratureReading] = Field(default_factory=list)
    revisions: list[LiteratureRevision] = Field(default_factory=list)
