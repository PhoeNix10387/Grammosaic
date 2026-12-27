"""Editable research objects, distinct from the inputs of an actual calculation."""

from typing import Annotated, Literal

from pydantic import (
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    field_validator,
    model_validator,
)

from grammosaic.data.exploration.types import (
    CoverageSelection,
    ExplorationQuery,
    PairingReference,
    ProductMethod,
    ReductionMethod,
    TransformDraft,
)
from grammosaic.data.measurements.models import ContentReference
from grammosaic.platform.contracts import Model
from grammosaic.research.evidence_parts import ChartMemberFocus, EvidencePart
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
    reference_only: bool = Field(
        default_factory=bool,
        exclude_if=lambda value: not value,
        description="Retained with a discussion. Explicitly save it before using it for delivery.",
    )


class ChoiceOrigin(Model):
    actor: Literal["user", "assistant"]
    task_id: str | None = None
    message_event_id: int | None = None


class ResearchTarget(Model):
    """An existing research object to which guidance or delegated work applies."""

    kind: Literal["material", "analysis", "trial"]
    id: str = Field(min_length=1)


RecordKind = Literal[
        "code",
        "visualization",
        "analysis",
        "material",
        "trial",
        "task",
        "report",
        "reduction",
        "common_sample",
    ]


RowIndices = list[Annotated[StrictInt, Field(ge=0)]]
MarkIds = list[Annotated[str, Field(min_length=1)]]


