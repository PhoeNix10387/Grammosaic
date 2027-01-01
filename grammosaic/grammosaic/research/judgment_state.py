"""Research decisions name an application of a finding, not a new copy of its text."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from grammosaic.platform.contracts import Model
from grammosaic.research.claims import ClaimBasis, ScopeBasis
from grammosaic.research.objects import ChoiceOrigin, Operation, RecordTarget

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
JudgmentKind = Literal["hypothesis", "observation", "interpretation"]
ArgumentRole = Literal["support", "limit", "challenge"]
Reading = Literal["current", "pending", "history"]
ResearcherInstruction = Annotated[
    Text,
    Field(description=(
        "Only for the researcher's explicit decision or delegation for this particular use, "
        "quote their exact words from the current request. Leave null for your own evaluation, "
        "organizing, reading or a follow-up question."
    )),
]


class QuestionAdoption(Model):
    kind: Literal["adopt"]
    question_id: str
    condition: Text
    basis: RecordTarget
    analysis_id: str | None = Field(
        default=None, description="Select a leading analysis only if decided."
    )
    previous_id: str | None = Field(
        default=None, description="Decision being replaced in this question."
    )


class EvidenceRole(Model):
    """What one exact observation contributes to this claim in this question."""

    source: RecordTarget = Field(
        description="Original location, including the cited rows, marks or passage when known."
    )
    role: ArgumentRole
    reason: Text = Field(description="How this observation bears on the claim.")
    scope: Text | None = Field(default=None, exclude_if=lambda v: v is None)
    impact: Text | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Which part of the interpretation this changes or leaves intact.",
    )
    distinguish_by: Text | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="An observable difference that would discriminate the explanations.",
    )


class EvidencePosition(EvidenceRole):
    decision_id: str
    origin: ChoiceOrigin
    instruction: str | None = Field(default=None, exclude_if=lambda v: v is None)


def remaining_evidence(originals, roles):
    """A classified position has one reader even if its original was already cited."""
    located = {item.source.location_key() for item in roles}
    return [item for item in originals if not located or item.location_key() not in located]


class QuestionApplication(Model):
    kind: Literal["apply"]
    question_id: str
    record_id: str
    scope_basis: ScopeBasis | None = Field(
        default=None, description="Override the finding's default only for this question."
    )
    concept_ids: list[str] | None = Field(
        default=None,
        description="Question concepts used for interpretation. [] for a purely descriptive claim.",
    )
    evidence_roles: list[EvidenceRole] = Field(default_factory=list, exclude_if=lambda v: not v)


class QuestionAssessment(Model):
    kind: Literal["retain", "narrow", "revise", "coexist", "withdraw", "challenge"]
    question_id: str
    record_id: str
    previous_id: str = Field(description="Current use's last decision in this question.")
    resulting_record_id: str | None = Field(
        default=None,
        description="Use a distinct finding for revise/coexist only. Otherwise null. "
        "Narrow keeps the original finding under the conditions stated in reason.",
    )
    addressed: list[str] = Field(
        default_factory=list,
        description="Only the specific outstanding changes examined in this assessment.",
    )
    evidence_roles: list[EvidenceRole] = Field(
        default_factory=list, exclude_if=lambda v: not v,
        description="New grounds for this challenge, retain or narrow decision only.",
    )


class FactCorrection(Model):
    kind: Literal["correct_fact"]
    source: RecordTarget = Field(
        description="Exact erroneous original or selected part, across questions."
    )
    replacement: RecordTarget | None = None


Decision = Annotated[
    QuestionAdoption | QuestionApplication | QuestionAssessment | FactCorrection,
    Field(discriminator="kind"),
]


class DecideJudgment(Operation):
    decision: Decision
    instruction: ResearcherInstruction | None = Field(default=None, exclude_if=lambda v: v is None)
    reason: Text = Field(
        description="Why this changes the interpretation, or why it can be retained."
    )


class ChangedBasis(Model):
    target: RecordTarget
    extent: Literal["exact", "uncertain"]


class ReviewCause(Model):
    id: str
    kind: Literal[
        "condition", "concept", "intent", "fact", "uncertain", "objection", "support", "material"
    ]
    reason: str
    source: RecordTarget | None = None


class PairingChoice(Model):
    """A researcher's disposition of a specific frozen scenario, local to a question."""

    kind: Literal["pairing"]
    question_id: Text
    expected_question_version: int = Field(ge=1)
    sample_ref: Text
    scenario_ref: Text
    disposition: Literal["adopt", "reject", "defer", "compare", "withdraw"]
    previous_id: str | None


class DecidePairing(Operation):
    decision: PairingChoice
    reason: Text


