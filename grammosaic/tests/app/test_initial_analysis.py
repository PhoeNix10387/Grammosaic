"""One start across a miniature saved preparation; never run preparation or fitting."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.preparations.review import FrozenAccessError
from grammosaic.app.research import action_contracts as c
from grammosaic.app.research.initial_analysis import resume
from grammosaic.app.storage import PreparationRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.errors import ConflictError
from grammosaic.research.objects import Material, SaveWorkspacePlan
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import save_plan, specification
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.relationships import ManualQueue
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def materials(identities):
    return [
        Material.model_validate(
            {
                "id": identity,
                "name": identity,
                "measurement": {"id": identity, "sha256": "synthetic"},
                "scope": {"kind": "language" if identity.startswith("grambank:") else "society"},
            }
        ).model_dump(mode="json")
        for identity in identities
    ]


def definition(spec):
    value = design_from_specification(spec)
    value.pop("scope")
    return value


@pytest.fixture(autouse=True)
def current_materials(frozen, monkeypatch):
    service = frozen.a.app.state.actions.research
    with service.database.session() as session:
        record = service.owned(session, frozen.owner, frozen.research["id"])
        record.payload = {
            **record.payload,
            "materials": materials(["grambank:Y", "dplace:X", "grambank:reserve"]),
        }
        from tests.fixtures.measurements import bind_frozen_preparation

        row = session.get(PreparationRow, frozen.payload["id"])
        frozen.payload = bind_frozen_preparation(
            session,
            record,
            row,
            record.payload["materials"][:2],
            frozen.reader.header.measurements,
            frozen.reader.header.interpretations,
        )
        from grammosaic.data.measurements.semantics import default_interpretation
        from tests.fixtures.measurements import adopt_frozen_materials
        from tests.fixtures.transforms import source_definition

        reserve = source_definition("grambank:reserve", object_kind="language")
        adopt_frozen_materials(
            session,
            record,
            record.payload["materials"][2:],
            {reserve.id: reserve},
            {reserve.id: [default_interpretation(reserve)]},
        )
        frozen.materials = deepcopy(record.payload["materials"])
        session.commit()
    monkeypatch.setattr(
        service.preparations.assets,
        "ready",
        lambda: SimpleNamespace(
            variables=lambda ids: [
                v.description for v in frozen.source.variables if v.description.id in ids
            ]
        ),
    )


@pytest.mark.parametrize(
    "change",
    [
        None,
        "same-turn",
        "same-turn-prepare",
        "unsupported",
        "plan",
        "preparation",
        "generation",
        "input",
        "source",
        "task-stop",
        "preparation-stop",
    ],
)
def test_start_reuses_ready_preparation_with_binding_outside_write(frozen, monkeypatch, change):
    f = frozen
    actions = f.a.app.state.actions
    actions.relationships.executor = ManualQueue()
    submitted = []
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: submitted.append(args[-1]))
    monkeypatch.setattr(actions.research.evidence, "measurements", lambda values: None)
    preparations = actions.relationships.preparations
    monkeypatch.setattr(
        preparations,
        "create_in_session",
        lambda *args, **kwargs: pytest.fail("A ready plan must not prepare again"),
    )
    monkeypatch.setattr(
        preparations,
        "dispatch",
        lambda *args: pytest.fail("Only the existing model queue should dispatch"),
    )
    plan = actions.research.save_plan(
        f.owner,
        f.research["id"],
        SaveWorkspacePlan(
            **op(
                title="Prepared plan",
                variables=f.materials[:2],
                definition=definition(specification()),
            )
        ),
    )
    with actions.database.session() as session:
        research = actions.research.owned(session, f.owner, f.research["id"])
        if change != "same-turn-prepare":
            plan = {**plan, "preparation_job_id": f.payload["id"]}
        if change == "unsupported":
            plan = {
                **plan,
                "definition": {
                    **plan["definition"],
                    "terms": [{**plan["definition"]["terms"][0], "code_ids": ["invented", "b"]}],
                },
            }
        actions.research.replace_plan(research, plan)
        session.commit()
    source = actions.tasks.command(
        f.owner,
        f.research["id"],
        "start",
        StartTask(
            **op(
                expected_version=f.research["version"],
                question="概述已读完，按此方案开始。",
                references=[{"kind": "plan", "plan_id": plan["id"]}],
            )
        ),
    )
    context = c.ActionContext(task_id=source["id"], generation=source["generation"])
    message = actions.user_request(f.owner, f.research["id"], context)
    if change in {"same-turn", "same-turn-prepare"}:
        with actions.database.session() as session:
            session.get(TaskRow, source["id"]).status = "running"
            session.commit()
        plan = actions.research.save_plan(
            f.owner,
            f.research["id"],
            SaveWorkspacePlan(
                **op(
                    expected_version=plan["version"],
                    title=plan["title"],
                    variables=plan["variables"],
                    definition={
                        **plan["definition"],
                        "intercept_prior": {"center": 0.25, "sd": 1.5},
                    },
                )
            ),
            plan["id"],
            task_context=context.model_dump(),
        )
        if change == "same-turn-prepare":
            assert plan["preparation_job_id"] is None
            with actions.database.session() as session:
                research = actions.research.owned(session, f.owner, f.research["id"])
                actions.research.replace_plan(
                    research, {**plan, "preparation_job_id": f.payload["id"]}
                )
                session.commit()
    command = c.StartRequestedAnalysis(
        **op(
            context={
                **context.model_dump(),
                "user_message_event_id": message.event_id,
                "workspace_plan_id": plan["id"],
                "workspace_plan_version": plan["version"],
            }
        )
    )
    in_write = False
    write, bind = actions._write, actions.research.frozen_reviews.bind_design
    calls = []

    def guarded_write(*args):
        nonlocal in_write
        in_write = True
        try:
            return write(*args)
        finally:
            in_write = False

    def source_binding(*args):
        assert not in_write
        calls.append(args)
        bound = bind(*args)
        if change not in {None, "same-turn", "same-turn-prepare"}:
            with actions.database.session() as session:
                research = actions.research.owned(session, f.owner, f.research["id"])
                row = session.get(PreparationRow, f.payload["id"])
                if change == "plan":
                    actions.research.replace_plan(
                        research,
                        {
                            **plan,
                            "version": plan["version"] + 1,
                            "definition": {
                                **plan["definition"],
                                "intercept_prior": {"center": 0.5, "sd": 1.5},
                            },
                        },
                    )
                elif change == "preparation":
                    actions.research.replace_plan(
                        research, {**plan, "preparation_job_id": "replacement"}
                    )
                elif change == "generation":
                    row.generation += 1
                elif change == "input":
                    row.payload = {
                        **row.payload,
                        "input": {**row.payload["input"], "society_collection_id": "different"},
                    }
                elif change == "source":
                    row.payload = {**row.payload, "source_preparation_id": "different-source"}
                elif change == "task-stop":
                    session.get(TaskRow, source["id"]).status = "stopped"
                else:
                    row.payload = {**row.payload, "analysis_stopped": True}
                session.commit()
        return bound

    monkeypatch.setattr(actions, "_write", guarded_write)
    monkeypatch.setattr(actions.research.frozen_reviews, "bind_design", source_binding)
    if change == "unsupported":
        with pytest.raises(FrozenAccessError) as failure:
            actions.start_requested(f.owner, f.research["id"], command)
        assert failure.value.code == "invalid_frozen_query"
        assert failure.value.status_code == 422
        assert not actions.relationships.executor.calls and not submitted
        assert (
            actions.tasks.get(f.owner, f.research["id"], source["id"])["status"] == source["status"]
        )
        return
    if change not in {None, "same-turn", "same-turn-prepare"}:
        with pytest.raises(ConflictError):
            actions.start_requested(f.owner, f.research["id"], command)
        assert not actions.relationships.executor.calls and not submitted
        return
    receipt = actions.start_requested(f.owner, f.research["id"], command)
    assert receipt["plan"]["preparation"]["preparation_job_id"] == f.payload["id"]
    assert receipt["plan"]["specification"]["source_preparation_id"] == f.source.id
    assert (
        receipt["plan"]["specification"]["intercept_prior"] == plan["definition"]["intercept_prior"]
    )
    assert receipt["job"]["status"] == "queued"
    assert receipt["user_message_event_id"] == message.event_id
    assert len(actions.relationships.executor.calls) == len(calls) == 1
    assert not submitted
    linked = actions.research.plan(f.owner, f.research["id"], plan["id"])
    assert (
        linked["preparation_job_id"] == f.payload["id"]
        and linked["analysis_plan_id"] == receipt["plan"]["id"]
    )
    assert actions.start_requested(f.owner, f.research["id"], command) == receipt
    assert len(calls) == len(actions.relationships.executor.calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        None,
        "stop",
        "bag",
        "plan",
        "metadata",
        "replacement-preparation",
        "conversation",
        "old-plan",
        "free-reply",
        "reserve-variable",
    ],
)
def test_initial_start_continues_original_request_once(frozen, monkeypatch, change):
    f = frozen
    actions = f.a.app.state.actions
    preparations = actions.relationships.preparations
    actions.relationships.executor = ManualQueue()
    submitted, prepared = [], []
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: submitted.append(args[-1]))
    monkeypatch.setattr(preparations, "dispatch", lambda job: prepared.append(job))
    monkeypatch.setattr(actions.research.evidence, "measurements", lambda values: None)
    design = definition(specification())
    old_plan = save_plan(f, specification(f.source.id)) if change == "old-plan" else None
    variables = deepcopy(f.materials[:2])
    if change == "reserve-variable":
        with actions.database.session() as session:
            record = actions.research.owned(session, f.owner, f.research["id"])
            record.payload = {**record.payload, "bag": [item["id"] for item in f.materials]}
            session.commit()
    plan = actions.research.save_plan(
        f.owner,
        f.research["id"],
        SaveWorkspacePlan(**op(title="Original plan", variables=variables, definition=design)),
    )
    source = actions.tasks.command(
        f.owner,
        f.research["id"],
        "start",
        StartTask(
            **op(
                expected_version=f.research["version"],
                question="按附件方案开始分析。",
                references=[{"kind": "plan", "plan_id": plan["id"]}],
            )
        ),
    )
    if change == "free-reply":
        question = actions.publish(
            f.owner,
            f.research["id"],
            c.PublishQuestion(
                **op(
                    context={"task_id": source["id"], "generation": source["generation"]},
                    question="下一步？",
                    gaps=["等待研究者输入"],
                )
            ),
        )
        choice = actions.reply_user(
            f.owner,
            f.research["id"],
            c.UserChoice(
                **op(question_id=question["id"], outcome="free_text", text="按原附件方案开始。")
            ),
        )
        source = actions.tasks.get(f.owner, f.research["id"], choice["continuation_task_id"])
        submitted.clear()

    def create_saved(session, owner, research_id, command):
        assert command.variables == [
            design["y_id"],
            *[term["variable_id"] for term in design["terms"]],
        ]
        assert command.workspace_plan_id == plan["id"]
        row = session.get(PreparationRow, f.payload["id"])
        row.status = "queued"
        row.payload = {**row.payload, "status": "queued"}
        return row.payload, True

    monkeypatch.setattr(preparations, "create_in_session", create_saved)
    context = c.ActionContext(task_id=source["id"], generation=source["generation"])
    message = actions.user_request(f.owner, f.research["id"], context)
    assert message.references[0].value.id == plan["id"]
    command = c.StartRequestedAnalysis(
        **op(
            context={
                **context.model_dump(),
                "user_message_event_id": message.event_id,
                "workspace_plan_id": plan["id"],
                "workspace_plan_version": plan["version"],
            }
        )
    )
    receipt = actions.start_requested(f.owner, f.research["id"], command)
    assert receipt["plan"] is None and receipt["job"] is None
    assert receipt["preparation"]["analysis_requested"]
    assert not submitted
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        original_delegation = record.payload["delegations"][-1]
        assert original_delegation["request"] == message.text
        assert original_delegation["message_event_id"] == message.event_id
        assert original_delegation["plan"]["id"] == plan["id"]
        assert original_delegation["status"] == "waiting"
        assert original_delegation["waiting"] == {
            "kind": "preparation",
            "id": receipt["preparation"]["id"],
            "generation": 1,
        }
    queued_plan = actions.research.plan(f.owner, f.research["id"], plan["id"])
    assert queued_plan["preparation_job_id"] == receipt["preparation"]["id"]
    assert queued_plan["analysis_plan_id"] is None
    assert actions.start_requested(f.owner, f.research["id"], command) == receipt
    assert len(prepared) == 1 and not actions.relationships.executor.calls
    if change == "stop":
        response = f.a.post(f.base + "/stop", json=op(expected_generation=1))
        assert response.status_code == 200, response.text
        resume(actions, f.payload["id"], 1)
        assert not actions.relationships.executor.calls
        return
    with actions.database.session() as session:
        row = session.get(PreparationRow, f.payload["id"])
        row.status = "ready"
        row.payload = {**row.payload, "status": "ready"}
        record = session.get(ResearchRecord, f.research["id"])
        if change == "bag":
            record.payload = {**record.payload, "materials": materials(["dplace:other"])}
        if change == "replacement-preparation":
            record.payload = {
                **record.payload,
                "plans": [
                    {**p, "preparation_job_id": "new-preparation"} if p["id"] == plan["id"] else p
                    for p in record.payload["plans"]
                ],
            }
        if change in {"plan", "metadata"}:
            changed = (
                {"question": "A different scientific question"}
                if change == "plan"
                else {
                    "title": "Renamed original plan",
                    "version": plan["version"] + 1,
                }
            )
            record.payload = {
                **record.payload,
                "plans": [
                    {**p, **changed} if p["id"] == plan["id"] else p
                    for p in record.payload["plans"]
                ],
            }
        session.commit()
    if change == "conversation":
        newer = actions.tasks.command(
            f.owner,
            f.research["id"],
            "start",
            StartTask(**op(expected_version=f.research["version"], question="准备到哪里了？")),
        )
    resume(actions, f.payload["id"], 1)
    value = preparations.get(f.owner, f.research["id"], f.payload["id"])
    if change in {"plan", "replacement-preparation"}:
        assert value["analysis_error"] and not actions.relationships.executor.calls
        return
    assert value["analysis_input_job_id"] and value["analysis_plan_id"]
    if old_plan:
        assert value["analysis_plan_id"] != old_plan["id"]
    assert len(actions.relationships.executor.calls) == 1
    assert not submitted
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        delegation = record.payload["delegations"][-1]
        assert delegation["message_event_id"] == message.event_id
        assert delegation["status"] == "waiting"
        assert delegation["waiting"]["id"] == value["analysis_input_job_id"]
    if change == "conversation":
        current = actions.tasks.get(f.owner, f.research["id"], newer["id"])
        assert current["status"] == newer["status"]
        assert current["generation"] == newer["generation"]
        with actions.database.session() as session:
            record = session.get(ResearchRecord, f.research["id"])
            outstanding = next(
                d for d in record.payload["delegations"] if d["id"] == original_delegation["id"]
            )
            assert outstanding["request"] == message.text
            assert outstanding["status"] == "waiting"
    resume(actions, f.payload["id"], 1)
    assert len(actions.relationships.executor.calls) == 1
    linked = actions.research.plan(f.owner, f.research["id"], plan["id"])
    assert linked["preparation_job_id"] == value["id"]
    assert linked["analysis_plan_id"] == value["analysis_plan_id"]
    response = f.a.post(f.base + "/stop", json=op(expected_generation=1))
    assert response.status_code == 200, response.text
    job = actions.relationships.job(f.owner, f.research["id"], value["analysis_input_job_id"])
    assert job["status"] == "stopped"
