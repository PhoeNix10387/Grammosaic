"""Owned workspace choices preserve their exact objects and scientific authority."""


import pytest

from grammosaic.errors import ConflictError
from grammosaic.storage.workspace import ArtifactRow, ResearchRecord, TaskRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import context, no_runs
from tests.fixtures.assistant.actions import start as task
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.fixture
def actions(action_lab):
    o = action_lab
    o.action_root = f"/api/researches/{o.research['id']}/actions"
    o.task = task(o)
    mid = "grambank:GB059"
    o.measurement = {"id": mid, "sha256": o.service.evidence.cards[mid]["sha256"]}
    return o


def post(o, route, body, status=200, client=None):
    response = (client or o.a).post(o.action_root + route, json=body)
    assert response.status_code == status, response.text
    return response.json()


def question(o, action="read", target=None, **extra):
    return post(
        o,
        "/questions",
        op(
            context=context(o.task).model_dump(),
            question="下一步？",
            options=[
                {
                    "id": "option",
                    "label": "读取",
                    "reason": "按照所选变量",
                    "gaps": ["实际资料待查看"],
                    "consequence": "只处理明确对象",
                    "action": action,
                    "target": target or {},
                }
            ],
            **extra,
        ),
    )


def choose(o, q, **extra):
    return post(
        o, "/choices", op(question_id=q["id"], outcome="select", option_id="option", **extra)
    )


def test_measurement_choice_adds_to_bag_without_changing_interest_or_starting(actions, monkeypatch):
    from sqlalchemy import text

    from grammosaic.research import measurement_interpretations
    from grammosaic.research.choices import ProposeMeasurements
    from tests.fixtures.measurements import definition, install_definitions

    o = actions
    service = o.actions.research
    variables = [{"id": "grambank:GB059", "sha256": "synthetic"}]
    source = definition(variables[0]["id"])
    install_definitions(service, monkeypatch, {source.id: source})
    source_reads = []
    original_read = measurement_interpretations.source_read

    def read_without_write_lock(*args):
        with service.database.engine.connect() as connection:
            connection.execute(text("BEGIN IMMEDIATE"))
            connection.rollback()
        source_reads.append(args[-1])
        return original_read(*args)

    monkeypatch.setattr(measurement_interpretations, "source_read", read_without_write_lock)
    proposal = service.command(
        o.owner,
        "propose_measurements",
        ProposeMeasurements(
            **op(
                rationale="Relevant variable",
                measurements=variables,
                evidence_refs=[],
            )
        ),
        o.research["id"],
    )
    before = service.get(o.owner, o.research["id"])
    q = question(o, "adopt_proposal", {"proposal_id": proposal["id"]})
    command = op(question_id=q["id"], outcome="select", option_id="option")
    choice = post(o, "/choices", command)
    assert post(o, "/choices", command) == choice
    current = service.get(o.owner, o.research["id"])
    materials = {item["id"]: item for item in current["materials"]}
    assert [materials[identity]["measurement"]["id"] for identity in current["bag"]] == [source.id]
    assert all(materials[identity]["adoption"] for identity in current["bag"])
    assert source_reads == [source.id]
    assert current["question"] == before["question"]
    child = o.runtime.store.get(o.owner, o.research["id"], choice["continuation_task_id"])
    assert child["input"]["bag"] == current["bag"]
    assert no_runs(o)


@pytest.mark.parametrize("outcome", ["free_text", "select", "refuse", "defer"])
def test_replies_keep_actual_raw_text_and_do_not_start_or_adopt(actions, outcome):
    o = actions
    q = question(o)
    raw = "  保留用户原文。\nOnly read.  "
    choice = post(
        o,
        "/choices",
        op(
            question_id=q["id"],
            outcome=outcome,
            option_id="option" if outcome == "select" else None,
            text=raw,
        ),
    )
    assert choice["text"] == raw and no_runs(o)
    if choice["continuation_task_id"]:
        child = o.runtime.store.get(o.owner, o.research["id"], choice["continuation_task_id"])
        if outcome in {"free_text", "refuse", "defer"}:
            message = o.actions.user_request(o.owner, o.research["id"], context(child))
            assert message.text == raw
        else:
            with pytest.raises(ConflictError):
                o.actions.user_request(o.owner, o.research["id"], context(child))


def test_ownership_and_stopped_generation_are_checked_before_writes(actions):
    o = actions
    q = question(o)
    post(
        o,
        "/choices",
        op(question_id=q["id"], outcome="select", option_id="option"),
        client=o.b,
        status=404,
    )
    with o.service.database.session() as session:
        source = session.get(TaskRow, o.task["id"])
        source.status = "stopped"
        source.generation += 1
        session.commit()
    post(
        o,
        "/questions",
        op(context=context(o.task).model_dump(), question="Late?", gaps=["Unknown"]),
        status=409,
    )
    assert o.a.get(o.action_root + "/items/question/" + q["id"]).json() == q
    assert o.b.get(o.action_root + "/items/question/" + q["id"]).status_code == 404


def test_evidence_and_visual_positions_keep_the_actual_original_value(actions):
    o = actions
    original = {
        "status": "ok",
        "tool": "exploration.sample",
        "result_ref": "result:original",
        "data": {"value": {"count": 7}},
    }
    with o.service.database.session() as session:
        session.add(ArtifactRow(task_id=o.task["id"], ref=original["result_ref"], payload=original))
        session.commit()
    ref = "result:original#/data/value/count"
    q = question(
        o,
        evidence_refs=[ref],
        visual={"evidence_refs": [ref], "description": "These seven", "changes_scope": False},
    )
    assert q["visual"]["evidence_refs"] == [ref]
    assert (
        o.runtime.store.artifacts(o.owner, o.research["id"], o.task["id"])["result:original"]
        == original
    )


