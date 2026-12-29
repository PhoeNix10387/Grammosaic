"""Independent source exploration, without an analysis response or sample."""

from typing import Annotated, Any, Literal

from pydantic import Field, JsonValue, field_validator, model_validator

from grammosaic.data.measurements.models import (
    Category,
    ContentReference,
    Interpretation,
    MeasurementDefinition,
    Semantic,
    SourceBinding,
    Support,
)
from grammosaic.data.samples.classification_topology import (
    ClassificationEdge,
    ClassificationLanguage,
    ClassificationNode,
)
from grammosaic.data.samples.identity import SourceIdentity
from grammosaic.platform.contracts import Model

Unit = Literal["original_language_record", "original_society_record", "external_record"]
MatchingLanguageSource = Literal["grambank", "wals"]
OUTSIDE_MEASUREMENT_SCOPE = "outside_saved_measurement_scope"


Status = Literal[
    "usable",
    "outside_category_selection",
    "transform_undefined",
    "no_pair",
    "no_observation",
    "null_value",
    "empty_value",
    "source_missing",
    "unknown",
    "not_applicable",
    "uncertain",
    "mixed",
    "undetermined",
    "multiple_original_observations",
]


class ExplorationQuery(Model):
    variables: list[str] = Field(min_length=1)
    column_ids: list[str] | None = Field(default=None, min_length=1)
    sample_column_ids: list[str] | None = Field(default=None, min_length=1)
    society_collection_id: str | None = Field(default=None, min_length=1)
    matching_language_source: MatchingLanguageSource | None = None
    society_areas: list[str] | None = None
    excluded_society_areas: list[str] | None = None
    excluded_family_roots: list[str] | None = None
    sample_variables: list[str] | None = Field(default=None, min_length=1)
    family_roots: list[str] | None = None
    glottocodes: list[str] | None = None
    offset: int = Field(default=0, ge=0, strict=True)
    limit: int = Field(default=100, ge=1, le=1000, strict=True)

    @field_validator(
        "variables",
        "column_ids",
        "sample_column_ids",
        "sample_variables",
        "family_roots",
        "glottocodes",
        "excluded_family_roots",
        "society_areas",
        "excluded_society_areas",
    )
    @classmethod
    def unique_identifiers(cls, value):
        if value is not None and (
            len(value) != len(set(value)) or any(not item.strip() for item in value)
        ):
            raise ValueError("Identifiers must be nonempty and unique")
        return value


class ExplorationCoverage(Model):
    """Counts within this variable's source population and requested scope.

    A usable value is a source fact, not approval of a model representation.
    Repeated units can have usable values while remaining scientifically unresolved.
    """

    units: int = Field(ge=0)
    observed_units: int = Field(ge=0)
    unobserved_units: int = Field(ge=0)
    units_with_usable_value: int = Field(ge=0)
    units_without_usable_value: int = Field(ge=0)
    single_usable_units: int = Field(ge=0)
    multiple_observation_units: int = Field(ge=0)
    observation_records: int = Field(ge=0)
    status_counts: dict[str, int]
    missing_glottocode_units: int = Field(ge=0)
    missing_classification_units: int = Field(ge=0)
    missing_location_units: int = Field(ge=0)


class ColumnIdentity(Model):
    """Series identity stays independent of the scientific measurement identity."""

    variable_id: str
    column_id: str = ""

    @model_validator(mode="after")
    def normalize_column(self):
        if not self.column_id:
            self.column_id = self.variable_id
        return self


