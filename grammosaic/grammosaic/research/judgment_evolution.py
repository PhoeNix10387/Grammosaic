"""Project question-specific judgments from immutable findings and research decisions."""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Literal

from sqlalchemy import select

from grammosaic.errors import NotFoundError
from grammosaic.research import inquiry
from grammosaic.research.judgment_impacts import (
    needs_independent_review,
    project_impacts,
    question_impacts,
    record_impacts,
    support_ids,
)
from grammosaic.research.judgment_state import (
    EvidencePosition,
    FactCorrection,
    JudgmentReading,
    JudgmentTransition,
    KnowledgeChoice,
    QuestionAdoption,
    QuestionAnswer,
    QuestionApplication,
    QuestionAssessment,
    QuestionChange,
    QuestionUse,
    RecordObjection,
    ReviewCause,
    remaining_evidence,
)
from grammosaic.research.knowledge.projections import Projection, projections
from grammosaic.research.memory_contracts import JudgmentImpact
from grammosaic.research.objects import RecordTarget
from grammosaic.storage import workspace as db

Mode = Literal["current", "history", "changes"]


def changes(session, rid, *, question_id=None):
    row = db.JudgmentChangeRow
    query = select(row.payload).where(row.research_id == rid).order_by(row.sequence)
    if question_id is not None:
        query = query.where(row.payload["decision"]["question_id"].as_string() == question_id)
    return [QuestionChange.model_validate(value) for value in session.scalars(query)]


def _products(session, rid):
    from grammosaic.research.evidence_trace import declared_products

    products = defaultdict(list)
    for product, source, key, rowwise, binding in declared_products(session, rid):
        products[source.kind, source.id].append((product, source, key, rowwise, binding))
    for link in projections(session, rid):
        products[link.source.kind, link.source.id].append(
            (link.product, link.source, link, None, None)
        )
    return products


def _walk(
    session, rid, original, *, recorded=(), products=None, ctx=None, expansion=False, purpose=None
):
    """Walk materialized bindings. Keep uncertainty once any link loses row identity."""
    from grammosaic.research.code_record_links import (
        MountedMembers,
        at_selection,
        fixed_records,
        referencing_marks,
    )
    from grammosaic.research.evidence_trace import bound_results, replaced_entries

    if products is None:
        products = _products(session, rid)
    replaced = replaced_entries(session, rid) if ctx else set()
    areas = [(original, True)]
    areas.extend((link.target, link.extent == "exact") for link in recorded)
    # A newly produced calculation may still consume the old, corrected file.
    # Use the same per-output declarations as the evidence reader. Mounted files alone
    # never establish an effect, and a whole-file declaration cannot confirm one row.
    seen = {(loc.model_dump_json(), exact) for loc, exact in areas}

    def include(location, certain):
        key = location.model_dump_json(), certain
        if key not in seen:
            seen.add(key)
            areas.append((location, certain))

    members = MountedMembers(session, rid)
    for target, exact in areas:
        descendants = products.get((target.kind, target.id), ())
        for product, source, mapping, rowwise, binding in descendants:
            # Changing one use does not invalidate an independently adopted use of
            # the same edition. A correction to the original fact has no such limit.
            if purpose and binding and (binding["question_id"], binding["purpose"]) != purpose:
                continue
            # A mounted comparison and one contributor have distinct reading addresses.
            # Resolve explicit member positions before deciding whether they overlap.
            if target.kind != "common_sample" and not source.overlaps(target):
                continue
            if expansion and exact and (source.row_indices or source.selection_ids):
                # This calculation explicitly fixed its input records before aggregation.
                continue
            if isinstance(mapping, Projection):
                for location, copied in mapping.locations(target):
                    include(location, exact and (copied or expansion))
                continue
            addressed = at_selection(session, product, source, mapping, target, members)
            if addressed is None:
                continue
            product, source = addressed
            if target.kind == "common_sample" and not source.overlaps(target):
                continue
            if expansion and exact:
                # The index locates contributors. Only the program's declaration
                # can say that adding members would leave each cited row intact.
                saved = session.get(db.CodeRecordLinks, mapping) if mapping else None
                include(product, fixed_records(saved, rowwise))
            else:
                include(product, exact and source.evidence_for(target))
        for chart, bound in referencing_marks(session, rid, target):
            include(chart, exact and bound)
        if ctx:
            for link in bound_results(session, ctx, target, replaced):
                include(link.target, exact)
    return areas


