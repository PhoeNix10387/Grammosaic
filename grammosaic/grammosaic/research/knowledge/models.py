"""Small scientific records, independent of formal material adoption."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, StrictInt, StringConstraints, model_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation, RecordTarget

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Kind = Literal["observation", "annotation", "criterion", "coding"]
Index = Annotated[StrictInt, Field(ge=0)]


class Protocol(Model):
    """Optional structured details supplement a plain-language rule."""

    unit: Text
    comparable_when: Text | None = None
    undecided_when: Text | None = None
    exceptions: list[Text] = Field(default_factory=list)
    motivated_by: Text | None = Field(
        default=None, description="Origin of the rule, distinct from the recorder and reviewer."
    )


class ReviewExtent(Model):
    rule_accepted: bool = False
    checked_sources: list[int] = Field(default_factory=list)
    checked_rows: list[int] = Field(default_factory=list)


class EditionUse(Model):
    id: str
    revision: int
    title: str
    series: str
    recorded_by: str
    scope: str | None
    unresolved: str | None
    source_labels: list[str]
    row_count: int | None
    table_sha256: str | None
    criterion: str | None
    review: ReviewExtent
    choices: list[dict[str, str]]
    passages: list[str]


class ConfirmationItem(Model):
    edition_id: Text
    title: Text
    revision: int
    scope: list[Text]


class KnowledgeConfirmation(Model):
    id: Text
    action: Literal["retain", "copy", "review"]
    items: list[ConfirmationItem]
    confirmed: bool


class ConfirmKnowledge(Model):
    """The browser selects a host proposal. It never submits a revised scope."""

    task_id: Text
    generation: int = Field(ge=1)
    id: Text


class ReviewChoice(Model):
    id: Text
    accept_rule: bool = False
    source_indices: list[Index] = Field(
        default_factory=list, description="Only sources personally checked, zero-based."
    )
    row_indices: list[Index] = Field(
        default_factory=list, description="Only coding rows personally checked, zero-based."
    )
    undo: bool = Field(
        default=False, description="Remove these attestations, leaving other checks alone."
    )


class ReviewReadings(Operation):
    entries: list[ReviewChoice] = Field(min_length=1)
    instruction: Text | None = Field(
        default=None,
        description="Quote the user's actual statement of review or approval in this turn.",
    )


class ObservationContext(Model):
    """Scope reported for this particular observation, separate from a database join key."""

    language: Text | None = None
    variety: Text | None = None
    community: Text | None = None
    time: Text | None = Field(
        default=None,
        description="Observation period, distinct from publication or focal year.",
    )
    setting: Text | None = Field(
        default=None, description="Construction, speaker group or elicitation context."
    )
    works: list[Text] = Field(
        default_factory=list,
        description=(
            "Verified bibliographic identifiers, preferably DOI or the same full bibliographic "
            "label when source keys differ."
        ),
    )
    observation: Text | None = Field(
        default=None,
        description=(
            "Identified observation, e.g. a particular survey plus entry. Never a language code "
            "alone."
        ),
    )
    uncertainty: Text | None = None


class SourceChoice(Model):
    target: RecordTarget = Field(
        description=(
            "For a passage or observation, supply its issued evidence link as id, including any "
            "position. A measurement ID identifies a definition, not the prose of the publication."
        )
    )
    quote: str | None = Field(
        default=None,
        min_length=1,
        description="Exact excerpt of the selected text. No paraphrases.",
    )
    role: Literal["original", "reported", "counterexample", "context"] = "original"
    citation: Text | None = Field(
        default=None, description="Bibliographic details or original example number."
    )
    described_by: Text | None = Field(
        default=None, description="Whose observation is reported, if known."
    )
    rights: Text | None = Field(
        default=None,
        description=(
            "Documented source terms or permission, if known. Do not infer a licence from "
            "public access."
        ),
    )
    context: ObservationContext | None = None


class OriginLink(Model):
    """Keep the actual foreign keys, including repeated origins, in selected columns."""

    columns: list[Text] = Field(min_length=1)
    source: Text = Field(description="What the key(s) point to and how to interpret repeated keys.")
    source_index: Index | None = Field(
        default=None, description="Optional zero-based index in the attached sources."
    )


class ManualTable(Model):
    kind: Literal["manual"]
    records: list[dict[str, str | int | float | None]] = Field(min_length=1)


class UploadedTable(Model):
    kind: Literal["upload"]
    file_id: Text


class ScriptTable(Model):
    kind: Literal["artifact"]
    run_id: Text
    artifact_name: Text


class MaterialTable(Model):
    """One saved material. Use object_key for unique objects, record_key for repeated
    observations or gaps. record_kind distinguishes original, derived and gap. Gaps
    carry no observation_id or ordinal unless a scoped-out observation is retained.
    Preserve raw_code, raw_value, physical_state and source_version alongside the editable
    research value and status. A negative, unknown and absent record remain distinct.
    """

    kind: Literal["material"]
    material_id: Text
    society_collection_id: Text | None = None


class ExceptionReading(Model):
    key: list[str] = Field(
        min_length=1,
        description="Values of the saved record key in order, including leading zeros.",
    )
    values: dict[Text, str] = Field(
        default_factory=dict, description="New values for the selected non-key fields only."
    )
    exclude: bool = False
    reason: Text

    @model_validator(mode="after")
    def change(self):
        if self.exclude == bool(self.values):
            raise ValueError("Choose an exclusion or an explicit change of field values.")
        return self


class AdjustedTable(Model):
    kind: Literal["edition"]
    id: Text = Field(
        description="Exact study coding. The original and its current use remain unchanged."
    )
    adjustments: list[ExceptionReading] = Field(min_length=1)


class CodeMeaning(Model):
    column: Text
    code: str
    label: Text


class CodingTable(Model):
    origin: Annotated[
        ManualTable | UploadedTable | ScriptTable | MaterialTable | AdjustedTable,
        Field(discriminator="kind"),
    ]
    unit: Text
    key: list[Text] = Field(
        min_length=1,
        description=(
            "One or more columns forming a unique record key. Keep distinct records of the same "
            "language separate."
        ),
    )
    fields: dict[Text, Text] = Field(
        min_length=1,
        description=(
            "Only these named fields, with meanings. Include key, values and relevant source or "
            "reason columns."
        ),
    )
    unknown: dict[Text, list[str]] = Field(
        default_factory=dict,
        description="Undetermined codes by field, including empty strings if appropriate.",
    )
    labels: list[CodeMeaning] = Field(
        default_factory=list,
        description=(
            "Short meanings of raw codes for charts and reports. An explicit label for the "
            "empty string makes it an observed category in that column. Otherwise blank "
            "cells are undetermined. Use a distinct code for unknowns in the same column."
        ),
    )
    links: list[OriginLink] = Field(default_factory=list)
    criterion_id: Text | None = Field(
        default=None, description="Exact local rule edition used. It remains a separate reading."
    )


class InputVersion(Model):
    name: str
    sha256: str
    format: str
    kind: str
    available: bool = False


class Recipe(Model):
    language: Literal["python", "r"]
    entry: str
    output: str
    scripts: dict[str, str]
    scripts_available: bool
    inputs: list[InputVersion]
    parameters_required: bool = False
    parameters_available: bool = False
    environment: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class TableInfo(Model):
    source_fields: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    unit: str
    key: list[str]
    fields: dict[str, str]
    rows: int
    sha256: str
    origin: Literal["manual", "upload", "artifact", "material", "edition"]
    adjustments: list[ExceptionReading] = Field(default_factory=list, exclude_if=lambda v: not v)
    original_sha256: str | None = None
    unknown: dict[str, list[str]] = Field(default_factory=dict)
    labels: list[CodeMeaning] = Field(default_factory=list)
    links: list[OriginLink] = Field(default_factory=list)
    linked_inputs: list[str] = Field(default_factory=list)
    recipe: Recipe | None = None
    criterion: dict[str, JsonValue] | None = None
    complete_file: dict[str, str] | None = None


class TablePage(Model):
    id: Text
    offset: Index = 0
    limit: int = Field(default=25, ge=1, le=150)
    rows: list[Index] | None = Field(default=None, min_length=1)
    match: dict[Text, str] = Field(
        default_factory=dict,
        description="Match all specified field values exactly before pagination.",
    )
    fields: list[Text] | None = Field(default=None, min_length=1)


class SourceRelation(Model):
    """A scoped judgment on the attached sources. Never a property of a whole book."""

    left: Index = Field(description="Zero-based source position in this reading.")
    right: Index = Field(description="Another source position. For includes, left covers right.")
    relation: Literal[
        "transcription", "independent_readings", "includes", "conflict", "unresolved"
    ] = Field(description=(
        "Transcription means the same observation, without assuming who copied whom. "
        "Use includes for a broader scope, not identical copies. "
        "Independent readings of shared material do not add observations."
    ))
    basis: Text = Field(description="Why this relation applies here, or what remains unknown.")


class ReadingDraft(Model):
    kind: Kind
    title: Text
    statement: Text = Field(description="Reading or criterion, not an instruction or an adoption.")
    scope: Text | None = Field(
        default=None,
        description="Supported objects, construction, variety, population, date or conditions.",
    )
    unresolved: Text | None = None
    protocol: Protocol | None = None
    table: CodingTable | None = Field(
        default=None,
        description=(
            "Save one keyed coding from manual rows, an upload, a shelf material or a completed "
            "CSV/TSV artifact."
        ),
    )
    tags: list[Text] = Field(default_factory=list)
    sources: list[SourceChoice] = Field(default_factory=list)
    relations: list[SourceRelation] = Field(default_factory=list, exclude_if=lambda v: not v)
    revises: Text | None = Field(
        default=None,
        description="Revise this exact study edition. Omit for a parallel interpretation.",
    )

    @model_validator(mode="after")
    def attached(self):
        if self.table and self.kind != "coding":
            raise ValueError("Choose coding for a keyed result.")
        if self.kind in {"observation", "annotation"} and not self.sources:
            raise ValueError("Attach the actual source location or the researcher's message.")
        for link in self.relations:
            if link.left == link.right or max(link.left, link.right) >= len(self.sources):
                raise ValueError("Choose two distinct zero-based positions in sources.")
        return self


class Anchor(Model):
    """Address is independent of a particular preview or result page."""

    key: str
    label: str
    address: dict[str, JsonValue]
    target: RecordTarget | None = None
    role: str = "original"
    citation: str | None = None
    described_by: str | None = None
    rights: str | None = None
    context: ObservationContext | None = None
    excerpt: JsonValue = None


class WriteReadings(Model):
    entries: list[ReadingDraft] = Field(min_length=1)


class SaveReadings(WriteReadings, Operation):
    pass


class Summary(Model):
    id: str
    series: str
    revision: int
    kind: Kind
    title: str
    created_at: str
    collection: Literal["study", "personal"]
    scope: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_count: int
    row_count: int | None = None
    retention: Literal["locations", "note", "excerpts"] | None = None
    target: RecordTarget | None = None


class Reading(Summary):
    statement: str
    unresolved: str | None = None
    sources: list[Anchor]
    relations: list[SourceRelation] = Field(default_factory=list, exclude_if=lambda v: not v)
    recorded_by: Literal["user", "assistant"]
    revises: str | None = None
    retained_from: str | None = None
    personal_revision: int | None = None
    protocol: Protocol | None = None
    review: ReviewExtent = Field(default_factory=ReviewExtent)
    table: TableInfo | None = None


class SearchReadings(Model):
    query: str = ""
    source: RecordTarget | None = Field(
        default=None, description="Find readings anchored at this exact issued target."
    )
    related: bool = Field(
        default=False,
        description="For a public record or measurement, also find notes on other fields or "
        "editions of its native ID. These are leads, not interchangeable observations.",
    )
    kind: Kind | None = None
    collection: Literal["study", "personal", "both"] = "both"
    series: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def needs_target(self):
        if self.related and not self.source:
            raise ValueError("Select a source before looking for connected readings.")
        return self


class FindReadings(SearchReadings):
    tables_only: bool = Field(default=False, description="Only editions with an actual row table.")


class CurrentUse(Model):
    edition_id: str
    question_id: str
    question: str
    purpose: str


class ReadingPage(Model):
    items: list[Summary]
    total: int
    next_offset: int | None = None
    current_uses: list[CurrentUse] = Field(default_factory=list)
    newer_revisions: dict[str, int] = Field(default_factory=dict)


class ReadEdition(Model):
    id: Text


class ReadKnowledge(ReadEdition):
    public_source: Index | None = Field(
        default=None,
        description="Reopen the exact saved public source by its index.",
    )
    compare_source: Index | None = Field(
        default=None,
        description="Compare a saved public record, definition or chapter against the installed "
        "release by zero-based source index. Does not change the saved evidence or "
        "rerun an analysis.",
    )

    @model_validator(mode="after")
    def one_public_reading(self):
        if self.public_source is not None and self.compare_source is not None:
            raise ValueError(
                "Choose public_source for an exact original or compare_source for changes."
            )
        return self


class CheckChoices(Model):
    question_id: Text | None = None


class InspectRecipe(ReadEdition):
    program: bool = Field(
        default=False,
        description="Load script texts and inline parameters if available. Never executes them.",
    )


class RetainChoice(Model):
    id: Text = Field(description="Exact study edition to retain.")
    include: Literal["locations", "note", "excerpts"] = Field(
        description=(
            "Locations and bibliography alone, author's note/output as well, or those plus the "
            "selected original excerpts. Never entire upstream files."
        )
    )
    revises: Text | None = Field(
        default=None, description="Only for a new edition of this exact personal predecessor."
    )
    scripts: bool = Field(
        default=False,
        description="Include executed script revisions only with explicit permission.",
    )
    input_files: list[Text] = Field(
        default_factory=list,
        description="Only the named direct inputs explicitly authorized for future use.",
    )
    parameters: bool = Field(
        default=False,
        description=(
            "Include the selected execution's inline inputs and variants only when explicitly "
            "requested."
        ),
    )

    @model_validator(mode="after")
    def actual_scope(self):
        if self.include == "locations" and (self.scripts or self.input_files or self.parameters):
            raise ValueError("Locations alone cannot include code or data.")
        return self


class Retain(Operation):
    entries: list[RetainChoice] = Field(min_length=1)
    instruction: Text | None = Field(
        default=None,
        description=(
            "For assistant actions quote the exact current user instruction authorizing "
            "personal retention, including the requested extent."
        ),
    )


class ExportEdition(Model):
    """A download from the user's workstation. No publication or assistant action."""

    id: Text
    include: Literal["locations", "note", "excerpts"] = "note"
    scripts: bool = False
    input_files: list[Text] = Field(default_factory=list)
    parameters: bool = False
    attribution: Text | None = None
    terms: Text | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.include == "locations" and (self.scripts or self.input_files or self.parameters):
            raise ValueError("Locations alone cannot include code or data.")
        return self


class Withdraw(Operation):
    id: Text


class CopyReading(Operation):
    id: Text = Field(
        description="Exact personal edition. Make an independent study copy, without adopting it."
    )
    instruction: Text | None = Field(
        default=None,
        description="Quote the researcher's current request to keep this edition in this study.",
    )


class EditNote(Operation):
    id: Text
    title: Text
    statement: Text
    scope: Text | None = None
    unresolved: Text | None = None
    keep_relations: bool = False