class InputObservationSource(Model):
    """Frozen source bindings or generating execution for one direct input measurement."""

    bindings: list[SourceBinding] = Field(default_factory=list, exclude_if=lambda value: not value)
    execution_ref: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ExplorationVariable(ColumnIdentity):
    input_sources: dict[str, InputObservationSource] = Field(
        default_factory=dict, exclude_if=lambda value: not value,
    )
    column_name: str | None = None
    adoption: ContentReference | None = None
    working_copy_changes: list[Literal["scope", "included_codes"]] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description=(
            "Temporary changes relative to adoption. The column's scope and included_codes "
            "are the effective selection for this read."
        ),
    )
    scope: dict[str, Any] | None = None
    scope_object_keys: list[str] | None = Field(default=None, exclude=True)
    unit: Unit
    object_binding: SourceBinding | None = None
    object_source: str | None = None
    source_measurement: dict[str, str] | None = None
    measurement: MeasurementDefinition | None = None
    interpretation: Interpretation | None = None
    adopted_interpretations: list[Interpretation] = Field(default_factory=list)
    source_code_counts: list[dict[str, Any]] = Field(default_factory=list)
    included_codes: list[JsonValue] | None = None
    selected_units: int | None = Field(default=None, ge=0)
    excluded_by_selection_units: int = Field(default=0, ge=0)
    excluded_code_counts: list[dict[str, Any]] = Field(default_factory=list)
    recode_code_ids: list[str] = Field(default_factory=list)
    distribution_kind: Literal["nominal", "ordinal", "continuous"] = "nominal"
    collection_id: str | None
    # Structural coverage before any material, value or spatial selection.
    source_collections: tuple[str, ...] = Field(default=(), exclude=True)
    population_basis: str
    coverage: ExplorationCoverage


class ExplorationPoint(ColumnIdentity):
    """Original values and identities needed for drawing, without source records."""

    variable_id: str
    unit: Unit
    object_id: str
    object_key: str
    name: str | None
    glottocode: str | None
    family_root: str | None
    family_name: str | None
    latitude: float | None
    longitude: float | None
    value: str | float | None
    status: Status | Literal["transform_undefined", "outside_category_selection"]
    transform_reason: str | None = None
    society_area: str | None = None
    unit_observation_count: int = Field(ge=0)
    # None means multiple originals: no original was chosen or collapsed.
    unit_usable: bool | None
    # Category inclusion is separate from source availability and semantics.
    selection_eligible: bool = Field(
        default=True,
        exclude_if=lambda value: value is True,
        description="False excludes this observation from the adopted comparison; "
        "omission means true. "
        "Source validity, missingness and duplicate checks remain independent.",
    )


    source_groups: dict[str, str] = Field(
        default_factory=dict,
        exclude_if=lambda groups: not groups,
        description="Published grouping fields of this original object. Keys include source and table.",
    )


class ExplorationObservation(ExplorationPoint):
    physical_state: Literal["present", "null", "empty", "absent_field"] | None = None
    semantic: Semantic | None = None
    support: Support | None = None
    semantic_reason: str | None = None
    known_information: str | None = None
    unresolved_information: str | None = None
    source: str
    source_version: str | None
    classification_status: Literal["available", "source_unavailable", "not_matched", "incomplete"]
    observation_id: str | None
    ordinal: int | None
    value_present: bool
    raw_value: Any = None
    raw_code: Any = None
    # Direct input projections omit raw payloads; earlier processing is read
    # through the saved input product rather than recursively nested here.
    raw_record: dict[str, Any] | None = None
    # Kept only in a projection whose original cells are stored elsewhere.
    source_context: dict[str, JsonValue] = Field(default_factory=dict, exclude_if=lambda v: not v)

    @property
    def outside_measurement_scope(self) -> bool:
        return self.raw_record is None and self.transform_reason == OUTSIDE_MEASUREMENT_SCOPE


class ExplorationClassificationTopology(Model):
    """Source-language population closure; independent of observation pagination."""

    read_assets_id: str
    glottolog_source: SourceIdentity | None
    glottolog_table_content_id: str | None
    language_count: int = Field(ge=0)
    unknown_language_count: int = Field(ge=0)
    nodes: list[ClassificationNode]
    edges: list[ClassificationEdge]
    display_root_ids: list[str]
    missing_node_ids: list[str]
    languages: list[ClassificationLanguage]


class PairingReference(Model):
    """Reuse decisions before observing any measurement availability."""

    sample_ref: str = Field(
        min_length=1,
        description=(
            "A frozen, unfiltered paired sample in this study. "
            "Carries all society decisions, including those without usable values."
        ),
    )
    scenario_ref: str | None = Field(
        default=None,
        description=(
            "Optional saved alternative for that very sample. "
            "Omitting it keeps the table unchanged."
        ),
    )


class ResolvedPairing(Model):
    """Research-owned input, never parsed from a client-supplied list of matches."""

    origin: PairingReference
    language_source: MatchingLanguageSource
    society_collection_id: str
    profile_id: str
    read_assets_id: str
    decisions: dict[str, dict]
    dependencies: bytes | None = Field(default=None, exclude=True, repr=False)