def calculation_scope(
    session, rid, original, *, recorded=(), products=None, ctx=None, purpose=None
):
    """Pair each affected address with whether the selected source is known to contribute."""
    return _walk(
        session, rid, original, recorded=recorded, products=products, ctx=ctx, purpose=purpose
    )


def expansion_scope(session, rid, original, *, products, purpose=None):
    """Pair each address with whether selecting its individual records fixes membership."""
    return _walk(session, rid, original, products=products, expansion=True, purpose=purpose)


def correction_scopes(session, rid, events=None):
    if events is None:
        row = db.JudgmentChangeRow
        events = (
            QuestionChange.model_validate(payload)
            for payload in session.scalars(
                select(row.payload).where(
                    row.research_id == rid,
                    row.payload["decision"]["kind"].as_string() == "correct_fact",
                ).order_by(row.sequence)
            )
        )
    corrections = [event for event in events if isinstance(event.decision, FactCorrection)]
    if not corrections:
        return []
    products = _products(session, rid)
    return [
        (event, calculation_scope(
            session, rid, event.decision.source, recorded=event.affected, products=products
        ))
        for event in corrections
    ]


def correction_cause(change, areas, citations, *, record_id=None):
    """A cited aggregate alone cannot identify which of its parts were used."""
    matched = precise = False
    replacement = change.decision.replacement
    original = change.decision.source
    for target, exact in areas:
        if target.kind == "record" and target.id == record_id:
            matched, precise = True, precise or exact
        for cited in citations:
            if (
                not exact
                and replacement == cited
                and not cited.overlaps(change.decision.source)
            ):
                # An expressly substituted value has been adjudicated. The original,
                # an exact copy, and any other citation still need independent checks.
                continue
            if cited.overlaps(target):
                group = cited.member_focus
                if (
                    group and target.selection_ids and group.target(None).overlaps(original)
                    and original.row_indices and (rows := group.scope_rows())
                    and set(original.row_indices).isdisjoint(rows)
                ):
                    # The affected mark also depicts other records. Its presence
                    # alone cannot widen an explicitly cited member population.
                    continue
                matched = True
                precise = precise or (exact and cited.evidence_for(target))
    if not matched:
        return None
    return ReviewCause(
        id=change.id,
        kind="fact" if precise else "uncertain",
        reason=change.reason
        if precise
        else "资料有更正，尚不能确认所改部分是否用于这里。" + change.reason,
        source=change.decision.source,
    )


@dataclass
class _Use:
    """One application of an immutable finding within one question."""

    start: QuestionChange
    position: QuestionUse
    addressed: set[str] = field(default_factory=set)
    objections: list[ReviewCause] = field(default_factory=list)
    pending_impacts: list[JudgmentImpact] = field(default_factory=list)

    def weigh(self, event):
        """Scope each argument to its application. Past arguments stay in the journal."""
        decision = event.decision
        pos = self.position
        changes = decision.evidence_roles
        revised = {e.source.location_key() for e in changes if e.role != "challenge"}

        def active(item):
            if item.role == "challenge":
                return item.decision_id not in self.addressed
            return item.source.location_key() not in revised

        pos.evidence_roles = [item for item in pos.evidence_roles if active(item)]
        pos.evidence_roles.extend(
            EvidencePosition(
                **item.model_dump(), decision_id=event.id, origin=event.origin,
                instruction=event.instruction,
            )
            for item in changes
        )
        challenged = [e for e in changes if e.role == "challenge"]
        if decision.kind == "challenge" or challenged:
            self.objections.append(ReviewCause(
                id=event.id, kind="objection", reason=event.reason,
                source=challenged[0].source if len(challenged) == 1 else None,
            ))

    def local_support(self):
        return {
            item.source.id for item in self.position.evidence_roles
            if item.role == "support" and item.source.kind == "record" and not item.source.pointer
        }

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
            # Who stated the finding cannot authorize its use in a different question.
            researcher_confirmed=event.by_researcher,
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
            if use := uses.get((decision.question_id, decision.record_id)):
                use.weigh(event)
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
            if decision.kind in {"retain", "narrow"} and event.by_researcher:
                pos.researcher_confirmed = True
            use.addressed.update(decision.addressed)
            use.weigh(event)
            if decision.kind == "narrow":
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
            elif existing and decision.kind == "revise" and event.by_researcher:
                # The researcher chose an already-linked alternative. Its own decision ID,
                # scope and objections still anchor later reviews of that use.
                existing.position.researcher_confirmed = True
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


