"""Append one attributed decision. No mutation of earlier conclusions or calculation inputs."""

from uuid import uuid4

from sqlalchemy import func, select, text

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research import inquiry, judgment_evolution
from grammosaic.research.evidence_trace import read_original
from grammosaic.research.judgment_state import (
    ChangedBasis,
    DecideJudgment,
    DecideKnowledge,
    DecidePairing,
    FactCorrection,
    KnowledgeChoice,
    PairingChoice,
    QuestionAdoption,
    QuestionApplication,
    QuestionAssessment,
    QuestionChange,
)
from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
from grammosaic.storage import workspace as db


def _consequences(ctx, source):
    """Follow only materialized computation edges. A possible use stays possible downstream."""
    service, owner, rid = ctx
    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        scope = judgment_evolution.calculation_scope(session, rid, source, ctx=ctx)
    seen = {}
    for address, precise in scope[1:]:
        identity = address.model_dump_json()
        if identity in seen and (seen[identity].extent == "exact" or not precise):
            continue
        seen[identity] = ChangedBasis(target=address, extent="exact" if precise else "uncertain")
    return list(seen.values())


def _check_question(session, research, event, *, clarified_here=None):
    from grammosaic.research.records import read_records

    decision = event.decision
    assistant = not event.by_researcher
    items = {item.id: item for item in inquiry.current_items(session, research.id)}
    current = items.get(decision.question_id)
    if not current or current.content.kind != "question":
        raise NotFoundError("当前研究中没有这个问题。")
    event.question_version = current.version
    events = judgment_evolution.changes(session, research.id)
    if isinstance(decision, KnowledgeChoice):
        from grammosaic.research.knowledge.adoption import check_choice

        check_choice(session,research.id,event,events)
        return
    if isinstance(decision, PairingChoice):
        from grammosaic.research.pairing_authority import check_choice

        check_choice(session, research.id, event, events)
        return
    adopted = next(
        (
            e
            for e in reversed(events)
            if isinstance(e.decision, QuestionAdoption) and e.decision.question_id == current.id
        ),
        None,
    )
    if adopted:
        event.adoption_id = adopted.id
    if isinstance(decision, QuestionAdoption):
        if decision.previous_id != event.adoption_id:
            raise ConflictError("这个问题采用的依据已变，请核对当前条件。")
        if decision.analysis_id and decision.analysis_id not in {
            u.analysis_id for u in current.content.uses
        }:
            raise InvalidInputError("所选分析未用于这个问题。")
        if assistant and adopted and adopted.by_researcher:
            raise ConflictError("这项取舍由研究者确定。请保留原决定，先提出不同依据。")
        return
    findings = {
        e.id: e
        for e in read_records(session, research, decisions=events)
        if e.record_type == "finding" and e.status != "superseded" and e.action != "retire"
    }
    subject = findings.get(decision.record_id)
    if not subject:
        raise NotFoundError("找不到当前研究中的这版判断。")
    positions = {
        entry.id: use
        for entry in findings.values()
        for use in entry.question_uses
        if use.question_id == current.id
    }
    target = (
        decision.record_id if isinstance(decision, QuestionApplication)
        else decision.resulting_record_id
    )
    prior = positions.get(target)
    if assistant and prior and prior.status == "history" and any(
        e.id == prior.decision_id and e.by_researcher for e in events
    ):
        raise ConflictError("研究者已在本问题中撤回或替换这项判断。请保留原决定。")
    concepts = current.content.concept_ids
    if isinstance(decision, QuestionApplication):
        if prior and prior.status != "history":
            raise ConflictError("本问题已关联这项判断，复核时请选择原用途。")
        if (
            decision.scope_basis or subject.scope_basis
        ) == "frozen" and decision.concept_ids is None:
            concepts = []
        if decision.concept_ids is not None:
            if not set(decision.concept_ids).issubset(concepts):
                raise InvalidInputError("所指概念未用于这个问题。")
            concepts = decision.concept_ids
    if isinstance(decision, QuestionAssessment):
        previous = positions.get(decision.record_id)
        if (
            not previous or previous.status == "history"
            or previous.decision_id != decision.previous_id
        ):
            raise ConflictError("这个问题下的判断已变，请核对最新解释。")
        if decision.kind in {"revise", "coexist"}:
            if (
                decision.resulting_record_id not in findings
                or decision.resulting_record_id == decision.record_id
            ):
                raise InvalidInputError("请指定同一研究中另一条有独立依据的判断。")
        elif decision.resulting_record_id is not None:
            if decision.kind == "narrow":
                raise InvalidInputError("限定范围只需说明原判断的适用条件。替换判断请使用修订。")
            raise InvalidInputError("此项操作无需另一条判断。")
        causes = {c.id for c in previous.causes}
        if not set(decision.addressed).issubset(causes):
            raise ConflictError("所选复核事项不属于当前判断或已处理。")
        # A retain/narrow submitted with a clarification explicitly evaluates
        # that new meaning. Its revision ID did not exist when the reply was written.
        if (
            clarified_here in causes
            and decision.kind in {"retain", "narrow"}
            and clarified_here not in decision.addressed
        ):
            decision = decision.model_copy(
                update={"addressed": [*decision.addressed, clarified_here]}
            )
            event.decision = decision
        # Material and concept changes live outside this journal. Keep the
        # exact reason and location reviewed, even if the current scope changes again.
        event.reviewed = [
            cause
            for cause in previous.causes
            if cause.id in decision.addressed
            and cause.kind in {"material", "concept", "intent", "support"}
        ]
        if decision.kind in {"challenge", "coexist"} and decision.addressed:
            raise InvalidInputError("提出异议或并列另一种解释不会解除原判断的待核查事项。")
        if assistant and previous.researcher_confirmed and decision.kind not in {
            "challenge", "coexist",
        }:
            raise ConflictError("这项判断由研究者确认。可以说明异议或并列另一种解释。")
        if (
            not decision.resulting_record_id
            or findings[decision.resulting_record_id].scope_basis == "frozen"
        ):
            concepts = []
    event.concept_versions = {key: items[key].version for key in concepts}


