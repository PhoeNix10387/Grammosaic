"""Shared research memory, provenance bindings and correction commands."""

from typing import Annotated, Literal, get_args

from pydantic import Field, StringConstraints

from grammosaic.data.measurements.models import ContentReference
from grammosaic.platform.contracts import Model
from grammosaic.research.claims import ClaimBasis, ScopeBasis
from grammosaic.research.judgment_state import JudgmentKind as JudgmentKind
from grammosaic.research.judgment_state import QuestionUse, ReviewCause
from grammosaic.research.key_comparisons import ResolvedKeyComparison
from grammosaic.research.objects import ChoiceOrigin, Operation, RecordTarget
from grammosaic.research.quantity_readings import CitedQuantity

NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def record_retired(entry):
    """Test the original record, independently of its uses as an answer."""
    if isinstance(entry, dict):
        return (
            entry.get("status") == "superseded"
            or entry.get("action") == "retire"
            or bool(entry.get("superseded_by"))
        )
    return entry.status == "superseded" or entry.action == "retire" or bool(entry.superseded_by)


def record_reading(entry, *, question_id=None):
    """Reading role derived from saved disposition, never from scientific prose.

    A current hypothesis is still a hypothesis. Closing a study does not revise
    its findings; explicit replacement/withdrawal remains the source of truth.
    """
    if record_retired(entry):
        return "history"
    if isinstance(entry, dict):
        status = entry.get("status", "active")
        record_type, closure = entry.get("record_type"), entry.get("closure_review")
    else:
        status = entry.status
        record_type, closure = entry.record_type, entry.closure_review
    if closure is not None:
        return "closure"
    uses = (
        entry.get("question_uses")
        if isinstance(entry, dict)
        else getattr(entry, "question_uses", None)
    )
    if uses:
        states = {
            u["status"] if isinstance(u, dict) else u.status
            for u in uses
            if question_id is None
            or (u["question_id"] if isinstance(u, dict) else u.question_id) == question_id
        }
        if not states or states == {"history"}:
            return "history"
        return "pending" if "pending" in states else "current"
    if status == "needs_review" or (
        entry.get("fact_checks") if isinstance(entry, dict) else getattr(entry, "fact_checks", None)
    ):
        return "pending"
    return "current" if record_type == "finding" else "context"


def reading_status(entry):
    """Unscoped status for lists. QuestionUse remains authoritative for each application."""

    def get(key):
        return entry.get(key) if isinstance(entry, dict) else getattr(entry, key, None)

    if get("action") == "retire" or get("status") == "superseded":
        return get("status")
    if get("question_uses") or get("fact_checks"):
        return {"history": "superseded", "pending": "needs_review", "current": "active"}.get(
            record_reading(entry), get("status")
        )
    return get("status")


def routine_operation(entry):
    """A recorded assistant action whose original is readable and has no outstanding judgment."""
    return (
        entry.get("read_by_id")
        and entry["id"].startswith("operation:")
        and entry.get("reading_role") == "context"
        and entry.get("status") == "active"
        and (entry.get("origin") or {}).get("actor") == "assistant"
        and not any(entry.get(k) for k in (
            "superseded_by", "supersedes", "pending_impacts", "judgment_review", "concern",
            "limitations", "qualification", "review_reasons", "challenges_record_ids",
        ))
    )


def study_wide_guidance(entry):
    """An unbound observation has no declared scope. Only guidance can apply by default."""
    def field(key):
        return entry.get(key) if isinstance(entry, dict) else getattr(entry, key)

    return field("record_type") == "expert_guidance" and not any(
        field(key) for key in (
            "targets", "material_dependencies", "related_record_ids", "challenges_record_ids"
        )
    )


class ScientificConcern(Model):
    question: NonBlankText
    why_it_matters: NonBlankText = Field(
        description="Why this question can affect the scientific conclusion."
    )
    status: Literal["open", "addressed", "unavailable", "not_applicable"]
    conclusion_impact: NonBlankText = Field(
        description="Actual impact on the conclusion, or the uncertainty while unresolved."
    )
    next_step_or_reason: NonBlankText = Field(
        description="Useful next step, or why the concern is addressed, "
        "unavailable or inapplicable."
    )
    expected_answer_change: NonBlankText | None = Field(
        default=None,
        description="How plausible outcomes of the proposed next step would change "
        "the answer, its scope or the recommended work; not a claim that work occurred.",
    )


class ClosureReview(Model):
    outcome: Literal["supported", "evidence_limited", "incomplete"] = Field(
        description="Scientific assessment of the current answer; never a numerical pass gate."
    )
    answer: NonBlankText
    stop_reason: NonBlankText = Field(
        description="Why the present work can stop, including unavailable evidence "
        "or interrupted work."
    )
    remaining_uncertainties: list[NonBlankText] = Field(default_factory=list)


class JudgmentReview(Model):
    reviewed_record_id: NonBlankText = Field(
        description="Exact saved finding revision actually checked."
    )
    trigger_record_ids: list[NonBlankText] = Field(
        min_length=1,
        description="Exact saved changes or objections actually considered; historical "
        "change references, not supporting evidence. Later changes require another check.",
    )
    outcome: Literal["retain", "revise", "withdraw", "coexist", "pending"] = Field(
        description="retain keeps the judgment under its stated conditions for these "
        "changes without certifying truth; revise narrows or changes it; withdraw stops "
        "maintaining it; coexist preserves separately justified conditions or explanations; "
        "pending leaves a specific scientific check unresolved.",
    )
    reason: NonBlankText = Field(
        description="Scientific reason for this disposition and any remaining uncertainty; "
        "cite actual support through the enclosing record's existing evidence fields."
    )
    resulting_record_id: NonBlankText | None = Field(
        default=None,
        description="Existing finding kept alongside the reviewed finding for coexist. "
        "Revision and withdrawal instead use the enclosing record's supersedes.",
    )