def _local_checks(use, entry, adoption, versions, records):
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
    for impact in use.pending_impacts:
        if impact.kind == "supporting_record":
            use.require(
                ReviewCause(
                    id=impact.trigger_record_id,
                    kind="support",
                    reason=impact.reason,
                    source=RecordTarget(kind="record", id=impact.trigger_record_id)
                    if impact.trigger_record_id in records else None,
                )
            )
    # A local assessment addresses the exact check, even when another question
    # uses the same finding or a later check reopens the same objection.
    for check in entry.judgment_checks:
        if check.judgment_review.outcome == "pending":
            use.require(
                ReviewCause(
                    id=check.record_id,
                    kind="support",
                    reason=check.judgment_review.reason,
                    source=RecordTarget(kind="record", id=check.record_id),
                )
            )
    if needs_independent_review(entry):
        reason = " ".join(dict.fromkeys(entry.review_reasons)) or "原判断的依据尚未核清。"
        use.require(ReviewCause(id=entry.id, kind="support", reason=reason))


def _support_chain(uses, records, qid, identity):
    """Follow intermediate records until a use with its own review in this question."""
    stack = sorted(set(support_ids(records[identity])) | uses[qid, identity].local_support())
    seen = {identity}
    while stack:
        parent = stack.pop()
        if parent in seen or parent not in records:
            continue
        seen.add(parent)
        yield parent
        if (qid, parent) not in uses:
            stack.extend(sorted(support_ids(records[parent])))


def _support_checks(uses, records, dependencies):
    """Follow explicit support in the same question. Stop at an addressed change."""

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


def project(session, research, entries, events, dispositions, *, reads=None):
    """One reading for history, memory, reports and the selected question. No file reads."""
    from grammosaic.research.judgment_dependencies import FrozenReads, enrich_dependencies

    reads = reads or FrozenReads(session, research)
    records = {record.id: record for record in entries}
    uses, adoptions = _applications(events, records)
    live_uses = {
        identity for (_, identity), use in uses.items()
        if use.position.status != "history" and use.position.scope_basis != "frozen"
    }
    live_only = enrich_dependencies(session, research, entries, live_uses=live_uses, reads=reads)
    additional = project_impacts(entries, dispositions, reads=reads, live_only=live_only)
    if not events:
        return
    for event, areas in correction_scopes(session, research.id, events):
        for entry in entries:
            if entry.record_type != "finding":
                continue
            cause = correction_cause(event, areas, entry.evidence_objects, record_id=entry.id)
            if cause:
                entry.fact_checks.append(cause)
        # A ground added for this question cannot make the finding depend on it everywhere.
        for use in uses.values():
            locations = [e.source for e in use.position.evidence_roles]
            if locations and (cause := correction_cause(event, areas, locations)):
                use.require(cause)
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
    # Reviewing the interpretation cannot restore access to a missing original.
    # Keep the decision, but re-evaluate availability on each projection.
    unreadable = {entry.id for entry in entries if needs_independent_review(entry)}
    unreadable.update(
        impact.trigger_record_id
        for entry in entries for impact in entry.pending_impacts
        if impact.kind == "supporting_record" and impact.trigger_record_id not in records
    )
    for (qid, identity), use in uses.items():
        use.pending_impacts = question_impacts(records, uses, qid, identity)
        # A source may support just this claim without being a judgment in its own
        # right here. Respect reviews along its path, never another question's use.
        for parent in sorted(use.local_support().difference(support_ids(records[identity]))):
            if (qid, parent) in uses:
                continue
            use.pending_impacts.extend(record_impacts(records, parent, unreadable))
            if parent in records:
                use.pending_impacts.extend(question_impacts(records, uses, qid, parent))
            else:
                use.addressed.discard(parent)
        use.addressed.difference_update(unreadable)
        if use.position.scope_basis != "frozen":
            use.pending_impacts.extend(additional.get(identity, ()))
        _local_checks(use, records[identity], adoptions.get(qid), versions, records)
        records[identity].question_uses.append(use.position)
    from grammosaic.research.pairing_dependencies import check_pairings
    from grammosaic.research.question_materials import check_materials

    dependencies = {key: list(_support_chain(uses, records, *key)) for key in uses}
    check_materials(reads, versions, uses, records, dependencies, live_only)
    check_pairings(session, research.id, events, uses, records, dependencies, reads=reads)
    if any(isinstance(event.decision,KnowledgeChoice) for event in events):
        from grammosaic.research.knowledge.adoption import check_uses

        check_uses(session,research.id,events,uses,records,dependencies)
    _support_checks(uses, records, dependencies)