def test_free_reply_carries_current_object_without_starting_new_discussion(actions, monkeypatch):
    o = actions
    q = question(o)
    request = op(
        question_id=q["id"],
        outcome="free_text",
        text="解释这个变量，不执行",
        references=[{"kind": "variable", "measurement": o.measurement}],
    )
    choice = post(o, "/choices", request)
    child = o.runtime.store.get(o.owner, o.research["id"], choice["continuation_task_id"])
    assert child["parent_id"] == o.task["id"]
    assert child["references"][0]["value"]["id"] == o.measurement["id"]
    message = o.actions.user_request(o.owner, o.research["id"], context(child))
    assert message.references[0].request.measurement.id == o.measurement["id"]
    assert no_runs(o)

    def no_reread(*args):
        raise AssertionError("An idempotent reply must not reread its object")

    monkeypatch.setattr("grammosaic.app.research.discussions.freeze_reference", no_reread)
    assert post(o, "/choices", request) == choice


def test_reply_keeps_measurement_reference_after_workspace_selection_changes(actions):
    from grammosaic.assistant.tasks.store import TaskCommand

    o = actions
    with o.service.database.session() as session:
        row = session.get(TaskRow, o.task["id"])
        row.status = "waiting_for_input"
        research = session.get(ResearchRecord, o.research["id"])
        research.payload = {
            **research.payload,
            "question": "Updated research interest",
        }
        session.commit()
    child = o.runtime.store.command(
        o.owner,
        o.research["id"],
        "reply",
        TaskCommand.model_validate(
            op(
                expected_version=o.task["version"],
                reply="请读这份变量",
                references=[{"kind": "variable", "measurement": o.measurement}],
            )
        ),
        task_id=o.task["id"],
    )
    assert child["id"] == o.task["id"]
    assert child["input"]["question"] == "Updated research interest"
    assert child["references"][0]["value"]["id"] == o.measurement["id"]
    assert no_runs(o)


def test_free_reply_can_explicitly_clear_previous_discussion_reference(actions):
    o = actions
    q = question(o)
    choice = post(
        o,
        "/choices",
        op(question_id=q["id"], outcome="free_text", text="不针对刚才的变量", references=[]),
    )
    child = o.runtime.store.get(o.owner, o.research["id"], choice["continuation_task_id"])
    assert child["references"] == []
    assert child["parent_id"] == o.task["id"]


def test_free_reply_rejects_unowned_material_without_consuming_question(actions):
    o = actions
    q = question(o)
    post(
        o,
        "/choices",
        op(
            question_id=q["id"],
            outcome="free_text",
            text="看这个",
            references=[{"kind": "material", "material_id": "not-in-this-research"}],
        ),
        status=409,
    )
    choice = post(o, "/choices", op(question_id=q["id"], outcome="free_text", text="只讨论原问题"))
    assert choice["continuation_task_id"]


def test_expert_question_saves_purpose_and_independent_work_does_not_stop(actions):
    o = actions
    q = question(
        o,
        rationale="The source cannot decide the domain boundary.",
        affected_work=["Choose the construction coding", "Interpret the regional contrast"],
        blocking=False,
    )
    assert q["rationale"] == "The source cannot decide the domain boundary."
    assert q["affected_work"] == [
        "Choose the construction coding",
        "Interpret the regional contrast",
    ]
    current = o.runtime.store.get(o.owner, o.research["id"], o.task["id"])
    assert current["status"] == o.task["status"]
    assert no_runs(o)


@pytest.mark.parametrize("outcome", ["free_text", "select", "refuse", "defer"])
def test_expert_reply_receipt_and_continuation_keep_frozen_pointing(actions, outcome):
    o = actions
    q = question(o)
    raw = "  Only include explicit prohibitive constructions.\nKeep this wording.  "
    choice = post(
        o,
        "/choices",
        op(
            question_id=q["id"],
            outcome=outcome,
            option_id="option" if outcome == "select" else None,
            text=raw,
            references=[{"kind": "variable", "measurement": o.measurement}],
        ),
    )
    assert choice["text"] == raw
    assert choice["question_id"] == q["id"]
    assert choice["references"][0]["value"]["id"] == o.measurement["id"]
    child = o.runtime.store.get(o.owner, o.research["id"], choice["continuation_task_id"])
    assert child["references"] == choice["references"]
    assert child["parent_id"] == o.task["id"]
    assert child["delegated_request"]["text"] == o.task["question"]
    assert no_runs(o)


@pytest.mark.parametrize("outcome", ["refuse", "defer"])
def test_unanswered_expert_dependency_is_not_guessed(actions, outcome):
    o = actions
    q = question(o, blocking=True)
    with o.service.database.session() as session:
        source = session.get(TaskRow, o.task["id"])
        source.status = "waiting_for_input"
        session.commit()
    choice = post(o, "/choices", op(question_id=q["id"], outcome=outcome))
    child = o.runtime.store.get(o.owner, o.research["id"], choice["continuation_task_id"])
    assert "do not infer or supply the missing expert judgment" in child["question"]
    assert "Continue only independent work" in child["question"]
    assert child["delegated_request"]["text"] == o.task["question"]
    assert no_runs(o)
