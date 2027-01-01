"""Report claims, cited readings and scientific results shared by drafts and saved editions."""

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, JsonValue, ValidationError, ValidationInfo, model_validator

from grammosaic.errors import ConflictError
from grammosaic.platform.contracts import Model
from grammosaic.research.claims import Claim
from grammosaic.research.code_results import ReadingIssue, ScientificItem
from grammosaic.research.judgment_state import JudgmentKind
from grammosaic.research.key_comparisons import ComparisonRef
from grammosaic.research.knowledge.models import EditionUse
from grammosaic.research.objects import RecordTarget, VisualizationReference, VisualizationView
from grammosaic.research.quantity_readings import CitedQuantity


def part_field(part, field, default=None):
    return part.get(field, default) if isinstance(part, dict) else getattr(part, field, default)


def located_blocks(document):
    """Positions in an edition, including headings and paragraph containers."""
    for block in part_field(document, "blocks", ()):
        yield part_field(block, "id"), block


def located_parts(document):
    """Only citable pieces. One paragraph may use a finding for two different questions."""
    for path, block in located_blocks(document):
        kind = part_field(block, "kind")
        if kind == "paragraph":
            for claim in part_field(block, "claims"):
                yield part_field(claim, "id"), claim
        elif kind != "heading":
            yield path, block


def located_claims(document):
    """Identical order and addresses for a typed draft and its frozen dictionary."""
    for path, part in located_parts(document):
        if part_field(part, "kind") not in {"artifact", "visualization"}:
            yield path, part


class ReportContentError(ValueError):
    """An editable report selection does not match the saved research products."""


class ReportJudgmentUse(Model):
    record_id: str = Field(
        min_length=1, description="Saved finding ID from the research context or a reading."
    )
    question_id: str | None = Field(default=None, description="Its application when shared.")
    use: Literal["current", "historical"] = "current"


class ComparisonSelection(Model):
    result_refs: list[str] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="Named scientific readings for this caption or claim. Use the result_ref "
        "from code.artifact with result_keys. The edition prints the saved values, scope, "
        "applicable diagnostics and methods. In prose, evidence_refs also accept these readings.",
    )
    judgment_uses: list[ReportJudgmentUse] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="Cite the saved judgments this passage adopts directly. Select a question "
        "when shared or mark a past position historical. Independent readings of the same "
        "evidence need no judgment link. Keep original source and comparison citations.",
    )
    comparison_refs: list[ComparisonRef] = Field(
        default_factory=list,
        description="Render these exact saved comparisons here. Write the implication in prose; "
        "the report supplies the counts or weight sums, denominator and contrast from the record.",
    )


SourceUse = Literal["lead", "bibliography", "method", "passage", "author_view", "empirical"]


class ReportPiece(Model):
    id: str = Field(
        default_factory=lambda: "p_" + uuid4().hex[:16],
        pattern=r"^p_[a-f0-9]{16}$",
        description="Omit for a new piece. Copy exactly from the base to keep its identity.",
    )

    @model_validator(mode="before")
    @classmethod
    def saved_position(cls, value, info: ValidationInfo):
        if info.context and info.context.get("saved_report") and part_field(value, "id") is None:
            raise ValueError("A saved piece must have its original ID.")
        return value


class ReportClaim(Claim, ComparisonSelection, ReportPiece):
    evidence_refs: list[str] = Field(default_factory=list)
    qualification: str = Field(default="", description="Additional scope not clear in the text.")
    judgment_kind: JudgmentKind | None = Field(default=None, exclude_if=lambda v: v is None)
    source_use: SourceUse | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="What this claim asks a citation to support. Use method for a method "
        "attribution alone, lead or bibliography for discovery and identification, passage "
        "for observed wording, author_view for an author's interpretation and empirical "
        "for a reported study result. A source claim defaults to passage. For an example "
        "from a data upload cite its actual text in evidence_refs. Report this study's "
        "own calculations as program_fact, even when citing a published method.",
    )
    method_references: list[str] = Field(
        default_factory=list,
        description="Canonical URLs from method_references for the published methods used in "
        "this paragraph. Use source_refs for other works read during this study.",
    )
    source_refs: list[str] = Field(
        default_factory=list,
        description="Cite exact readings of literature (including uploads marked literature), "
        "web pages or definitions. An observed URL supports bibliography only. Put uploaded "
        "data, its accompanying notes and this study's calculations in evidence_refs.",
    )

    @model_validator(mode="before")
    @classmethod
    def accept_shared_claim(cls, value):
        return (
            value.model_dump() if isinstance(value, Claim) and not isinstance(value, cls) else value
        )


class ReportCodeArtifact(ComparisonSelection, ReportPiece):
    kind: Literal["artifact"] = "artifact"
    run_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    caption: str = ""


class ReportVisualizationFigure(ComparisonSelection, ReportPiece):
    kind: Literal["visualization"] = "visualization"
    visualization_id: str = Field(min_length=1)
    reading: "VisualizationView | None" = None
    object_keys: list[str] = Field(default_factory=list)
    caption: str = ""

    def original(self):
        return VisualizationReference(
            visualization_id=self.visualization_id, reading=self.reading,
            object_keys=self.object_keys or None,
        )

    def saved_view_key(self):
        """Identify the rendered source view independently of its accompanying text."""
        return self.model_dump_json(
            include={"visualization_id", "reading", "object_keys"}
        )


