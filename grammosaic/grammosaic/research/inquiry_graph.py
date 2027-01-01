"""A reading of existing question applications, never a second store of judgments."""

from typing import Literal

from pydantic import Field

from grammosaic.platform.contracts import Model
from grammosaic.research.claims import ClaimBasis, ScopeBasis
from grammosaic.research.judgment_state import ArgumentRole, JudgmentKind
from grammosaic.research.memory_contracts import record_reading
from grammosaic.research.objects import ChoiceOrigin, RecordTarget


class GraphRate(Model):
    label: str
    numerator: str
    denominator: str
    rate: float


class GraphComparison(Model):
    # This index addresses the record's sealed comparison, including both row selectors.
    index: int
    outcome: str
    scope: str
    weighting: str | None = None
    focal: GraphRate
    reference: GraphRate | None = None
    difference: float | None = None


class GraphPosition(Model):
    question_id: str
    status: Literal["current", "pending"]
    decision: str
    reason: str
    origin: ChoiceOrigin | None = Field(default=None, exclude_if=lambda value: value is None)
    scope_basis: ScopeBasis = "unspecified"
    scope_limit: str | None = Field(default=None, exclude_if=lambda value: value is None)
    researcher_confirmed: bool = False
    argument_roles: list[ArgumentRole] = Field(default_factory=list, exclude_if=lambda v: not v)
    argument_analysis_ids: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)


class GraphFinding(Model):
    id: str
    title: str
    statement: str
    qualification: str | None = None
    judgment_kind: JudgmentKind | None = None
    basis: ClaimBasis | None = Field(default=None, exclude_if=lambda value: value is None)
    origin: ChoiceOrigin | None = Field(default=None, exclude_if=lambda value: value is None)
    evidence_scope: str | None = Field(default=None, exclude_if=lambda value: value is None)
    readings: list[RecordTarget] = Field(default_factory=list, exclude_if=lambda v: not v)
    positions: list[GraphPosition]
    # Placement (the subject) and the work actually cited are deliberately distinct.
    analysis_ids: list[str]
    cited_analysis_ids: list[str]
    cited_records: list[str]
    challenges_record_ids: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    comparisons: list[GraphComparison] = Field(default_factory=list, exclude_if=lambda v: not v)


def _rate(group, weighted):
    return GraphRate(
        label=group.label,
        numerator=str(group.numerator_weight if weighted else group.numerator_count),
        denominator=str(group.denominator_weight if weighted else group.denominator_count),
        rate=group.rate,
    )


def comparison_reading(index, value):
    return GraphComparison(
        index=index,
        outcome=value.outcome,
        scope=value.scope,
        weighting=value.weighting,
        focal=_rate(value.focal, value.weighting),
        reference=_rate(value.reference, value.weighting) if value.reference else None,
        difference=value.difference,
    )


def graph_findings(analyses, entries, *, grouped):
    """Project one fact once even when several branches disagree about its use.

    No artifact reads, no matching names, no edges inferred from temporal proximity.
    A target can place a local observation but does not by itself supply evidence.
    """
    owners = {}
    for work in analyses:
        owners["analysis", work["id"]] = work["id"]
        for kind, field in (
            ("code", "code_run_ids"),
            ("visualization", "visualization_ids"),
        ):
            for identity in work.get(field, ()):
                owners[kind, identity] = work["id"]

    def linked(objects):
        return {owners[key] for obj in objects if (key := (obj.kind, obj.id)) in owners}

    for entry in sorted(entries, key=lambda r: r.created_at or "", reverse=True):
        if entry.record_type != "finding" or record_reading(entry) not in ("current", "pending"):
            continue
        # Unassigned observations retain their own reader when there are named questions.
        # A wholly withdrawn finding must never resurface as an unassigned observation.
        if not entry.question_uses and (grouped or record_reading(entry) != "current"):
            continue
        positions = [
            GraphPosition(
                question_id=use.question_id,
                status=use.status,
                decision=use.decision,
                reason=use.explanation(first_cause_only=True),
                origin=use.origin,
                scope_basis=use.scope_basis,
                scope_limit=use.scope_limit,
                researcher_confirmed=use.researcher_confirmed,
                argument_roles=use.argument_roles,
                argument_analysis_ids=sorted(linked(item.source for item in use.evidence_roles)),
            )
            for use in entry.question_uses
            if use.status != "history"
        ]
        cited = linked(entry.evidence_objects)
        for item in entry.key_comparisons:
            if item.member_source and (analysis := owners.get(("code", item.member_source.run_id))):
                cited.add(analysis)
            for group in (item.focal, item.reference):
                if group:
                    for source in (group.numerator, group.denominator):
                        for binding in source if isinstance(source, list) else [source]:
                            if analysis := owners.get(("code", binding.run_id)):
                                cited.add(analysis)
        subjects = {
            t.id for t in entry.targets if ("analysis", t.id) in owners and t.kind == "analysis"
        }
        yield GraphFinding(
            id=entry.id,
            title=entry.title if entry.title and entry.title != "研究发现" else "",
            statement=entry.summary or entry.content or entry.text,
            qualification=entry.qualification or next(iter(entry.limitations), None),
            judgment_kind=entry.judgment_kind,
            basis=entry.basis,
            origin=entry.origin,
            evidence_scope=entry.evidence_scope,
            readings=[
                target for target in entry.evidence_objects
                if target.kind in {"passage", "code", "observation"} or (
                    target.kind == "common_sample" and target.sample_reading
                    and target.sample_reading.axes and not target.sample_reading.cell
                    and target.sample_reading.member_index is None
                )
            ],
            positions=positions,
            analysis_ids=sorted(subjects or linked(entry.targets) or cited),
            cited_analysis_ids=sorted(cited),
            cited_records=list(
                dict.fromkeys(
                    [
                        *(t.id for t in entry.evidence_objects if t.kind == "record"
                          and t.id not in entry.challenges_record_ids),
                        *entry.related_record_ids,
                    ]
                )
            ),
            challenges_record_ids=entry.challenges_record_ids,
            comparisons=[comparison_reading(i, c) for i, c in enumerate(entry.key_comparisons)],
        )