def _compare(events):
    adoption = None
    readings={}
    for event in events:
        change = event.decision
        before = after = None
        if isinstance(change, QuestionAdoption):
            before, after = adoption, change.basis
            adoption = after
        elif isinstance(change,KnowledgeChoice):
            before=readings.get(change.purpose)
            after=RecordTarget(kind="knowledge",id=change.edition_id) if change.edition_id else None
            readings[change.purpose]=after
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


def latest_adoption(local):
    return next((e for e in reversed(local) if isinstance(e.decision, QuestionAdoption)), None)


def _record_objections(entries, position, local):
    from grammosaic.research.records import unresolved_challenges

    if position.status == "history":
        return
    for entry in unresolved_challenges(entries, position.record_id):
        if entry.id in local:
            continue
        if entry.question_uses and not any(
            u.question_id == position.question_id and u.status != "history"
            for u in entry.question_uses
        ):
            continue
        yield RecordObjection(
            record_id=entry.id,
            summary=entry.summary or entry.content or entry.text,
            origin=entry.origin,
            challenges_record_ids=entry.challenges_record_ids,
        )


def reading_context(
    session, research, question_id, mode: Mode = "current", *, reads=None, items=None,
):
    """Keep the question and its decisions with the reading for same-snapshot projections."""
    from grammosaic.research.records import read_records

    if items is None:
        items = inquiry.current_items(session, research.id)
    question = next(
        (
            item
            for item in items
            if item.id == question_id and item.content.kind == "question"
        ),
        None,
    )
    if not question:
        raise NotFoundError("当前研究中没有这个问题。")
    events = changes(session, research.id)
    entries = read_records(
        session, research, decisions=events, include_citations=True, reads=reads
    )
    answers = []
    triggers = set()
    has_objections = any(e.challenges_record_ids for e in entries)
    for entry in entries:
        for position in entry.question_uses:
            if position.question_id != question_id:
                continue
            triggers.update(c.id for c in position.causes)
            if position.status == "history" and mode == "current":
                continue
            local_records = {
                item.source.id for item in position.evidence_roles if item.source.kind == "record"
            }
            answers.append(
                QuestionAnswer(
                    **position.model_dump(),
                    title=entry.title or "研究判断",
                    finding_origin=entry.origin,
                    basis=entry.basis,
                    statement=entry.summary or entry.content or entry.text,
                    qualification=entry.qualification,
                    judgment_kind=entry.judgment_kind,
                    evidence_scope=entry.evidence_scope,
                    limitations=entry.limitations,
                    record_objections=(
                        list(_record_objections(entries, position, local_records))
                        if has_objections else []
                    ),
                    evidence=[
                        source for source in remaining_evidence(
                            entry.evidence_objects, position.evidence_roles
                        )
                        if not (
                            source.kind == "record" and source.id in entry.challenges_record_ids
                        )
                    ],
                )
            )
    local = [
        event for event in events if getattr(event.decision, "question_id", None) == question_id
    ]
    for event in local:
        if isinstance(event.decision, QuestionAssessment):
            triggers.update(event.decision.addressed)
    relevant = [
        e
        if not isinstance(e.decision, (FactCorrection, KnowledgeChoice))
        else e.model_copy(update={"affected": [], "expanded_from": []})
        for e in events
        if getattr(e.decision, "question_id", None) == question_id or e.id in triggers
    ]
    from grammosaic.research.knowledge.adoption import latest
    view = JudgmentReading(
        question_id=question.id,
        question=question.content.text,
        knowledge=list(latest(relevant).values()),
        version=question.version,
        adoption=latest_adoption(local),
        answers=answers,
        has_judgment_changes=any(not isinstance(e.decision, QuestionApplication) for e in relevant)
        or any(a.causes for a in answers),
        changes=relevant if mode != "current" else [],
        transitions=list(_compare(relevant)) if mode == "changes" else [],
    )
    return view, question, local


def reading(session, research, question_id, mode: Mode = "current"):
    return reading_context(session, research, question_id, mode)[0]


def read(service, owner, research_id, question_id, mode: Mode = "current"):
    with service.database.session() as session:
        return reading(session, service.owned(session, owner, research_id), question_id, mode)