class ListMember(Model):
    """All endpoint keys on one observation or link. A Glottocode is not an endpoint."""

    label: str
    language_keys: list[str]
    society_key: str | None

    @property
    def identity(self):
        return tuple(sorted(self.language_keys)), self.society_key


class UnmatchedMember(ListMember):
    reason: Literal["different_source", "outside_scope", "changed_pair", "ambiguous"]


class MemberListReading(Model):
    ref: str
    title: str
    count: int
    matched: int
    unmatched: list[UnmatchedMember]


class ObservationPopulation(Model):
    """Complete independent source populations, without a joint sample or statistics."""

    read_assets_id: str
    paired_input: ResolvedPairing | None = Field(default=None, exclude=True)
    member_list: MemberListReading | None = Field(default=None, exclude_if=lambda v: v is None)
    restricted_sample: dict | None = Field(default=None, exclude=True)
    query: ExplorationQuery
    scope_basis: str
    variables: list[ExplorationVariable]
    observations: list[ExplorationObservation]
    formation_source_rows: dict[str, list[ExplorationObservation]] = Field(
        default_factory=dict, exclude=True
    )
    topology: ExplorationClassificationTopology
    conditions: list[str]


class ExplorationResult(Model):
    version: Literal["source-exploration-v1"] = "source-exploration-v1"
    member_list: MemberListReading | None = Field(default=None, exclude_if=lambda v: v is None)
    paired_input: ResolvedPairing | None = Field(default=None, exclude=True)
    read_assets_id: str
    query: ExplorationQuery
    scope_basis: str
    variables: list[ExplorationVariable]
    observations: list[ExplorationObservation]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)
    has_more: bool
    topology: ExplorationClassificationTopology
    conditions: list[str]
    descriptive: "DescriptiveSummary"


class DescriptiveCategory(Model):
    code: str
    label: str
    weight: float
    proportion: float | None
    cumulative_proportion: float | None = None


class DescriptiveNumeric(Model):
    minimum: float | None
    q25: float | None
    median: float | None
    q75: float | None
    maximum: float | None
    mean: float | None
    standard_deviation: float | None


class DescriptiveBin(Model):
    lower: float
    upper: float
    weight: float


class DescriptiveDistribution(ColumnIdentity):
    variable_id: str
    kind: Literal["nominal", "ordinal", "continuous"]
    valid_units: int
    excluded_units: int
    weight: float
    categories: list[DescriptiveCategory] = Field(default_factory=list)
    numeric: DescriptiveNumeric | None = None
    histogram: list[DescriptiveBin] = Field(default_factory=list)
    exclusion_reasons: dict[str, int] = Field(default_factory=dict)


class DescriptivePoint(Model):
    language_key: str | None = None
    society_key: str | None = None
    object_keys: dict[str, str]
    observation_ids: dict[str, str | None]
    values: dict[str, str | float]
    weight: float


class DescriptiveCell(Model):
    row: str
    column: str
    weight: float
    joint_proportion: float | None
    row_proportion: float | None
    column_proportion: float | None


class DescriptiveGroup(Model):
    category: str
    distribution: DescriptiveDistribution


class DescriptivePair(Model):
    column_ids: list[str] = Field(default_factory=list)
    variables: list[str]
    kind: Literal["category_category", "category_continuous", "continuous_continuous"]
    cells: list[DescriptiveCell] = Field(default_factory=list)
    groups: list[DescriptiveGroup] = Field(default_factory=list)
    points: list[DescriptivePoint]


class MissingCauseGroup(Model):
    reasons: dict[str, str]
    units: int


class DescriptiveMissingPattern(MissingCauseGroup):
    # Disjoint subgroups, each candidate contributes once irrespective of column count.
    cause_groups: list[MissingCauseGroup] | None = None
    # Counts within this exact pattern can overlap across columns and causes.
    additional_exclusions: dict[str, dict[str, int]] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class DescriptiveFamily(Model):
    root: str | None
    name: str | None
    units: int
    weight: float


class CommonLanguageCategories(ColumnIdentity):
    """Observed codes of a categorical measurement on unique common original languages."""

    variable_id: str
    language_counts_by_code: dict[str, int]
    named_families_with_one_code: int = Field(ge=0)
    named_families_with_multiple_codes: int = Field(ge=0)
    mixed_family_roots: list[str]
    unassigned_languages: int = Field(ge=0)


class DescriptiveArea(Model):
    area: str | None
    units: int
    weight: float