def pairing_preview(service, owner, study, choice):
    """Project the same question-specific uses that a subsequent explicit decision would change."""
    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research.objects import ChoiceOrigin
    from grammosaic.research.records import read_records

    with service.database.session() as session:
        research = service.owned(session, owner, study)
        candidate = QuestionChange(
            id="preview:" + uuid4().hex, decision=choice, reason="配对试算",
            created_at=utc_now_iso(), origin=ChoiceOrigin(actor="user"),
        )
        _check_question(session, research, candidate)
        events = judgment_evolution.changes(session, study)
        before = read_records(session, research, decisions=events)
        awaiting = {
            entry.id for entry in before
            if any(use.question_id == choice.question_id and use.status == "pending"
                   for use in entry.question_uses)
        }
        entries = read_records(session, research, decisions=[*events, candidate])
        affected = [
            {"id": entry.id, "text": entry.content or entry.text}
            for entry in entries
            if any(
                use.question_id == choice.question_id
                and any(cause.id == candidate.id for cause in use.causes)
                for use in entry.question_uses
            )
        ]
        # Only list judgments which become current after checking *all* remaining causes.
        restored = [
            {"id": entry.id, "text": entry.content or entry.text}
            for entry in entries
            if entry.id in awaiting and any(
                use.question_id == choice.question_id and use.status == "current"
                for use in entry.question_uses
            )
        ]
        return {"question_id": choice.question_id, "affected": affected, "restored": restored}


def append_decision(
    session, research, change, reason, origin, *, affected=(), clarified_here=None,
    instruction=None,
):
    """Apply the same local scope and authority checks in tool, user and reply writes."""
    from grammosaic.platform.time import utc_now_iso

    research_id = research.id
    if origin.actor == "user":
        instruction = None  # A manual decision already identifies the researcher.
    elif instruction:
        # choice_origin has resolved the authenticated input for this task or continuation.
        # An instruction belongs to this decision only. Keep the assistant as its recorder.
        message = (
            session.get(db.EventRow, origin.message_event_id) if origin.message_event_id else None
        )
        if not message or instruction not in message.payload["data"]["text"]:
            raise ConflictError("请引用研究者本轮对这项用途的明确决定。原判断保持不变。")
    event = QuestionChange(
        id="decision:" + uuid4().hex,
        decision=change,
        reason=reason,
        created_at=utc_now_iso(),
        origin=origin,
        instruction=instruction,
        affected=list(affected),
    )
    if not isinstance(change, FactCorrection):
        _check_question(session, research, event, clarified_here=clarified_here)
    row = db.JudgmentChangeRow
    seq = session.scalar(select(func.max(row.sequence)).where(row.research_id == research_id)) or 0
    payload = event.model_dump(mode="json")
    session.add(row(id=event.id, research_id=research_id, sequence=seq + 1, payload=payload))
    session.flush()
    return event


def save(
    service,
    owner,
    research_id,
    command: DecideJudgment | DecidePairing | DecideKnowledge,
    *,
    task_context=None,
):
    from grammosaic.research.records import touch

    ctx = service, owner, research_id
    digest = request_digest("judgment", research_id, None, command.model_dump(mode="json"))
    change = command.decision
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        service.check_task(session, research_id, task_context)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return QuestionChange.model_validate(previous)
    # Read immutable originals before the write transaction. Avoid touching unrelated studies.
    affected = []
    if isinstance(change, FactCorrection):
        original = read_original(*ctx, change.source).target
        replacement = None
        if change.replacement is not None:
            replacement = read_original(*ctx, change.replacement).target
            if original == replacement:
                raise InvalidInputError("更正依据和原位置相同。")
        change = change.model_copy(update={"source": original, "replacement": replacement})
        affected = _consequences(ctx, change.source)
    elif isinstance(change, QuestionAdoption):
        read_original(*ctx, change.basis)
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        research = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        if isinstance(command,DecideKnowledge):
            from grammosaic.research.knowledge.personal import user_authority

            user_authority(session,task,command.instruction)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return QuestionChange.model_validate(previous)
        event = append_decision(
            session,
            research,
            change,
            command.reason,
            service.choice_origin(session, task),
            affected=affected,
            instruction=command.instruction if isinstance(command, DecideJudgment) else None,
        )
        payload = event.model_dump(mode="json")
        session.add(
            db.ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=scoped_result(research_id, payload),
            )
        )
        touch(session, research, task)
        session.commit()
        return event