class ReportHeading(ReportPiece):
    kind: Literal["heading"] = "heading"
    title: str = Field(min_length=1)
    level: Literal[1, 2, 3] = 1


class ReportParagraph(ReportPiece):
    kind: Literal["paragraph"] = "paragraph"
    claims: list[ReportClaim] = Field(
        min_length=1,
        description="Continuous prose. Split only where evidence or application differs.",
    )


class ReportQuotation(ReportClaim):
    kind: Literal["quotation"] = "quotation"
    locator: str = Field(min_length=1, description="Page or original passage for verbatim text.")
    translation: str = ""


class GlossPair(Model):
    form: str = Field(min_length=1)
    gloss: str = Field(min_length=1)


class ReportExample(ReportClaim):
    kind: Literal["example"] = "example"
    language: str = Field(min_length=1)
    locator: str = Field(min_length=1, description="Original example number, page or record.")
    glosses: list[GlossPair] = Field(
        default_factory=list,
        description="Aligned form and gloss pairs, in order. Preserve the original in text.",
    )
    translation: str = Field(min_length=1)
    transcription_note: str = ""


class ReportTable(ReportClaim):
    kind: Literal["table"] = "table"
    columns: list[str] = Field(min_length=1, description="Authored table. Put caption in text.")
    rows: list[list[str]] = Field(min_length=1)

    @model_validator(mode="after")
    def check_width(self):
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("Each row must match the authored table's columns.")
        return self


ReportBlock = Annotated[
    ReportHeading | ReportParagraph | ReportExample | ReportQuotation | ReportTable
    | ReportCodeArtifact | ReportVisualizationFigure,
    Field(discriminator="kind"),
]


class ReportDraft(Model):
    title: str = Field(min_length=1)
    blocks: list[ReportBlock] = Field(
        min_length=1,
        description="Author order. Use heading levels for sections, methods or appendices. "
        "Use artifact for saved calculations and visualization for a saved view.",
    )

    @classmethod
    def from_saved(cls, document, *, citations=()):
        """Open addressed prose without ever allocating replacement positions."""
        message = (
            "无法核对这版报告的正文或引用位置。请查看原版 HTML，"
            "从正文完整的版本继续修订，或另起新稿。"
        )
        try:
            draft = cls.model_validate(document, context={"saved_report": True})
        except ValidationError as exc:
            raise ConflictError(message) from exc
        if citations:
            paths = {path for path, _ in draft.located_parts()}
            if any(part_field(cite, "claim_path") not in paths for cite in citations):
                raise ConflictError(message)
        return draft

    def located_blocks(self):
        return located_blocks(self)

    def pieces(self):
        for block in self.blocks:
            yield block
            if isinstance(block, ReportParagraph):
                yield from block.claims

    @model_validator(mode="after")
    def distinct_positions(self):
        ids = [piece.id for piece in self.pieces()]
        if len(set(ids)) != len(ids):
            raise ValueError("Use each piece ID once. Omit the ID for a new occurrence.")
        if all(isinstance(block, ReportHeading) for block in self.blocks):
            raise ValueError("Provide report content in addition to headings.")
        return self

    def check_origin(self, previous):
        """Only a piece read from this exact base may carry an existing identity."""
        old = {} if previous is None else {part.id: type(part) for part in previous.pieces()}
        for part in self.pieces():
            if "id" in part.model_fields_set and old.get(part.id) is not type(part):
                raise ReportContentError(
                    f"{part.id} does not identify this kind of piece in the base edition. "
                    "Use revision_of with the exact base. Omit IDs on new pieces."
                )

    def claims(self):
        return [claim for _, claim in self.located_claims()]

    def located_claims(self):
        return located_claims(self)

    def located_parts(self):
        return located_parts(self)

    def judgment_record_ids(self):
        return {
            ref.record_id
            for _, part in self.located_parts()
            for ref in (*part.comparison_refs, *part.judgment_uses)
        }


class ReportEvidence(Model):
    quantities: list[CitedQuantity] = Field(default_factory=list, exclude_if=lambda v: not v)
    judgment_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    judgment_question_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    workbench_objects: list[RecordTarget] = Field(default_factory=list, exclude_if=lambda v: not v)
    reference: str
    source_reference: str | None = None
    reading_scope: str | None = None
    access: (
        Literal["owner_upload", "collection", "web", "public_data", "method_catalogue"] | None
    ) = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    tool: str
    value: JsonValue = None
    research_id: str | None = None


class ReportedItem(Model):
    manifest: str
    run_id: str
    item: ScientificItem
    uses: list[str]


class ReportWarning(ReadingIssue):
    """An unassigned warning still has a definite source manifest."""

    manifest: str


class ReportCalculation(Model):
    run_id: str
    title: str
    language: str
    script_sha256: str
    scripts: dict[str, str]
    environment: dict[str, JsonValue]
    inputs: list[dict[str, JsonValue]]
    artifacts: dict[str, str]
    unassigned: list[ReportWarning] = Field(default_factory=list)


class ReportScience(Model):
    results: list[ReportedItem]
    calculations: list[ReportCalculation]
    editions: list[EditionUse] = Field(default_factory=list, exclude_if=lambda v: not v)
