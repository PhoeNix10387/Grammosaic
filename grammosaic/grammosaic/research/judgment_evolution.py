"""Project question-specific judgments from immutable findings and research decisions."""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Literal

from sqlalchemy import select

from grammosaic.app import storage as db
from grammosaic.errors import NotFoundError
from grammosaic.research import inquiry
from grammosaic.research.judgment_state import (
    FactCorrection,
    JudgmentReading,
    JudgmentTransition,
    QuestionAdoption,
    QuestionAnswer,
    QuestionApplication,
    QuestionAssessment,
    QuestionChange,
    QuestionUse,
    ReviewCause,
)
from grammosaic.research.objects import RecordTarget

Mode = Literal["current", "history", "changes"]


def changes(session, rid):
    row = db.JudgmentChangeRow
    return [
        QuestionChange.model_validate(value)
        for value in session.scalars(
            select(row.payload).where(row.research_id == rid).order_by(row.sequence)
        )
    ]


def _factual_links(entries, change, products):
    """A correction follows cited originals, never a shared title, analysis or discussion."""
    areas = [(change.decision.source, True)]
    areas.extend((link.target, link.extent == "exact") for link in change.affected)
    # A newly produced calculation may still consume the old, corrected file.
    # Use the same per-output declarations as the evidence reader. Mounted files alone
    # never establish an effect, and a whole-file declaration cannot confirm one row.
    seen = {(loc.model_dump_json(), exact) for loc, exact in areas}
    for target, exact in areas:
        for product, source in products:
            if not source.overlaps(target):
                continue
            certain = exact and source.evidence_for(target)
            key = product.model_dump_json(), certain
            if key not in seen:
                seen.add(key)
                areas.append((product, certain))
    for entry in entries:
        if entry.record_type != "finding":
            continue
        matched = False
        precise = False
        for target, exact in areas:
            if target.kind == "record" and entry.id == target.id:
                matched, precise = True, precise or exact
            for cited in entry.evidence_objects:
                if cited.overlaps(target):
                    matched = True
                    precise = precise or (exact and cited.evidence_for(target))
        if matched:
            entry.fact_checks.append(
                ReviewCause(
                    id=change.id,
                    kind="fact" if precise else "uncertain",
                    reason=change.reason
                    if precise
                    else "只能追溯到整份资料，尚不能确定所改部分是否参与了这项计算。"
                    + change.reason,
                    source=change.decision.source,
                )
            )


@dataclass
class _Use:
    """One application of an immutable finding within one question."""

    start: QuestionChange
    position: QuestionUse
    addressed: set[str] = field(default_factory=set)
    objections: list[ReviewCause] = field(default_factory=list)

    def require(self, cause):
        if self.position.status == "history" or cause.id in self.addressed:
            return False
        if any(c.id == cause.id for c in self.position.causes):
            return False
        self.position.causes.append(cause)
        self.position.status = "pending"
        return True


def _applications(events, records):
    uses = {}
    adoptions = {}

    def attach(event, identity, scope, predecessor=None):
        qid = event.decision.question_id
        if identity not in records:
            return
        position = QuestionUse(
            question_id=qid,
            record_id=identity,
            scope_basis=scope or records[identity].scope_basis,
            decision_id=event.id,
            researcher_confirmed=(
                event.origin.actor == "user" or records[identity].basis == "researcher_decision"
            ),
            decision=event.decision.kind,
            origin=event.origin,
            reason=event.reason,
            predecessor=predecessor,
        )
        uses[qid, identity] = _Use(event, position)

    for event in events:
        decision = event.decision
        if isinstance(decision, QuestionAdoption):
            adoptions[decision.question_id] = event
        elif isinstance(decision, QuestionApplication):
            attach(event, decision.record_id, decision.scope_basis)
        elif isinstance(decision, QuestionAssessment):
            use = uses.get((decision.question_id, decision.record_id))
            if not use or use.position.decision_id != decision.previous_id:
                continue
            pos = use.position
            pos.decision_id = event.id
            pos.decision = decision.kind
            pos.reason = event.reason
            pos.origin = event.origin
            # Dissent changes the latest event, not who can revise the original position.
            if decision.kind not in {"challenge", "coexist"} and event.origin.actor == "user":
                pos.researcher_confirmed = True
            use.addressed.update(decision.addressed)
            if decision.kind == "challenge":
                use.objections.append(
                    ReviewCause(id=event.id, kind="objection", reason=event.reason)
                )
            elif decision.kind == "narrow":
                # The observation is still usable under its original conditions.
                # Keep the limitation even if a later review supplies a new reason.
                pos.scope_basis = "frozen"
                pos.scope_limit = event.reason
            elif decision.kind in {"withdraw", "revise"}:
                pos.status = "history"
                pos.successor = decision.resulting_record_id
            if decision.kind not in {"revise", "coexist"}:
                continue
            existing = uses.get((decision.question_id, decision.resulting_record_id))
            if decision.resulting_record_id and (
                not existing or existing.position.status == "history"
            ):
                attach(event, decision.resulting_record_id, None, pos.record_id)
    return uses, adoptions


