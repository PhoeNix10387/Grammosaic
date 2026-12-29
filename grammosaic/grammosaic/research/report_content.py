"""Report claims, cited readings and scientific results shared by drafts and saved editions."""

from typing import Literal

from pydantic import Field, JsonValue, model_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.claims import Claim
from grammosaic.research.code_results import ReadingIssue, ScientificItem
from grammosaic.research.judgment_state import JudgmentKind
from grammosaic.research.key_comparisons import ComparisonRef
from grammosaic.research.knowledge.models import EditionUse
from grammosaic.research.objects import RecordTarget, VisualizationView
from grammosaic.research.quantity_readings import CitedQuantity


def part_field(part, field, default=None):
    return part.get(field, default) if isinstance(part, dict) else getattr(part, field, default)


def located_claims(document):
    """Use the same paths in a typed draft and the frozen narrative, without rebuilding it."""
    yield "answer", part_field(document, "answer") or {}
    for section in ("introduction", "process"):
        for index, claim in enumerate(part_field(document, section, ())):
            yield f"{section}[{index}]", claim
    for index, finding in enumerate(part_field(document, "findings", ())):
        yield f"findings[{index}].claim", part_field(finding, "claim") or {}
    for index, claim in enumerate(part_field(document, "limitations", ())):
        yield f"limitations[{index}]", claim


def located_parts(document):
    yield from located_claims(document)
    for index, finding in enumerate(part_field(document, "findings", ())):
        for group in ("artifacts", "visualizations"):
            for offset, figure in enumerate(part_field(finding, group, ())):
                yield f"findings[{index}].{group}[{offset}]", figure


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


class ReportClaim(Claim, ComparisonSelection):
    judgment_kind: JudgmentKind | None = Field(default=None, exclude_if=lambda v: v is None)
    source_use: SourceUse | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="What this claim asks a citation to support. Use method for a method "
        "attribution alone, lead or bibliography for discovery and identification, passage "
        "for observed wording, author_view for an author's interpretation and empirical "
        "for a reported study result. A source claim defaults to passage. Report this study's "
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


class ReportCodeArtifact(ComparisonSelection):
    run_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    caption: str = ""


class ReportVisualizationFigure(ComparisonSelection):
    visualization_id: str = Field(min_length=1)
    reading: "VisualizationView | None" = None
    object_keys: list[str] = Field(default_factory=list)
    caption: str = ""

    def saved_view_key(self):
        """Identify the rendered source view independently of its accompanying text."""
        return self.model_dump_json(
            exclude={"caption", "comparison_refs", "judgment_uses", "result_refs"}
        )


class ReportFinding(Model):
    title: str = Field(min_length=1)
    claim: ReportClaim
    artifacts: list[ReportCodeArtifact] = Field(default_factory=list)
    visualizations: list[ReportVisualizationFigure] = Field(default_factory=list)


class ReportDraft(Model):
    title: str = Field(min_length=1)
    answer: ReportClaim = Field(
        description="Give the linguistic answer and its supported scope; let the findings "
        "carry the detailed numbers."
    )
    introduction: list[ReportClaim] = Field(
        default_factory=list,
        description="Open the standalone report with the phenomenon, question and its motivation. "
        "Cite original definitions and relevant prior work at the point of use.",
    )
    process: list[ReportClaim] = Field(
        default_factory=list,
        description="Explain the measurement, sample and decisions needed to understand "
        "the comparison.",
    )
    findings: list[ReportFinding] = Field(default_factory=list)
    limitations: list[ReportClaim] = Field(default_factory=list)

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


class ReportCalculation(Model):
    run_id: str
    title: str
    language: str
    script_sha256: str
    scripts: dict[str, str]
    environment: dict[str, JsonValue]
    inputs: list[dict[str, JsonValue]]
    artifacts: dict[str, str]
    unassigned: list[ReadingIssue] = Field(default_factory=list)


class ReportScience(Model):
    results: list[ReportedItem]
    calculations: list[ReportCalculation]
    editions: list[EditionUse] = Field(default_factory=list, exclude_if=lambda v: not v)
