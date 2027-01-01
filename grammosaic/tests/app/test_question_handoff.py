"""A scientific decision about the next phase cannot cancel a prior computation."""

import pytest
from sqlalchemy import select

from grammosaic.assistant.tasks.code_continuation import after_turn, completed_run_reads, install
from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, TaskCommand
from grammosaic.research import code
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.actions import (
    action_lab,  # noqa: F401
    choose,
    post,
    run_script,
    start,
    step,
    task,
)
from tests.fixtures.workspace import ManualExecutor, clients, op  # noqa: F401


@pytest.fixture
def lab(action_lab, monkeypatch, request):  # noqa: F811
    lab = action_lab
    with monkeypatch.context() as patch:
        lab.waiting = _question(lab, patch, getattr(request, "param", None))
        yield lab


def _question(lab, monkeypatch, scenario):
    lab.pool = ManualExecutor()
    monkeypatch.setattr(lab.runtime.turns, "pool", lab.pool)
    install(lab.runtime)
    lab.worker = lab.service.numerical_executor = ManualExecutor()
    lab.rid = lab.research["id"]
    original = start(lab, "Count the defined rows. Ask me about A or B for the next phase.")
    waiting_for_user = scenario != "claimed"

    def ask():
        if scenario == "early":
            assert lab.worker.run().stdout == "11\n"
        return step("research.ask", question="A or B?", blocking=waiting_for_user,
                    rationale="The next phase needs a category.")

    script = "print(4 + 7)"
    if scenario == "artifact":
        script += "\nopen('outputs/count.csv', 'w').write('count\\n11\\n')"
    decisions = [
        lambda: {"step": {"kind": "tools", "names": ["code.execute", "research.ask"]}},
        lambda: step("code.execute", title="Count rows", language="python",
                     code=script, background=True),
        ask,
    ]
    if scenario in {"claimed", "two"}:
        decisions.append(lambda: step(
            "research.ask", question="Global or regional?", blocking=False,
            rationale="The future comparison needs a target population.",
        ))
    disposition = "wait_researcher" if waiting_for_user else "wait_background"
    decisions.append(lambda: {"step": {"kind": "finish", "disposition": disposition,
                                       "text": "The count is under way."}})
    waiting = run_script(
        lab, original, decisions,
        scope=dict(mode="trial", target="Count the defined rows", products=[], forbid=[]),
    )
    lab.pool.drain()
    expected = "waiting_for_input" if waiting_for_user else "succeeded"
    assert waiting["status"] == expected, waiting.get("error")
    assert len(lab.worker.jobs) == int(scenario != "early") and not lab.submitted
    with lab.service.database.session() as session:
        row = session.scalars(select(CodeRunRow).where(CodeRunRow.research_id == lab.rid)).one()
        lab.run_id = row.id
        lab.issuer = row.payload["task_context"]
    assert _owed(waiting) == [lab.run_id]
    return waiting


def _owed(turn):
    delivery = turn["result"]["delivery"]
    return [i for item in delivery["items"] if item["id"].startswith("pending:")
            for i in item["expected_ids"]]


def _answer(lab, waiting, route):
    text = "Use A for the next phase only."
    if route == "command":
        return lab.runtime.store.command(
            lab.owner, lab.rid, "reply",
            TaskCommand(**op(expected_version=waiting["version"], reply=text)), waiting["id"],
        )
    choose(lab, waiting, outcome=route, text=text if route == "free_text" else "")
    assert len(lab.submitted) == 1
    return lab.submitted.pop()


def _repeat_notifications(lab, recipient):
    context = {"task_id": recipient["id"], "generation": recipient["generation"]}
    lab.service.code_completed(lab.owner, lab.rid, lab.run_id, lab.issuer)
    lab.service.code_completed(lab.owner, lab.rid, lab.run_id, context)
    after_turn(lab.runtime, lab.owner, lab.rid, recipient["id"], recipient["generation"])
    lab.pool.drain()


def _read_count(lab, recipient):
    final = run_script(lab, recipient, [
        lambda: {"step": {"kind": "tools", "names": ["code.read"]}},
        lambda: step("code.read", run_id=lab.run_id),
        lambda: {"step": {"kind": "finish", "disposition": "deliver",
                          "text": "There were 11 eligible rows."}},
    ])
    assert final["status"] == "succeeded", final.get("error")
    assert _owed(final) == []
    _repeat_notifications(lab, recipient)
    assert not lab.submitted and not lab.worker.jobs


@pytest.mark.parametrize("lab", ["early", "artifact"], indirect=True)
def test_saved_output_read_directly_satisfies_the_inherited_promise(lab):
    recipient = _answer(lab, lab.waiting, "command")
    if lab.worker.jobs:
        assert lab.worker.run().status == "succeeded"
        tool, arguments = "code.artifact", {"name": "count.csv"}
    else:
        tool, arguments = "code.read", {"text": {"field": "stdout"}}
    final = run_script(lab, recipient, [
        lambda: {"step": {"kind": "tools", "names": [tool]}},
        lambda: step(tool, run_id=lab.run_id, **arguments),
        lambda: {"step": {"kind": "finish", "disposition": "deliver",
                          "text": "There were 11 eligible rows."}},
    ])
    assert final["status"] == "succeeded" and _owed(final) == []
    _repeat_notifications(lab, recipient)
    assert not lab.submitted