def _meaning(item):
    return item.content.definition, {
        (m.measurement.id, m.measurement.digest): (m.scope, m.limitation, m.rationale)
        for m in item.content.readings
    }


def _concept_changes(use, versions):
    qid = use.position.question_id
    questions = versions[qid]
    if questions:
        use.position.question = questions[max(questions)].content.text
    for number, question in questions.items():
        if (
            number > use.start.question_version
            and question.clarification
            and (use.position.scope_basis != "frozen" or use.start.concept_versions)
        ):
            use.require(
                ReviewCause(
                    id=f"{qid}@{number}",
                    kind="intent",
                    reason=question.clarification,
                    source=RecordTarget(kind="inquiry", id=qid, version=str(number)),
                )
            )
    if not questions:
        return
    active = questions[max(questions)].content
    for identity, number in use.start.concept_versions.items():
        chain = versions[identity]
        if identity not in active.concept_ids:
            removed = max(
                current.version
                for prior, current in pairwise(questions.values())
                if current.version > use.start.question_version
                and identity in prior.content.concept_ids
                and identity not in current.content.concept_ids
            )
            use.require(
                ReviewCause(
                    id=f"{qid}@{removed}/{identity}",
                    kind="concept",
                    reason="原解释依据的概念已不在这个问题的采用范围内。",
                    source=RecordTarget(kind="inquiry", id=qid, version=str(removed)),
                )
            )
        elif number in chain:
            latest = chain[max(chain)]
            if _meaning(chain[number]) != _meaning(latest):
                # A later label change must not reopen a completed scientific review.
                changed = [
                    current.version
                    for prior, current in pairwise(chain.values())
                    if current.version > number and _meaning(current) != _meaning(prior)
                ]
                last = max(changed, default=latest.version)
                use.require(
                    ReviewCause(
                        id=f"{identity}@{last}",
                        kind="concept",
                        reason=f"「{latest.content.name}」的含义或测量解释已变，需核对原解释能否回答现在的问题。",
                        source=RecordTarget(kind="inquiry", id=identity, version=str(last)),
                    )
                )


def _local_checks(use, entry, adoption, versions, uses):
    pos = use.position
    if entry.status == "superseded" or entry.action == "retire":
        pos.status = "history"
    _concept_changes(use, versions)
    if pos.status == "history":
        return
    for cause in [*entry.fact_checks, *use.objections]:
        use.require(cause)
    if pos.scope_basis != "frozen" and adoption and adoption.id != use.start.adoption_id:
        use.require(
            ReviewCause(
                id=adoption.id,
                kind="condition",
                source=adoption.decision.basis,
                reason="采用条件已变。原判断没有说明适用范围，需要确认能否沿用。"
                if pos.scope_basis == "unspecified"
                else "采用条件已变，以下判断依据的是原范围。",
            )
        )
    for impact in entry.pending_impacts:
        if (pos.question_id, impact.dependency_record_id) in uses:
            # Re-evaluate the parent in this question, including local reviews.
            continue
        if impact.kind == "material_adoption" and pos.scope_basis != "frozen":
            use.require(
                ReviewCause(
                    id=impact.trigger_record_id,
                    kind="material",
                    reason="共同样本的取值范围已变，需确认这条判断是否仍适用。"
                    if pos.scope_basis == "unspecified"
                    else "原判断据以计算的材料范围与当前采用的范围不同。",
                )
            )
        if impact.kind == "supporting_record":
            use.require(
                ReviewCause(
                    id=impact.trigger_record_id,
                    kind="support",
                    reason="一项直接依据已修订或尚待核对。",
                )
            )
    if entry.status == "needs_review" and not entry.pending_impacts:
        use.require(ReviewCause(id=entry.id, kind="support", reason="原判断的依据或异议尚未核清。"))


def _support_ids(entry):
    return set(entry.related_record_ids) | {
        item.id for item in entry.evidence_objects if item.kind == "record" and not item.pointer
    }