MaterialAspect = Literal[
    "measurement", "interpretations", "scope", "included_codes", "representation"
]
MATERIAL_ASPECTS = get_args(MaterialAspect)


class JudgmentCheck(Model):
    record_id: str
    judgment_review: JudgmentReview


class MaterialDependency(Model):
    adoption: ContentReference
    aspects: list[MaterialAspect] = Field(
        default_factory=lambda: list(MATERIAL_ASPECTS),
        min_length=1,
    )
    reason: NonBlankText


class JudgmentImpact(Model):
    check_record_id: str | None = Field(default=None, description="For an inherited impact, check this upstream finding against trigger_record_id. Its disposition also updates downstream readings.")
    trigger_record_id: str
    kind: Literal["material_adoption", "supporting_record"]
    dependency_record_id: str | None = None
    material_id: str | None = None
    adoption: ContentReference | None = None
    changed_aspects: list[MaterialAspect] = Field(default_factory=list)
    reason: str


class ObservedSourceReading(Model):
    reference: str
    scope: str
    text_origins: dict[str, str] = Field(default_factory=dict)


class MemoryEntry(Model):
    id: str
    kind: Literal["decision", "evidence", "open_question", "suggestion", "researcher_note"]
    text: str
    status: Literal["active", "superseded", "needs_review"] = "active"
    review_reasons: list[str] = Field(
        default_factory=list,
        description=(
            "Direct issues with the evidence. Changes and assessments have their own records."
        ),
    )
    source_task: str | None = None
    source_revision: int | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    quantity_readings: list[CitedQuantity] = Field(default_factory=list, exclude_if=lambda v: not v)
    source_readings: list[ObservedSourceReading] = Field(
        default_factory=list, description="Saved acquisition scope at each located source reference."
    )
    supersedes: str | None = None
    superseded_by: str | None = None
    action: Literal["note", "correct", "retire"] | None = None
    content: str | None = None
    evidence_scope: NonBlankText | None = None
    scope_basis: ScopeBasis = "unspecified"
    question_uses: list[QuestionUse] = Field(default_factory=list, exclude_if=lambda uses: not uses)
    fact_checks: list[ReviewCause] = Field(default_factory=list, exclude_if=lambda causes: not causes)
    key_comparisons: list[ResolvedKeyComparison] = Field(default_factory=list)
    qualification: str | None = None
    limitations: list[str] = Field(default_factory=list)
    basis: ClaimBasis | None = None
    title: str | None = None
    summary: str | None = None
    record_type: Literal["finding", "expert_guidance", "reason"] | None = None
    judgment_kind: JudgmentKind | None = None
    research_question: NonBlankText | None = None
    origin: ChoiceOrigin | None = None
    recorder: ChoiceOrigin | None = None
    source_message: str | None = None
    source_message_event_id: int | None = None
    operation: dict | None = None
    created_at: str | None = None
    evidence_objects: list[RecordTarget] = Field(
        default_factory=list, exclude_if=lambda objects: not objects,
        description="Original research objects identified by cited readings. These links locate evidence; targets declare what the judgment concerns.",
    )
    targets: list[RecordTarget] = Field(default_factory=list)
    related_record_ids: list[str] = Field(default_factory=list)
    challenges_record_ids: list[NonBlankText] = Field(default_factory=list)
    reconsider_when: NonBlankText | None = None
    motivates: list[RecordTarget] = Field(default_factory=list)
    concern: ScientificConcern | None = None
    closure_review: ClosureReview | None = None
    judgment_review: JudgmentReview | None = None
    judgment_checks: list[JudgmentCheck] = Field(default_factory=list)
    material_dependencies: list[MaterialDependency] = Field(default_factory=list)
    pending_impacts: list[JudgmentImpact] = Field(default_factory=list)

    @property
    def review_summary(self) -> list[str]:
        """Short version for receipts without the detailed checks and dependencies."""
        pending = (
            check.judgment_review.reason
            for check in self.judgment_checks
            if check.judgment_review.outcome == "pending"
        )
        reasons = [*self.review_reasons, *(i.reason for i in self.pending_impacts), *pending]
        return list(dict.fromkeys(reasons))

    @property
    def revision_reason(self) -> str | None:
        """Only the review that changed this exact predecessor explains the edge."""
        review = self.judgment_review
        if review and review.reviewed_record_id == self.supersedes and review.outcome in {"revise", "withdraw"}:
            return review.reason
        return None

    @classmethod
    def from_saved(cls, payload):
        # A projected read is disposable. Only locations resolved at write time persist.
        data = dict(payload)
        data["evidence_objects"] = data.pop("cited_locations", [])
        return cls.model_validate(data)


class ResearchMemory(Model):
    version: int
    research_id: str
    entries: list[MemoryEntry]


class CorrectMemory(Operation):
    expected_version: int = Field(ge=0)
    entry_id: str | None = None
    text: str = Field(min_length=1, max_length=20000)
    action: Literal["note", "correct", "retire"] = "note"
