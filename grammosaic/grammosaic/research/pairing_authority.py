"""Keep computed alternatives immutable and decisions local to one question and sample."""

from sqlalchemy import func, select

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research import inquiry, judgment_evolution
from grammosaic.research.judgment_state import PairingChoice
from grammosaic.storage.workspace import CommonSampleRow, PairingScenarioRow


def decisions(events, sample_ref, question_id=None):
    return [
        event
        for event in events
        if isinstance(event.decision, PairingChoice)
        and event.decision.sample_ref == sample_ref
        and (question_id is None or event.decision.question_id == question_id)
    ]


def decisions_in_force(events):
    """Keep the event returning to baseline, even when another trial is discussed later."""
    current = {}
    ended = {}
    for event in events:
        change = event.decision
        if not isinstance(change, PairingChoice):
            continue
        key = change.question_id, change.sample_ref
        previous = current.get(key)
        active = previous if previous and previous.decision.disposition == "adopt" else None
        if change.disposition == "adopt" or (
            active
            and active.decision.scenario_ref == change.scenario_ref
            and change.disposition in {"defer", "reject", "withdraw"}
        ):
            if active:
                ended[active.id] = "replaced" if change.disposition == "adopt" else "withdrawn"
            current[key] = event
    return current, ended


def current_decisions(events):
    return {
        k: e for k, e in decisions_in_force(events)[0].items() if e.decision.disposition == "adopt"
    }


def question_pairings(events, question_id):
    """The chosen basis per sample, including an explicit return to the original."""
    return [
        {
            "sample_ref": ref,
            "decision_id": event.id,
            "question_version": event.question_version,
            "disposition": event.decision.disposition,
            "reason": event.reason,
            **(
                {"basis": "adopted_scenario", "scenario_ref": event.decision.scenario_ref}
                if event.decision.disposition == "adopt"
                else {"basis": "original_sample"}
            ),
        }
        for (qid, ref), event in decisions_in_force(events)[0].items()
        if qid == question_id
    ]


def check_choice(session, study, event, events):
    choice = event.decision
    if event.origin.actor != "user":
        raise InvalidInputError("替代配对可直接试算，只有研究者可以确认如何采用。")
    if event.question_version != choice.expected_question_version:
        raise ConflictError("研究问题已调整，请重新核对适用范围。")
    scenario = session.get(PairingScenarioRow, (study, choice.scenario_ref))
    if not scenario or scenario.sample_ref != choice.sample_ref:
        raise NotFoundError("这份样本中没有该配对方案。")
    history = decisions(events, choice.sample_ref, choice.question_id)
    if (history[-1].id if history else None) != choice.previous_id:
        raise ConflictError("这个问题下的配对决定已更新，请重新查看。")
    active = current_decisions(history).get((choice.question_id, choice.sample_ref))
    same = active and active.decision.scenario_ref == choice.scenario_ref
    if choice.disposition == "withdraw" and not same:
        raise ConflictError("这份方案没有在当前问题中生效，无法撤回。")
    if choice.disposition == "adopt" and same and active.question_version == event.question_version:
        raise ConflictError("当前问题已经采用这份方案。")


def _history(events, scenario_ref=None):
    latest, ended = decisions_in_force(events)
    current = {item.id for item in latest.values() if item.decision.disposition == "adopt"}
    return [
        dict(
            id=e.id,
            question_id=e.decision.question_id,
            version=e.question_version,
            scenario_ref=e.decision.scenario_ref,
            disposition=e.decision.disposition,
            reason=e.reason,
            created_at=e.created_at,
            active=e.id in current,
            ended=ended.get(e.id),
        )
        for e in events
        if scenario_ref is None or e.decision.scenario_ref == scenario_ref
    ]


def dispositions(service, owner, study, result):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        events = decisions(judgment_evolution.changes(session, study), result["sample_ref"])
        return _history(events, result["scenario_ref"])


def alternatives(service, owner, study, query):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        if not session.scalar(
            select(CommonSampleRow.ref).where(
                CommonSampleRow.research_id == study, CommonSampleRow.ref == query.sample_ref
            )
        ):
            raise NotFoundError("找不到这个研究中的原样本。")
        events = decisions(judgment_evolution.changes(session, study), query.sample_ref)
        row = PairingScenarioRow
        where = (row.research_id == study, row.sample_ref == query.sample_ref)
        if query.selected_scenario:
            where += (row.ref == query.selected_scenario,)
        total = session.scalar(select(func.count()).select_from(row).where(*where))
        start = query.offset
        options = list(
            session.scalars(
                select(row.overview)
                .where(*where)
                .order_by(row.ref)
                .offset(start)
                .limit(query.limit)
            )
        )
        latest = {e.decision.question_id: e.id for e in events}
        applied = {q: e.decision.scenario_ref for (q, _), e in current_decisions(events).items()}
        questions = [
            dict(
                id=q.id,
                version=q.version,
                text=q.content.text,
                previous_id=latest.get(q.id),
                adopted_scenario=applied.get(q.id),
            )
            for q in inquiry.current_items(session, study)
            if q.content.kind == "question"
        ]
        return dict(
            sample_ref=query.sample_ref,
            questions=questions,
            total=total,
            offset=start,
            next_offset=start + len(options) if start + len(options) < total else None,
            items=[
                dict(
                    scenario_ref=o["scenario_ref"],
                    exact_only=o["exact_only"],
                    baseline=o["baseline"]["count"],
                    scenario=o["scenario"]["count"],
                    baseline_languages=o["baseline"]["language_count"],
                    scenario_languages=o["scenario"]["language_count"],
                    baseline_language_object_levels=o["baseline"].get("language_object_levels"),
                    scenario_language_object_levels=o["scenario"].get("language_object_levels"),
                    added=o["membership_changes"].get("added", 0),
                    removed=o["membership_changes"].get("removed", 0),
                    changes=o["pages"]["changes"],
                    reweighted=o["pages"]["reweighted"],
                    decisions=_history(events, o["scenario_ref"]),
                )
                for o in options
            ],
        )