def _support_checks(uses, records):
    """Follow explicit support in the same question. Stop at an addressed change."""

    # Unassigned intermediate findings can transmit a correction. Walk through
    # them until reaching a reviewed use in this question or an original fact.
    def sources(qid, identity):
        stack = list(_support_ids(records[identity]))
        seen = {identity}
        while stack:
            parent = stack.pop()
            if parent in seen or parent not in records:
                continue
            seen.add(parent)
            yield parent
            if (qid, parent) not in uses:
                stack.extend(_support_ids(records[parent]))

    dependencies = {key: list(sources(*key)) for key in uses}
    changed = True
    while changed:
        changed = False
        for (qid, identity), use in uses.items():
            for parent in dependencies[qid, identity]:
                upstream = uses.get((qid, parent))
                if upstream:
                    prior = upstream.position
                    causes = (
                        prior.causes
                        if prior.status != "history"
                        else [
                            ReviewCause(
                                id=prior.decision_id,
                                kind="support",
                                reason="本问题采用的上游解释已变。",
                            )
                        ]
                    )
                else:
                    causes = records[parent].fact_checks if parent in records else []
                for cause in causes:
                    changed |= use.require(
                        ReviewCause(
                            id=cause.id,
                            kind="support",
                            reason="依据的另一项判断需复核。" + cause.reason,
                            source=RecordTarget(kind="record", id=parent),
                        )
                    )


def project(session, research, entries, events):
    """One reading for history, memory, reports and the selected question. No file reads."""
    if not events:
        return
    records = {record.id: record for record in entries}
    corrections = [event for event in events if isinstance(event.decision, FactCorrection)]
    if corrections:
        from grammosaic.research.evidence_trace import declared_products

        products = list(declared_products(session, research.id))
        for event in corrections:
            _factual_links(entries, event, products)
    uses, adoptions = _applications(events, records)
    if not uses:
        return
    versions = defaultdict(dict)
    row = db.InquiryRevisionRow
    for item in session.scalars(
        select(row)
        .where(row.research_id == research.id, inquiry.visible_revision())
        .order_by(row.version)
    ):
        versions[item.subject_id][item.version] = inquiry._item(item)
    for (qid, identity), use in uses.items():
        _local_checks(use, records[identity], adoptions.get(qid), versions, uses)
        records[identity].question_uses.append(use.position)
    from grammosaic.research.pairing_dependencies import check_pairings

    check_pairings(session, research.id, events, uses, records)
    _support_checks(uses, records)


def _compare(events):
    adoption = None
    for event in events:
        change = event.decision
        before = after = None
        if isinstance(change, QuestionAdoption):
            before, after = adoption, change.basis
            adoption = after
        elif isinstance(change, FactCorrection):
            before, after = change.source, change.replacement
        elif isinstance(change, QuestionApplication):
            after = RecordTarget(kind="record", id=change.record_id)
        elif isinstance(change, QuestionAssessment):
            before = RecordTarget(kind="record", id=change.record_id)
            if change.resulting_record_id:
                after = RecordTarget(kind="record", id=change.resulting_record_id)
            elif change.kind != "withdraw":
                after = before
        yield JudgmentTransition(change_id=event.id, before=before, after=after)


def reading(session, research, question_id, mode: Mode = "current"):
    from grammosaic.research.records import read_records

    question = next(
        (
            item
            for item in inquiry.current_items(session, research.id)
            if item.id == question_id and item.content.kind == "question"
        ),
        None,
    )
    if not question:
        raise NotFoundError("当前研究中没有这个问题。")
    events = changes(session, research.id)
    entries = read_records(session, research, decisions=events, include_citations=True)
    answers = []
    triggers = set()
    for entry in entries:
        for position in entry.question_uses:
            if position.question_id != question_id:
                continue
            triggers.update(c.id for c in position.causes)
            if position.status == "history" and mode == "current":
                continue
            answers.append(
                QuestionAnswer(
                    **position.model_dump(),
                    title=entry.title or "研究判断",
                    statement=entry.summary or entry.content or entry.text,
                    qualification=entry.qualification,
                    judgment_kind=entry.judgment_kind,
                    evidence_scope=entry.evidence_scope,
                    limitations=entry.limitations,
                    evidence=entry.evidence_objects,
                )
            )
    local = [
        event for event in events if getattr(event.decision, "question_id", None) == question_id
    ]
    for event in local:
        if isinstance(event.decision, QuestionAssessment):
            triggers.update(event.decision.addressed)
    relevant = [
        e if not isinstance(e.decision, FactCorrection) else e.model_copy(update={"affected": []})
        for e in events
        if getattr(e.decision, "question_id", None) == question_id or e.id in triggers
    ]
    return JudgmentReading(
        question_id=question.id,
        question=question.content.text,
        version=question.version,
        adoption=next(
            (e for e in reversed(local) if isinstance(e.decision, QuestionAdoption)), None
        ),
        answers=answers,
        has_comparison=any(not isinstance(e.decision, QuestionApplication) for e in relevant)
        or any(a.causes for a in answers),
        changes=relevant if mode != "current" else [],
        transitions=list(_compare(relevant)) if mode == "changes" else [],
    )


def read(service, owner, research_id, question_id, mode: Mode = "current"):
    with service.database.session() as session:
        return reading(session, service.owned(session, owner, research_id), question_id, mode)