@pytest.mark.parametrize("route", ["command", "free_text", "defer"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_reply_transfers_outstanding_result_once(lab, route, when):
    waiting = lab.waiting
    if when == "before":
        result = lab.worker.run()
        lab.pool.drain()
        assert not lab.submitted
    recipient = _answer(lab, waiting, route)
    if when == "after":
        result = lab.worker.run()
    lab.pool.drain()
    assert result.status == "succeeded" and result.stdout == "11\n", result.error
    assert not lab.submitted
    with lab.service.database.session() as session:
        payload = session.get(CodeRunRow, lab.run_id).payload
        assert payload["task_context"] == lab.issuer
        assert payload["delivery_context"] == {
            "task_id": recipient["id"], "generation": recipient["generation"],
        }
    if route == "command":
        _read_count(lab, recipient)
        return
    answered = run_script(lab, recipient, [
        lambda: {"step": {"kind": "answer", "text": "The decision is recorded."}},
    ])
    assert answered["status"] == "succeeded", answered.get("error")
    assert _owed(answered) == [lab.run_id]
    _repeat_notifications(lab, recipient)
    child, = lab.submitted
    lab.submitted.clear()
    with lab.service.database.session() as session:
        reads = completed_run_reads(session, lab.rid, child["id"])
        assert [item["run_id"] for item in reads] == [lab.run_id]
    _read_count(lab, child)


def _replace(lab):
    store = lab.runtime.store
    message, = [
        row.editable_message for row in store.summaries(lab.owner, lab.rid)
        if row.editable_message
    ]
    updated, _ = replace_message(
        store, lab.owner, lab.rid,
        ReplaceUserMessage(**op(event_id=message.event_id, text="Use B for the next phase.")),
    )
    return updated


@pytest.mark.parametrize("route", ["command", "free_text"])
def test_editing_just_the_answer_keeps_prior_authorization(lab, route):
    earlier = _answer(lab, lab.waiting, route)
    replacement = _replace(lab)
    assert earlier["id"] != replacement["id"]
    result = lab.worker.run()
    assert result.status == "succeeded" and result.stdout == "11\n", result.error
    lab.pool.drain()
    assert not lab.submitted
    with lab.service.database.session() as session:
        payload = session.get(CodeRunRow, lab.run_id).payload
        assert payload["task_context"] == lab.issuer
        assert payload["delivery_context"]["task_id"] == replacement["id"]
    _read_count(lab, replacement)


def test_explicit_stop_of_transferred_calculation_prevents_execution(lab):
    recipient = _answer(lab, lab.waiting, "free_text")
    current = task(lab, recipient["id"])
    lab.runtime.store.command(
        lab.owner, lab.rid, "stop",
        TaskCommand(**op(expected_version=current["version"])), current["id"],
    )
    result = lab.worker.run()
    assert result.status == "stopped" and not result.started_at
    _repeat_notifications(lab, recipient)
    assert not lab.submitted


def test_completion_after_supplementary_answer_triggers_only_one_delivery(lab):
    recipient = _answer(lab, lab.waiting, "free_text")
    answer = run_script(lab, recipient, [
        lambda: {"step": {"kind": "answer", "text": "I will use A in the next phase."}},
    ])
    lab.pool.drain()
    assert _owed(answer) == [lab.run_id] and not lab.submitted
    result = lab.worker.run()
    assert result.stdout == "11\n" and result.timing.processes == 1
    _repeat_notifications(lab, recipient)
    child, = lab.submitted
    lab.submitted.clear()
    assert child["parent_id"] == recipient["id"]
    _read_count(lab, child)


def test_reply_between_exit_and_registration_does_not_repeat_execution(lab, monkeypatch):
    publish = code._publish
    replies = []

    def at_exit(*args, **kwargs):
        replies.append(_answer(lab, lab.waiting, "free_text"))
        return publish(*args, **kwargs)

    monkeypatch.setattr(code, "_publish", at_exit)
    result = lab.worker.run()
    assert result.status == "succeeded" and result.stdout == "11\n", result.error
    assert result.timing.processes == 1
    recipient, = replies
    _read_count(lab, recipient)


@pytest.mark.parametrize("lab", ["two", "claimed"], indirect=True)
def test_second_answer_follows_unread_completion_without_forking(lab):
    questions = lab.actions.pending_questions(lab.owner, lab.rid)
    assert len(questions) == 2
    first, second = questions
    if lab.waiting["status"] == "succeeded":
        assert lab.worker.run().status == "succeeded"
        lab.pool.drain()
        # The delivery was already queued. Neither it nor the next answer has run yet.
        queued, = lab.submitted
        lab.submitted.clear()
        assert queued["parent_id"] == lab.waiting["id"]
    post(lab, "/choices", op(question_id=first.id, outcome="free_text", text="A"))
    one, = lab.submitted
    lab.submitted.clear()
    if lab.worker.jobs:
        assert lab.worker.run().status == "succeeded"
    lab.pool.drain()
    assert not lab.submitted
    assert [q.id for q in lab.actions.pending_questions(lab.owner, lab.rid)] == [second.id]
    post(lab, "/choices", op(question_id=second.id, outcome="free_text", text="Global"))
    two, = lab.submitted
    lab.submitted.clear()
    assert two["parent_id"] == one["id"]
    with lab.service.database.session() as session:
        saved = session.get(CodeRunRow, lab.run_id).payload
        assert saved["delivery_context"]["task_id"] == two["id"]
        assert not saved.get("continuation_task_id")
    _read_count(lab, two)