class RecordTarget(EvidencePart):
    """Actual saved work or material discussed by a research record."""

    kind: RecordKind | Literal[
        "record", "message", "measurement", "passage", "observation", "input", "upload", "inquiry",
        "knowledge"
    ]
    id: str = Field(min_length=1)
    artifact_name: str | None = None
    selection_ids: MarkIds | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description="Optional exact mark IDs in this original native chart, from code.artifact(mark_query).",
    )

    row_indices: RowIndices | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
    )

    def overlaps(self, other: "RecordTarget") -> bool:
        """Whether two references share an addressed research object or part of it."""
        if (self.kind, self.id) != (other.kind, other.id):
            return False
        if self.source_record != other.source_record:
            return False
        if self.kind == "code" and (
            self.pointer
            and not self.artifact_name
            and other.artifact_name
            or other.pointer
            and not other.artifact_name
            and self.artifact_name
        ):
            return False
        if self.artifact_name and other.artifact_name and self.artifact_name != other.artifact_name:
            return False
        if (
            self.member_focus
            and other.member_focus
            and self.member_focus.key() != other.member_focus.key()
        ):
            return False
        if self.version and other.version and self.version != other.version:
            return False
        if self.column and other.column and self.column != other.column:
            return False
        if (
            self.pointer
            and other.pointer
            and not (
                (self.pointer + "/").startswith(other.pointer + "/")
                or (other.pointer + "/").startswith(self.pointer + "/")
            )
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
        if requested.member_focus and not self.member_focus:
            return False
        return self.overlaps(requested)

    def covers(self, target: "RecordTarget") -> bool:
        return (self.evidence_for(target)
                and set(target.selection_ids or ()).issubset(self.selection_ids or ())
                and set(target.row_indices or ()).issubset(self.row_indices or ()))

    @model_validator(mode="after")
    def selected_marks(self):
        if self.source_record and (self.kind != "observation" or any(
            (self.pointer, self.artifact_name, self.version, self.row_indices,
             self.column, self.sample_reading, self.member_focus, self.selection_ids)
        )):
            raise ValueError("A source record names one observation within the frozen sample.")
        if self.member_focus is not None and not self.selection_ids:
            raise ValueError("Member records need the original chart and selected marks.")
        if self.kind == "knowledge" and any((
            self.pointer, self.artifact_name, self.selection_ids, self.version, self.sample_reading,
        )):
            raise ValueError("Use the exact edition ID for a saved reading.")
        if self.kind == "code" and self.pointer:
            if self.artifact_name:
                if not self.artifact_name.lower().endswith(".json") or self.selection_ids:
                    raise ValueError("A file pointer identifies one part of a JSON artifact.")
            elif self.pointer != "/stdout":
                raise ValueError("Choose a JSON file or the run's standard output.")
        if self.sample_reading and self.kind != "common_sample":
            raise ValueError("Sample coordinates require a frozen sample")
        if self.column and not self.row_indices and self.kind != "knowledge":
            raise ValueError("A column addresses selected CSV records")
        if self.kind == "upload" and (self.artifact_name or self.pointer):
            raise ValueError("An uploaded original is identified by its own file ID.")
        if self.row_indices is not None:
            artifact = self.kind == "code" and (self.artifact_name or "").lower().endswith(".csv")
            if (not artifact and self.kind not in {"upload", "knowledge"}) or len(
                set(self.row_indices)
            ) != len(self.row_indices):
                raise ValueError("Selected rows require distinct indices in the original table")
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
    row_indices: RowIndices | None = Field(default=None, min_length=1)
    selection_ids: MarkIds | None = Field(default=None, min_length=1)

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


class CodeSelection(CodeLocation):
    member_focus: ChartMemberFocus | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def focus_on_marks(self):
        if self.member_focus is not None and not self.selection_ids:
            raise ValueError("Member records need the original chart and selected marks.")
        return self

    def target(self) -> RecordTarget:
        return RecordTarget(
            kind="code", id=self.run_id, artifact_name=self.artifact_name,
            row_indices=self.row_indices, selection_ids=self.selection_ids,
            member_focus=self.member_focus,
        )

    def key(self):
        return (
            self.run_id, self.artifact_name,
            frozenset(self.row_indices or ()), frozenset(self.selection_ids or ()),
            self.member_focus.key() if self.member_focus else None,
        )


class CodeReference(CodeSelection):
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


class CombinedMaterialScope(Model):
    excluded_family_roots: list[str] | None = None
    excluded_society_areas: list[str] | None = None
    glottocodes: list[str] | None = None
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    family_roots: list[str] | None = None
    society_areas: list[str] | None = None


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
    input_materials: list[Material] | None = Field(
        default=None,
        description=(
            "Omit to read saved materials. To preview a different scope or selection, "
            "retain each saved material's id, measurement and adoption in its working copy. "
            "This field cannot register new materials."
        ),
    )
    pairing_from: PairingReference | None = Field(default=None, exclude_if=lambda v: v is None)
    member_list_ref: str | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description="Pinned list of original records or pairs. Never copy candidate indices to a new frame.",
    )
    society_collection_id: str | None = Field(default=None, min_length=1)
    matching_language_source: Literal["grambank", "wals"] | None = None
    sample_variables: list[str] | None = Field(default=None, min_length=1)
    offset: int = Field(default=0, ge=0, strict=True)
    limit: int = Field(default=100, ge=1, le=1000, strict=True)

    @model_validator(mode="after")
    def bind_supplied_copies(self):
        if not self.input_materials:
            return self
        material_ids = {m.id for m in self.input_materials}
        if len(material_ids) != len(self.input_materials):
            raise ValueError(
                "同一材料 ID 只能提供一个工作副本。请选定一版，或另存为不同的材料 ID 后并列比较。"
            )
        # The caller explicitly supplied these readings. A source ID can identify
        # one of those copies only when exactly one reading of that source exists.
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


class MissingGroup(Model):
    dimension: str = Field(
        description="Saved family, area or a qualified published grouping field."
    )
    key: str | None = Field(description="Null is the unclassified group.")


class MissingScope(Model):
    """A reading of a combination, distinct from the inclusion rules of the sample."""

    base: Literal["all", "any", "column"]
    column_id: str | None = None
    group: MissingGroup | None = None


class SelectionReading(Model):
    matrix_base: Literal["joint", "row", "column"] | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Denominator in original pair order, before display transposition.",
    )
    selection_mode: Literal["selected", "compare"] | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Omit to highlight members without changing the statistical population.",
    )
    site_indices: list[Annotated[StrictInt, Field(ge=0)]] | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description="Positions in this exact frozen list of sample sites. Never a page or a source ID.",
    )

    @field_validator("site_indices")
    @classmethod
    def distinct_sites(cls, value):
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Each selected candidate must be listed only once.")
        return value


class ExplorationReference(SelectionReading):
    missing_scope: MissingScope | None = Field(default=None, exclude_if=lambda v: v is None)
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


class VisualizationReference(SelectionReading):
    missing_scope: MissingScope | None = Field(default=None, exclude_if=lambda v: v is None)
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