class KnowledgeChoice(Model):
    """One edition for a named use. Other purposes, even within the question, are independent."""
    kind: Literal["knowledge"]
    question_id: Text
    expected_question_version: int = Field(ge=1)
    purpose: Text = Field(
        description=(
            "What is being classified or interpreted. Reuse "
            "the current purpose verbatim to replace its choice."
        )
    )
    edition_id: Text | None = Field(
        description=(
            "Exact study edition, or null to release "
            "this use. Never a floating latest edition."
        )
    )
    previous_id: Text | None = Field(
        description=(
            "Last decision for this question and purpose, "
            "including a release. Null for the first adoption."
        )
    )
    change: Literal["criterion", "source", "exception", "correction", "coverage", "combined"] = (
        "criterion"
    )


class DecideKnowledge(Operation):
    decision: KnowledgeChoice
    reason: Text
    instruction: Text | None = Field(
        default=None,
        description=(
            "Quote the user's explicit direction to "
            "adopt or release this version for this use."
        ),
    )


class QuestionChange(Model):
    id: str
    decision: Decision | PairingChoice | KnowledgeChoice
    reason: str
    origin: ChoiceOrigin
    instruction: str | None = Field(default=None, exclude_if=lambda v: v is None)
    created_at: str
    # Which exact versions were considered. No copy of contents, tables or prior answers.
    question_version: int | None = None
    concept_versions: dict[str, int] = Field(default_factory=dict)
    adoption_id: str | None = None
    reviewed: list[ReviewCause] = Field(default_factory=list, exclude_if=lambda value: not value)
    affected: list[ChangedBasis] = Field(default_factory=list, exclude_if=lambda value: not value)
    expanded_from: list[str] = Field(default_factory=list, exclude_if=lambda value:not value)

    @property
    def by_researcher(self):
        return self.origin.actor == "user" or self.instruction is not None


class QuestionUse(Model):
    question_id: str
    question: str = ""
    record_id: str
    scope_basis: ScopeBasis
    scope_limit: str | None = Field(default=None, exclude_if=lambda value: value is None)
    decision_id: str
    researcher_confirmed: bool = False
    decision: str
    reason: str
    origin: ChoiceOrigin
    status: Reading = "current"
    causes: list[ReviewCause] = Field(default_factory=list)
    predecessor: str | None = None
    successor: str | None = None
    evidence_roles: list[EvidencePosition] = Field(default_factory=list, exclude_if=lambda v: not v)

    @property
    def argument_roles(self):
        return list(dict.fromkeys(item.role for item in self.evidence_roles))

    @property
    def citation_limit(self):
        """Keep the precise boundary in force when a passage cites this use."""
        notes = [self.scope_limit]
        for item in self.evidence_roles:
            if item.role == "limit":
                notes.extend([item.scope, item.impact or item.reason])
        return "\n".join(dict.fromkeys(filter(None, notes))) or None

    def explanation(self, *, first_cause_only=False):
        """A later review reason never takes the place of a restriction on use."""
        causes = self.causes[:1] if first_cause_only else self.causes
        reasons = [cause.reason for cause in causes] or [self.reason]
        if self.scope_limit:
            reasons.append(self.scope_limit)
        return "\n".join(dict.fromkeys(reasons))


class RecordObjection(Model):
    """An open objection to a record or its predecessor, without a local decision."""

    record_id: str
    summary: str
    origin: ChoiceOrigin | None = Field(default=None, exclude_if=lambda v: v is None)
    challenges_record_ids: list[str]


class QuestionAnswer(QuestionUse):
    title: str
    finding_origin: ChoiceOrigin | None = Field(default=None, exclude_if=lambda v: v is None)
    basis: ClaimBasis | None = Field(default=None, exclude_if=lambda v: v is None)
    judgment_kind: JudgmentKind | None = None
    evidence_scope: str | None = None
    limitations: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    statement: str
    qualification: str | None = None
    evidence: list[RecordTarget] = Field(default_factory=list)
    record_objections: list[RecordObjection] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )


class JudgmentTransition(Model):
    """Addresses on either side of a decision, never copies of the underlying evidence."""

    change_id: str
    before: RecordTarget | None = None
    after: RecordTarget | None = None


class JudgmentReading(Model):
    question_id: str
    question: str
    version: int
    adoption: QuestionChange | None = None
    knowledge: list[QuestionChange] = Field(default_factory=list,exclude_if=lambda value:not value)
    answers: list[QuestionAnswer]
    has_judgment_changes: bool = False
    transitions: list[JudgmentTransition] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    changes: list[QuestionChange] = Field(default_factory=list, exclude_if=lambda value: not value)