class CoverageCell(Model):
    column_id: str | None = None
    variable_id: str | None
    usable_count: int = Field(ge=0)
    unavailable_count: int = Field(ge=0)
    unresolved_count: int = Field(ge=0)
    excluded_by_selection_count: int = Field(default=0, ge=0)
    usable_site_indices: list[int]
    unavailable_site_indices: list[int]
    unresolved_site_indices: list[int]
    excluded_by_selection_site_indices: list[int] = Field(default_factory=list)


class CoverageRow(Model):
    key: str | None
    label: str
    candidate_count: int = Field(ge=0)
    common_count: int = Field(ge=0)
    candidate_site_indices: list[int]
    cells: list[CoverageCell]


class CoverageDimension(Model):
    dimension: Literal["family", "area"]
    unit: Literal["language", "society"]
    rows: list[CoverageRow]


class CoverageSelection(Model):
    column_id: str | None = Field(
        default=None,
        description="Exact adopted material column ID from the saved coverage cell; "
        "distinguishes parallel readings of one measurement. With variable_id also null, "
        "null selects the common column.",
    )
    dimension: Literal["family", "area"]
    group_key: str | None = Field(
        description="Exact group key from the saved family/area coverage row. "
        "Null selects the unknown group; omit the whole coverage selection for the overall view."
    )
    variable_id: str | None = Field(
        default=None,
        description="Source measurement ID, not an adopted material column ID. "
        "May repeat across columns; use column_id to select a specific reading. "
        "Leave null for the common column.",
    )
    status: Literal[
        "candidate", "usable", "unavailable", "unresolved", "not_common", "excluded_by_selection"
    ]

    @model_validator(mode="after")
    def valid_column(self):
        if self.status in {"candidate", "not_common"} and (
            self.variable_id is not None or self.column_id is not None
        ):
            raise ValueError("Candidate and not_common selections require the common column")
        return self


class SampleMatchingBinding(Model):
    language_source: MatchingLanguageSource
    society_collection_id: str
    population_id: str
    matching_id: str
    selection: Literal["default", "explicit", "frozen"]
    table_ref: str | None = Field(default=None, exclude_if=lambda v: v is None)
    reused_from: PairingReference | None = Field(default=None, exclude_if=lambda v: v is None)
    retained_decisions: int | None = Field(default=None, exclude_if=lambda v: v is None)
    outside_table: int | None = Field(default=None, exclude_if=lambda v: v is None)


class PairCoverage(Model):
    """Correspondences within the chosen materials, before value exclusions."""

    pairs: int
    paired_languages: int
    unpaired_languages: int
    unpaired_societies: int


class DescriptiveSummary(Model):
    sample_ref: str | None = Field(default=None, exclude_if=lambda value: value is None)
    variables: list[DescriptiveDistribution]
    sample_variables: list[str]
    sample_column_ids: list[str] = Field(default_factory=list)
    matching: SampleMatchingBinding | None = None
    basis: Literal["language_equal", "society_equal", "language_equal_paired"]
    candidate_unit: Literal[
        "original_language", "original_society", "fixed_link_or_unlinked_original"
    ]
    missing_pattern_unit: Literal[
        "original_language", "original_society", "fixed_link_or_unlinked_original"
    ]
    candidate_units: int
    pair_coverage: PairCoverage | None = Field(default=None, exclude_if=lambda v: v is None)
    common_units: int
    common_member_keys: list[str]
    sample_sites: list["DescriptiveSampleSite"] = Field(default_factory=list)
    grouped_coverage: list[CoverageDimension] = Field(default_factory=list)
    language_count: int
    society_count: int
    contribution_count: int
    total_weight: float
    family_composition: list[DescriptiveFamily] = Field(default_factory=list)
    area_composition: list[DescriptiveArea] = Field(default_factory=list)
    common_language_categories: list[CommonLanguageCategories] = Field(default_factory=list)
    missing_patterns: list[DescriptiveMissingPattern]
    pair: DescriptivePair | None = None
    conditions: list[str] = Field(default_factory=list)


class DescriptiveSampleSite(Model):
    language_key: str | None
    society_key: str | None
    object_keys: list[str]
    reasons: dict[str, str] = Field(default_factory=dict)
    common_usable: bool | None
    complete_societies: int | None
    weight: float | None
    longitude: float | None
    latitude: float | None
    name: str


