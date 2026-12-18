"""Keep computed alternatives immutable and decisions local to one question and sample."""

from sqlalchemy import func, select

from grammosaic.app.storage import CommonSampleRow, PairingScenarioRow
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research import inquiry, judgment_evolution
from grammosaic.research.judgment_state import PairingChoice


def decisions(events, sample_ref, question_id=None):
    return [
        event
        for event in events
        if isinstance(event.decision, PairingChoice)
        and event.decision.sample_ref == sample_ref
        and (question_id is None or event.decision.question_id == question_id)
    ]


def current_decisions(events):
    """A deferral on B does not cancel an adoption of A. A new adoption replaces A."""
    current = {}
    for event in events:
        change = event.decision
        key = change.question_id, change.sample_ref
        if change.disposition == "adopt":
            current[key] = event
        elif key in current and current[key].decision.scenario_ref == change.scenario_ref:
            del current[key]
    return current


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


def _history(events, scenario_ref=None):
    current = {item.id for item in current_decisions(events).values()}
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
        questions = [
            dict(id=q.id, version=q.version, text=q.content.text, previous_id=latest.get(q.id))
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
                    added=o["membership_changes"].get("added", 0),
                    removed=o["membership_changes"].get("removed", 0),
                    changes=o["pages"]["changes"],
                    reweighted=o["pages"]["reweighted"],
                    decisions=_history(events, o["scenario_ref"]),
                )
                for o in options
            ],
        )
