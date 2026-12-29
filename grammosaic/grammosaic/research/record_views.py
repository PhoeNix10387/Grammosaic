"""Compact current findings over exact saved research objects."""

from typing import Literal

from pydantic import Field

from grammosaic.platform.contracts import Model
from grammosaic.research.claims import Claim
from grammosaic.research.judgment_state import QuestionUse, ReviewCause
from grammosaic.research.key_comparisons import ResolvedKeyComparison
from grammosaic.research.memory_contracts import (
    JudgmentCheck,
    JudgmentImpact,
    ScientificConcern,
    record_reading,
)
from grammosaic.research.objects import ChoiceOrigin, RecordTarget
from grammosaic.research.quantity_readings import CitedQuantity


class ResearchFindingGuidance(Model):
    id: str
    summary: str
    origin: ChoiceOrigin | None = None


class ResearchFindingConcern(Model):
    id: str
    summary: str
    concern: ScientificConcern


class ResearchFinding(Model):
    id: str
    title: str | None = None
    summary: str
    source_task: str
    created_at: str
    claim: Claim
    status: Literal["active", "needs_review"]
    question_uses: list[QuestionUse] = Field(default_factory=list, exclude_if=lambda uses: not uses)
    fact_checks: list[ReviewCause] = Field(default_factory=list, exclude_if=lambda uses: not uses)
    corrected: bool = False
    origin: ChoiceOrigin | None = None
    supersedes: str | None = None
    related_record_ids: list[str] = Field(default_factory=list)
    linked_guidance: list[ResearchFindingGuidance] = Field(default_factory=list)
    linked_concerns: list[ResearchFindingConcern] = Field(default_factory=list)
    artifact_names: list[str]
    code_targets: list[RecordTarget] = Field(default_factory=list)
    cited_code_targets: list[RecordTarget] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evidence_scope: str | None = None
    quantity_readings: list[CitedQuantity] = Field(default_factory=list, exclude_if=lambda v: not v)
    key_comparisons: list[ResolvedKeyComparison] = Field(default_factory=list)
    research_question: str | None = None
    concern: ScientificConcern | None = None
    reconsider_when: str | None = None
    judgment_checks: list[JudgmentCheck] = Field(default_factory=list)
    pending_impacts: list[JudgmentImpact] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list, exclude_if=lambda reasons: not reasons)


def project_findings(records, matches, target_kind):
    from grammosaic.research.records import unresolved_challenges

    findings = []
    current = [
        entry for entry in records if entry.status != "superseded" and entry.action != "retire"
    ]
    for entry in current:
        if entry.record_type != "finding" or record_reading(entry) not in {"current", "pending"}:
            continue
        targets = [target for target in entry.targets if matches(target)]
        cited = (
            [target for target in entry.evidence_objects if matches(target)]
            if target_kind == "code" else []
        )
        matched = [*targets, *cited]
        if not matched:
            continue
        linked_guidance = [
            ResearchFindingGuidance(
                id=item.id,
                summary=item.summary or item.content or item.text,
                origin=item.origin,
            )
            for item in current
            if item.record_type == "expert_guidance" and item.id in entry.related_record_ids
        ]
        linked_concerns = []
        for item in unresolved_challenges(records, entry.id):
            if not item.concern:
                continue
            scoped_targets = [target for target in item.targets if target.kind == target_kind]
            if scoped_targets and not any(
                (target.artifact_name is None or matches(target))
                and target.overlaps(finding_target)
                for target in scoped_targets for finding_target in matched
            ):
                continue
            linked_concerns.append(
                ResearchFindingConcern(
                    id=item.id,
                    summary=item.summary or item.content or item.text,
                    concern=item.concern,
                )
            )
        findings.append(
            ResearchFinding(
                id=entry.id,
                title=entry.title,
                summary=entry.summary or entry.content or entry.text,
                evidence_scope=entry.evidence_scope,
                quantity_readings=entry.quantity_readings,
                key_comparisons=entry.key_comparisons,
                source_task=entry.source_task or "",
                created_at=entry.created_at or "",
                claim=Claim(
                    text=entry.content or entry.text,
                    basis=entry.basis or "unknown",
                    scope_basis=entry.scope_basis,
                    evidence_refs=entry.evidence_refs,
                    qualification=entry.qualification or "",
                    citation_status=(
                        "unresolved" if record_reading(entry) == "pending" else "resolved"
                    ),
                ),
                status="needs_review" if record_reading(entry) == "pending" else "active",
                question_uses=entry.question_uses,
                fact_checks=entry.fact_checks,
                corrected=entry.action == "correct",
                origin=entry.origin,
                supersedes=entry.supersedes,
                related_record_ids=entry.related_record_ids,
                linked_guidance=linked_guidance,
                linked_concerns=linked_concerns,
                artifact_names=sorted({t.artifact_name for t in matched if t.artifact_name}),
                code_targets=[
                    target for target in entry.targets if target.kind == "code"
                ] if target_kind == "code" else [],
                cited_code_targets=cited,
                limitations=entry.limitations,
                research_question=entry.research_question,
                concern=entry.concern,
                reconsider_when=entry.reconsider_when,
                judgment_checks=entry.judgment_checks,
                pending_impacts=entry.pending_impacts,
                review_reasons=entry.review_reasons,
            )
        )
    return sorted(findings, key=lambda finding: (finding.created_at, finding.id))


def read_findings(service, owner, research_id, target_kind, target_id):
    from grammosaic.research.records import read_records, validate_targets

    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        target = RecordTarget(kind=target_kind, id=target_id)
        validate_targets(session, research, [target])
        return project_findings(
            read_records(session, research),
            lambda item: item.kind == target_kind and item.id == target_id,
            target_kind,
        )