ExplorationResult.model_rebuild()


class CategoryMapping(Model):
    from_code: str
    to_code: str
    label: str | None = None


class CategoryMergeMethod(Model):
    kind: Literal["category_merge"]
    mapping: list[CategoryMapping] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_mapping(self):
        if len({m.from_code for m in self.mapping}) != len(self.mapping):
            raise ValueError("Category source codes must be unique")
        labels = {}
        for m in self.mapping:
            if m.label is not None and m.to_code in labels and labels[m.to_code] != m.label:
                raise ValueError("Conflicting category labels")
            if m.label is not None:
                labels[m.to_code] = m.label
        return self


class BinaryMethod(Model):
    kind: Literal["binary"]
    selected_codes: list[str] = Field(min_length=1)


class CategoryOrderMethod(Model):
    kind: Literal["category_order"]
    ordered_codes: list[str] = Field(min_length=1)


class CategoryScore(Model):
    code: str
    score: float = Field(allow_inf_nan=False)


class CategoryScoreMethod(Model):
    kind: Literal["category_score"]
    scores: list[CategoryScore] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_scores(self):
        if len({item.code for item in self.scores}) != len(self.scores):
            raise ValueError("Category score codes must be unique")
        return self


class AffineMethod(Model):
    kind: Literal["affine"]
    multiplier: float = Field(default=1, allow_inf_nan=False)
    offset: float = Field(default=0, allow_inf_nan=False)
    unit: str


class NumericMethod(Model):
    kind: Literal["numeric"]
    function: Literal["ln", "log10"]


class BinMethod(Model):
    kind: Literal["bin"]
    cutpoints: list[float] = Field(min_length=1)

    @model_validator(mode="after")
    def parameters(self):
        if any(a >= b for a, b in zip(self.cutpoints, self.cutpoints[1:], strict=False)):
            raise ValueError("Cutpoints must be strictly increasing")
        return self


class FormulaMethod(Model):
    kind: Literal["formula"]
    expression: str
    unit: str


class CompositeMethod(Model):
    kind: Literal["composite"]
    mode: Literal["sum", "mean", "weighted_mean", "count", "any", "all"]
    weights: list[float] | None = None
    unit: str | None = None


class ReductionMethod(Model):
    kind: Literal["reduction"]
    algorithm: Literal["pca", "mca", "famd"]


TransformMethod = Annotated[
    CategoryMergeMethod
    | BinaryMethod
    | CategoryOrderMethod
    | CategoryScoreMethod
    | AffineMethod
    | NumericMethod
    | BinMethod
    | FormulaMethod
    | CompositeMethod
    | ReductionMethod,
    Field(discriminator="kind"),
]


class TransformDraft(Model):
    input_variable_ids: list[str] = Field(min_length=1)
    method: TransformMethod
    estimation_basis: Literal["variable", "common_sample"] = "variable"
    name: str | None = None

    @model_validator(mode="after")
    def consistent(self):
        ids = self.input_variable_ids
        if len(set(ids)) != len(ids) or any(not v.strip() for v in ids):
            raise ValueError("Input identities must be nonempty and unique")
        if self.method.kind not in {"formula", "composite", "reduction"} and len(ids) != 1:
            raise ValueError("This method requires exactly one input")
        if self.method.kind == "reduction" and len(ids) < 2:
            raise ValueError("Reduction requires at least two inputs")
        if self.method.kind == "composite":
            m = self.method
            if m.mode in {"any", "all"} and m.unit is not None:
                raise ValueError("Binary composites do not accept a numerical unit")
            if m.mode == "weighted_mean":
                from math import isfinite

                if (
                    m.weights is None
                    or len(m.weights) != len(ids)
                    or any(not isfinite(w) or w < 0 for w in m.weights)
                    or not isfinite(sum(m.weights))
                    or sum(m.weights) <= 0
                ):
                    raise ValueError(
                        "Weighted mean requires one finite nonnegative weight per input"
                    )
            elif m.weights is not None:
                raise ValueError("Weights apply only to weighted mean")
        return self


class TransformRequest(TransformDraft):
    scope: ExplorationQuery | None = None


class TransformCommand(TransformRequest):
    output_variable_id: str


class CodeMeasurementField(Model):
    scope_columns: dict[Literal[
        "community", "variety", "place", "observation_period", "publication_year",
        "citation", "work_id", "note"
    ], str] = Field(
        default_factory=dict, exclude_if=lambda v: not v,
        description="Optional roles mapped to original headers. Identify scope and source "
        "only where supplied. Publication year is not the observation period.",
    )
    definition: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None
    )
    missing_markers: list[JsonValue] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    field: str = Field(min_length=1)
    declared_type: Literal["continuous", "nominal", "ordinal"] | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Omit for a raw source field. Its original cells remain uninterpreted.",
    )
    unit: str | None = None
    categories: list[Category] = Field(default_factory=list)
    category_order: list[str] | None = None


class CodeMeasurementInput(Model):
    file: str = Field(min_length=1)
    variable_ids: list[str] = Field(default_factory=list)
    fields: list[CodeMeasurementField] = Field(default_factory=list, exclude_if=lambda v: not v)
    record_key: str | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description="Optional source record ID column. Frozen row positions always remain usable.",
    )
    object_key: str | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description="Column identifying the subject of a record. Repeated subjects are allowed.",
    )
    object_kind: Literal["language", "society", "external"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    object_mapping: dict[str, str] = Field(default_factory=dict, exclude_if=lambda v: not v)
    sheet: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def input_binding(self):
        if self.fields:
            if self.object_kind in {"language", "society"} and not self.object_key:
                raise ValueError("A language or society binding requires its object key field")
            names = [value.field for value in self.fields]
            if len(names) != len(set(names)):
                raise ValueError("External input fields must be unique")
        elif (
            not self.variable_ids
            or self.record_key
            or self.object_key
            or self.object_kind
            or self.object_mapping
            or self.sheet is not None
        ):
            raise ValueError(
                "Population inputs require variable identities; external inputs require fields"
            )
        return self


class CodeMeasurementAnchor(Model):
    file: str = Field(min_length=1)
    variable_id: str = Field(min_length=1)


CodeMeasurementCoverage = Literal["full", "subset"]


class CodeInputProvenance(CodeMeasurementInput):
    kind: Literal["materials", "observations", "upload", "artifact", "knowledge"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    read_assets_id: str
    query: ExplorationQuery
    material_ids: list[str] = Field(default_factory=list)
    file_provenance: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    object_mapping_count: int | None = Field(default=None, ge=0, exclude_if=lambda v: v is None)


class CodeMethod(Model):
    kind: Literal["code"] = "code"
    run_id: str
    artifact_name: str
    artifact_sha256: str
    input_file: str
    inputs: list[CodeInputProvenance] = Field(default_factory=list, exclude_if=lambda v: not v)
    anchor: CodeMeasurementAnchor | None = Field(default=None, exclude_if=lambda v: v is None)
    coverage: CodeMeasurementCoverage | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def output_binding(self):
        if not self.inputs and self.anchor is None and self.coverage is None:
            return self
        if (
            self.anchor is None
            or self.anchor.file != self.input_file
            or self.coverage is None
            or not any(
                item.file == self.anchor.file and self.anchor.variable_id in item.variable_ids
                for item in self.inputs
            )
        ):
            raise ValueError("Code product provenance requires its declared anchor and coverage")
        return self


ProductMethod = Annotated[TransformMethod | CodeMethod, Field(discriminator="kind")]


class StoredTransformCommand(Model):
    input_variable_ids: list[str] = Field(min_length=1)
    method: ProductMethod
    estimation_basis: Literal["variable", "common_sample"] = "variable"
    name: str | None = None
    scope: ExplorationQuery | None = None
    output_variable_id: str


class InputCheck(Model):
    """Private comparison of a frozen direct input with a different installation."""

    variable_id: str
    use: Literal["values", "estimate", "matching", "code", "product", "unused"]
    scope: dict[str, JsonValue] = Field(default_factory=dict, exclude_if=lambda v: not v)
    objects: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    records: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    definition_sha256: str | None = Field(default=None, exclude_if=lambda v: v is None)
    sha256: str | None = Field(default=None, exclude_if=lambda v: v is None)


class TransformProduct(Model):
    input_checks: list[InputCheck] = Field(default_factory=list, exclude_if=lambda v: not v)
    variable_id: str
    source_variable_ids: list[str] = Field(min_length=1)
    input_variable_ids: list[str] = Field(min_length=1)
    read_assets_id: str
    definition: MeasurementDefinition
    interpretation: Interpretation
    input_definitions: list[MeasurementDefinition]
    input_interpretations: dict[str, list[Interpretation]] = Field(default_factory=dict)
    command: StoredTransformCommand
    fixed_parameters: dict[str, Any] | None
    estimation_status: Literal["estimated", "not_applicable", "not_declared"] = "not_declared"
    estimation_members: list[str] | None = None
    application_members: list[str] | None = None
    operation_chain: list[dict[str, Any]]
    counts: dict[str, int]
    observations: list[ExplorationObservation]

    @field_validator("command", mode="before")
    @classmethod
    def stored_command(cls, value):
        return value.model_dump() if isinstance(value, TransformCommand) else value

    @field_validator("source_variable_ids", "input_variable_ids")
    @classmethod
    def unique_identifiers(cls, value):
        if len(set(value)) != len(value) or any(not v.strip() for v in value):
            raise ValueError("Variable identities must be nonempty and unique")
        return value

    @model_validator(mode="after")
    def exact_derivation_content(self):
        from grammosaic.data.measurements.store import content_reference

        if self.definition.id != self.variable_id or self.definition.derivation is None:
            raise ValueError("Product requires its own exact derived measurement definition")
        if self.interpretation.measurement != content_reference(self.definition):
            raise ValueError("Product interpretation refers to different measurement content")
        if [definition.id for definition in self.input_definitions] != self.input_variable_ids:
            raise ValueError("Product input definitions must match actual input identities")
        inputs = {
            definition.id: content_reference(definition) for definition in self.input_definitions
        }
        if self.definition.derivation.inputs != list(inputs.values()):
            raise ValueError(
                "Derived definition inputs disagree with actual saved input definitions"
            )
        for identity, readings in self.input_interpretations.items():
            if identity not in inputs or any(
                reading.measurement != inputs[identity] for reading in readings
            ):
                raise ValueError("Product input interpretation refers to different input content")
        references = {
            identity: [content_reference(reading) for reading in readings]
            for identity, readings in self.input_interpretations.items()
        }
        if self.definition.derivation.input_interpretations != references:
            raise ValueError(
                "Derived definition interpretation refs disagree with actual saved readings"
            )
        return self

    @property
    def original_variable_id(self) -> str:
        """The source variable supplying the product's original object identity."""
        return self.source_variable_ids[0]


class ReductionCoefficient(Model):
    variable_id: str
    category: str | None
    label: str
    coefficient: float
    contribution: float


class ReductionComponent(Model):
    index: int = Field(ge=1)
    name: str
    eigenvalue: float
    explained_ratio: float
    cumulative_ratio: float
    coefficients: list[ReductionCoefficient]


class ReductionScore(Model):
    object_key: str
    values: list[float] | None
    status: str
    reason: str | None


class ReductionFit(Model):
    input_checks: list[InputCheck] = Field(default_factory=list, exclude_if=lambda v: not v)
    research_id: str | None = None
    id: str
    request: TransformRequest
    read_assets_id: str
    input_definitions: list[MeasurementDefinition]
    input_interpretations: dict[str, list[Interpretation]] = Field(default_factory=dict)
    source_variable_ids: list[str]
    fixed_parameters: dict[str, Any]
    estimation_status: Literal["estimated", "not_applicable", "not_declared"] = "not_declared"
    estimation_members: list[str] | None = None
    application_members: list[str] | None = None
    counts: dict[str, int]
    components: list[ReductionComponent]
    scores: list[ReductionScore]
    observations: list[ExplorationObservation]
    operation_chain: list[dict[str, Any]]


class ComparisonObservation(Model):
    observation_id: str | None
    value: str | float | None
    raw_value: Any = None
    raw_code: Any = None
    status: str
    unit_usable: bool | None
    transform_reason: str | None = None


class ComparisonValue(Model):
    value: str | float | None
    reason: str
    observations: list[ComparisonObservation]


class ComparisonVariable(Model):
    variable_id: str
    name: str
    measurement_unit: str | None
    distribution: DescriptiveDistribution


class ComparisonRow(Model):
    object_key: str
    name: str | None
    unit: Unit
    values: dict[str, ComparisonValue]


class TransformComparison(Model):
    variable_id: str
    method: ProductMethod
    scope: ExplorationQuery | None
    unit: Unit | None
    variables: list[ComparisonVariable]
    rows: list[ComparisonRow]
    conditions: list[str]
