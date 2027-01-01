"""Explicit research uses persisted delegations without plans or model calls."""

from copy import deepcopy

import pytest

from grammosaic.app.research import action_contracts as c
from grammosaic.errors import ConflictError, InvalidAuthorizationError, NotFoundError
from grammosaic.research import autoresearch as auto
from grammosaic.research import delegations as d
from grammosaic.research.objects import Operation
from grammosaic.research.user_messages import record_user_message
from grammosaic.storage.workspace import ResearchRecord, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def ordinary(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    actions = client.app.state.actions
    submitted, cancelled = [], []
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: submitted.append(args))
    monkeypatch.setattr(actions.runtime, "cancel", lambda identity: cancelled.append(identity))
    with actions.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
    return actions, owner, research["id"], submitted, cancelled


def read(ordinary):
    actions, owner, research_id, _, _ = ordinary
    return actions.research.get(owner, research_id)


def start(ordinary, **values):
    actions, owner, research_id, _, _ = ordinary
    command = d.StartResearchDelegation(
        **op(request="先找亲属与居住组织和领属表达的资料。", **values)
    )
    return d.start_research(actions.research, owner, research_id, command), command


def task(ordinary, text):
    actions, owner, research_id, _, _ = ordinary
    resources = actions.tasks.resources()
    with actions.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        identity = actions._continue(session, record, None, owner, text, resources=resources)
        row = session.get(TaskRow, identity)
        row.status = "running"
        message = record_user_message(
            session, record, row, operation_id=op()["operation_id"], text=text
        )
        session.commit()
    return identity, message.event_id


def test_planless_research_is_persistent_idempotent_and_stays_active_after_reply(ordinary):
    actions, owner, research_id, submitted, _ = ordinary
    result, command = start(ordinary)
    value = result["delegations"][0]
    assert value["targets"] == []
    assert "autoresearch" not in value
    assert value["origin"] == "user_action" and value["message_event_id"] is None
    assert result["analyses"] == [] and result["materials"] == []
    assert len(submitted) == 1
    assert not submitted[0][2]["background_delivery"]
    assert d.start_research(actions.research, owner, research_id, command) == result
    assert len(submitted) == 1
    with actions.database.session() as session:
        row = session.get(TaskRow, value["task_id"])
        row.status = "succeeded"
        d.update_from_task(session, actions.research, row, "succeeded")
        session.commit()
    saved = read(ordinary)["delegations"][0]
    assert saved["status"] == "active"
    assert saved["request"] == value["request"]


@pytest.mark.parametrize(("request_text", "outputs"), [
    ("我现在要走了，请你把这项研究继续做完，只告诉我能不能确定。", []),
    ("请你自主查完，给我一张表和简短结论，不用写报告。", ["table"]),
    ("请你自主查完，图和表都留下。", ["figure", "table"]),
    ("请你继续独立做完，先给我表，最后写报告。", ["table", "report"]),
])
def test_assistant_start_uses_actual_input_and_does_not_dispatch_another_task(
    ordinary, request_text, outputs,
):
    actions, owner, research_id, submitted, _ = ordinary
    identity, event_id = task(ordinary, request_text)
    command = d.StartResearchDelegation(**op(
        request="助手归纳出的另一目标", requested_outputs=outputs,
    ))
    result = d.start_research(
        actions.research,
        owner,
        research_id,
        command,
        task_context={"task_id": identity, "generation": 1},
    )
    value = result["delegations"][0]
    assert value["request"] == request_text
    assert value["requested_outputs"] == outputs
    assert value["origin"] == "user_message" and value["message_event_id"] == event_id
    assert value["task_id"] == identity and not submitted
    # A follow-up start tool within this task cannot replace the original commission.
    repeated = d.start_research(
        actions.research,
        owner,
        research_id,
        d.StartResearchDelegation(**op(request="局部追问", requested_outputs=["figure"])),
        task_context={"task_id": identity, "generation": 1},
    )
    assert repeated["delegations"] == result["delegations"]
    with pytest.raises(ConflictError):
        d.start_research(
            actions.research,
            owner,
            research_id,
            d.StartResearchDelegation(**op(request="过期")),
            task_context={"task_id": identity, "generation": 2},
        )


def test_planless_stop_and_resume_keep_the_original_request_and_reject_late_writes(ordinary):
    actions, owner, research_id, submitted, cancelled = ordinary
    result, _ = start(ordinary)
    value = result["delegations"][0]
    stopped = d.control(actions.research, owner, research_id, value["id"], Operation(**op()))
    assert stopped["delegations"][0]["status"] == "stopped"
    assert cancelled == [value["task_id"]]
    with actions.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        row = session.get(TaskRow, value["task_id"])
        d.update_from_task(session, actions.research, row, "succeeded")
        assert d.find(record, value["id"])["status"] == "stopped"
        with pytest.raises(ConflictError):
            auto.active_for_task(record, row)
    resumed = d.control(
        actions.research, owner, research_id, value["id"], Operation(**op()), resume=True
    )
    current = resumed["delegations"][0]
    assert current["id"] == value["id"] and current["request"] == value["request"]
    assert current["task_id"] != value["task_id"]
    assert len(submitted) == 2 and submitted[-1][2]["background_delivery"]


def test_running_research_reply_supersedes_source_before_cancellation(ordinary, monkeypatch):
    actions, owner, research_id, submitted, cancelled = ordinary
    result, _ = start(ordinary)
    original = result["delegations"][0]
    task_id = original["task_id"]
    assert actions.tasks.write(task_id, 1, "progress", {"text": "Reading"}, status="running")
    question = actions.publish(
        owner,
        research_id,
        c.PublishQuestion(
            **op(
                context={"task_id": task_id, "generation": 1},
                question="这个测量能说明亲属词的语法吗？",
                gaps=["需要专家判断测量含义"],
            )
        ),
    )
    observed = []

    def cancel(identity):
        source = actions.tasks.get(owner, research_id, identity)
        observed.append((source["status"], source["generation"]))
        cancelled.append(identity)

    monkeypatch.setattr(actions.runtime, "cancel", cancel)
    raw = "  该测量不能直接说明亲属词的专门语法。\n请修正解释并继续原研究。  "
    command = c.UserChoice(**op(question_id=question["id"], outcome="free_text", text=raw))
    choice = actions.reply_user(owner, research_id, command)
    child_id = choice["continuation_task_id"]
    assert child_id != task_id
    assert observed and all(value == ("stopped", 2) for value in observed)
    source = actions.tasks.get(owner, research_id, task_id)
    assert source["status"] == "stopped" and source["generation"] == 2
    # Both a cancelled provider's error and a late success must be rejected.
    assert not actions.tasks.write(
        task_id,
        1,
        "error",
        {
            "message": "Provider outcome unknown after cancellation",
        },
        status="failed",
    )
    assert not actions.tasks.write(task_id, 1, "result", {}, status="succeeded")
    child = actions.tasks.get(owner, research_id, child_id)
    assert not child["background_delivery"]
    assert child["parent_id"] == task_id and child["delegation_id"] == original["id"]
    assert child["status"] == "queued"
    request = actions.user_request(
        owner, research_id, c.ActionContext(task_id=child_id, generation=1)
    )
    assert request.text == raw
    delegation = read(ordinary)["delegations"][0]
    assert delegation["id"] == original["id"] and delegation["request"] == original["request"]
    assert delegation["status"] == "delivering" and delegation["task_id"] == child_id
    assert len(submitted) == 2
    assert actions.reply_user(owner, research_id, command) == choice
    assert len(submitted) == 2


def test_start_validates_object_targets_and_owner_before_scheduling(ordinary):
    actions, owner, research_id, submitted, _ = ordinary
    before = deepcopy(read(ordinary))
    with pytest.raises(ConflictError):
        start(ordinary, targets=[{"kind": "analysis", "id": "not-in-this-research"}])
    with pytest.raises(NotFoundError):
        d.start_research(
            actions.research,
            "another-owner",
            research_id,
            d.StartResearchDelegation(**op(request="找材料")),
        )
    assert read(ordinary) == before and not submitted


def test_host_summary_cannot_be_registered_as_an_actual_research_request(ordinary):
    actions, owner, research_id, submitted, _ = ordinary
    resources = actions.tasks.resources()
    with actions.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        identity = actions._continue(
            session, record, None, owner, "助手生成的接续说明", resources=resources
        )
        session.get(TaskRow, identity).status = "running"
        session.commit()
    with pytest.raises(InvalidAuthorizationError, match="真实研究输入"):
        d.start_research(
            actions.research,
            owner,
            research_id,
            d.StartResearchDelegation(**op(request="模型归纳出的目标")),
            task_context={"task_id": identity, "generation": 1},
        )
    assert read(ordinary)["delegations"] == [] and not submitted


def test_conversation_correction_supersedes_live_research_without_reviving_old_task(ordinary):
    from grammosaic.assistant.tasks.store import StartTask

    actions, owner, research_id, _, _ = ordinary
    initial, _ = start(ordinary)
    delegation = initial["delegations"][0]
    parent_id = delegation["task_id"]
    assert actions.tasks.write(parent_id, 1, "progress", {"text": "Reading"}, status="running")
    current = read(ordinary)
    child = actions.tasks.command(
        owner,
        research_id,
        "start",
        StartTask(
            **op(
                expected_version=current["version"],
                question="Change the research target; stop the previous work.",
                parent_id=parent_id,
            )
        ),
    )
    assert child.get("delegation_id") is None
    assert child["interrupted_work"] == {"task_id": parent_id, "generation": 1}
    assert actions.tasks.get(owner, research_id, parent_id)["status"] == "running"
    assert actions.tasks.write(child["id"], 1, "result", {
        "disposition": "answer", "interrupted_work_disposition": "superseded",
    }, status="succeeded")
    source = actions.tasks.get(owner, research_id, parent_id)
    assert source["status"] == "stopped" and source["generation"] == 2
    assert not actions.tasks.write(parent_id, 1, "result", {}, status="succeeded")
    latest = read(ordinary)["delegations"][0]
    assert latest["request"] == delegation["request"] and latest["status"] == "stopped"
    stale_parent = actions.tasks.command(
        owner,
        research_id,
        "start",
        StartTask(
            **op(
                expected_version=read(ordinary)["version"],
                question="Separate discussion of the old message.",
                parent_id=parent_id,
            )
        ),
    )
    assert stale_parent.get("delegation_id") is None


def test_nonblocking_question_stays_answerable_after_explicit_research_correction(ordinary):
    from grammosaic.assistant.tasks.store import StartTask

    actions, owner, research_id, _, _ = ordinary
    result, _ = start(ordinary)
    delegation = result["delegations"][0]
    first = delegation["task_id"]
    question = actions.publish(
        owner,
        research_id,
        c.PublishQuestion(
            **op(
                context={"task_id": first, "generation": 1},
                blocking=False,
                question="独立工作继续时，请有空说明这个概念。",
                gaps=["概念需专家补充"],
            )
        ),
    )
    child = actions.tasks.command(
        owner,
        research_id,
        "start",
        StartTask(
            **op(
                parent_id=first,
                expected_version=read(ordinary)["version"],
                question="先核对另一组材料，保留原委托。",
            )
        ),
    )
    assert child["interrupted_work"] == {"task_id": first, "generation": 1}
    assert actions.tasks.write(child["id"], 1, "result", {
        "disposition": "answer", "interrupted_work_disposition": "continue",
    }, status="succeeded")
    pending = actions.pending_questions(owner, research_id, task_id=first)
    assert [value.id for value in pending] == [question["id"]]
    assert not pending[0].blocking and pending[0].origin.task_id == first
    assert actions.pending_questions(owner, research_id, task_id=child["id"]) == []
    response = actions.reply_user(
        owner,
        research_id,
        c.UserChoice(
            **op(
                question_id=question["id"],
                outcome="free_text",
                text="这个概念应当这样解释。",
            )
        ),
    )
    latest = actions.tasks.get(owner, research_id, response["continuation_task_id"])
    assert latest["parent_id"] == first
    assert latest["delegation_id"] == delegation["id"]
    assert actions.tasks.get(owner, research_id, child["id"])["status"] == "succeeded"
    assert actions.tasks.get(owner, research_id, first)["status"] == "stopped"
    assert not actions.tasks.write(first, 1, "result", {}, status="succeeded")
    assert actions.pending_questions(owner, research_id) == []
    assert read(ordinary)["delegations"][0]["request"] == delegation["request"]


def test_deferring_nonblocking_question_does_not_stop_independent_current_work(ordinary):
    actions, owner, research_id, _, cancelled = ordinary
    result, _ = start(ordinary)
    source = result["delegations"][0]["task_id"]
    assert actions.tasks.write(source, 1, "progress", {}, status="running")
    question = actions.publish(
        owner,
        research_id,
        c.PublishQuestion(
            **op(
                context={"task_id": source, "generation": 1},
                blocking=False,
                question="可稍后反馈的概念问题",
                gaps=["不阻塞当前材料核对"],
            )
        ),
    )
    response = actions.reply_user(
        owner,
        research_id,
        c.UserChoice(
            **op(
                question_id=question["id"],
                outcome="defer",
            )
        ),
    )
    assert response["continuation_task_id"] is None
    current = actions.tasks.get(owner, research_id, source)
    assert current["status"] == "running" and current["generation"] == 1
    assert actions.pending_questions(owner, research_id) == []
    # HTTP cancellation may stop the provider only when its turn was superseded.
    assert not cancelled


def test_closing_blocking_question_resumes_current_shared_state_without_fabricated_answer(ordinary):
    actions, owner, research_id, _, _ = ordinary
    result, _ = start(ordinary)
    source = result["delegations"][0]["task_id"]
    question = actions.publish(
        owner,
        research_id,
        c.PublishQuestion(
            **op(
                context={"task_id": source, "generation": 1},
                question="需要专家限定的问题",
                gaps=["缺少概念限定"],
            )
        ),
    )
    assert question["blocking"] is True
    assert actions.tasks.write(
        source, 1, "result", {"text": "待专家限定"}, status="waiting_for_input"
    )
    response = actions.reply_user(
        owner,
        research_id,
        c.UserChoice(
            **op(
                question_id=question["id"],
                outcome="refuse",
            )
        ),
    )
    child = actions.tasks.get(owner, research_id, response["continuation_task_id"])
    assert child["status"] == "queued" and child["parent_id"] == source
    assert "supplied no answer" in child["question"]
    with actions.database.session() as session:
        saved = session.get(TaskRow, child["id"])
        assert saved.payload["session_context"]["source"] == "host_continuation"
        assert saved.payload["user_message_event_id"] is None
    assert actions.pending_questions(owner, research_id) == []


def test_expert_reply_can_recover_failed_turn_without_reviving_old_generation(ordinary):
    actions, owner, research_id, _, _ = ordinary
    result, _ = start(ordinary)
    original = result["delegations"][0]
    source = original["task_id"]
    question = actions.publish(
        owner,
        research_id,
        c.PublishQuestion(
            **op(
                context={"task_id": source, "generation": 1},
                question="需要专家补充后解释",
                gaps=["缺少概念限定"],
            )
        ),
    )
    assert actions.tasks.write(
        source, 1, "error", {"message": "Synthetic provider failure"}, status="failed"
    )
    assert [q.id for q in actions.pending_questions(owner, research_id)] == [question["id"]]
    choice = actions.reply_user(
        owner,
        research_id,
        c.UserChoice(
            **op(
                question_id=question["id"],
                outcome="free_text",
                text="限定已经补充，请继续。",
            )
        ),
    )
    child = actions.tasks.get(owner, research_id, choice["continuation_task_id"])
    assert child["id"] != source and child["parent_id"] == source
    assert child["delegation_id"] == original["id"]
    assert not actions.tasks.write(source, 1, "result", {}, status="succeeded")


@pytest.mark.parametrize("ended", ["stopped", "completed"])
def test_answer_cannot_revive_ended_delegation_or_reassign_its_original_question(ordinary, ended):
    actions, owner, research_id, _, _ = ordinary
    result, _ = start(ordinary)
    original = result["delegations"][0]
    question = actions.publish(
        owner,
        research_id,
        c.PublishQuestion(
            **op(
                context={"task_id": original["task_id"], "generation": 1},
                question="保留原问题身份",
                gaps=["缺少专家限定"],
            )
        ),
    )
    with actions.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        d.put(record, {**d.find(record, original["id"]), "status": ended})
        session.commit()
    assert actions.pending_questions(owner, research_id) == []
    with pytest.raises(ConflictError, match="停止或完成"):
        actions.reply_user(
            owner,
            research_id,
            c.UserChoice(
                **op(
                    question_id=question["id"],
                    outcome="free_text",
                    text="不能隐式重开原委托。",
                )
            ),
        )
    assert read(ordinary)["delegations"][0]["task_id"] == original["task_id"]


@pytest.mark.parametrize("source_status", ["running", "succeeded"])
def test_host_background_turn_inherits_execution_scope_without_forging_user_origin(
    ordinary, source_status
):
    from grammosaic.assistant.tasks.store import StartTask

    actions, owner, research_id, _, _ = ordinary
    source = actions.tasks.command(
        owner,
        research_id,
        "start",
        StartTask(
            **op(
                expected_version=read(ordinary)["version"],
                question="计算后保存图形。",
            )
        ),
    )
    assert actions.tasks.write(source["id"], 1, "progress", {}, status=source_status)
    resources = actions.tasks.resources()
    with actions.database.session() as session:
        research = session.get(ResearchRecord, research_id)
        original = session.get(TaskRow, source["id"])
        child_id = actions._continue(
            session,
            research,
            original,
            owner,
            "原后台工作已完成。",
            resources=resources,
            continuation_reason="background_work",
        )
        session.commit()
    child = actions.tasks.get(owner, research_id, child_id)
    assert child["origin"] == "host_continuation" and not child["background_delivery"]
    assert child["delegated_request"]["text"] == "计算后保存图形。"
    with actions.database.session() as session:
        row = session.get(TaskRow, child_id)
        assert row.payload["session_context"]["source"] == "host_continuation"
        assert row.payload["session_context"]["continuation_from"] == {
            "task_id": source["id"],
            "generation": source["generation"],
            "reason": "background_work",
        }
        assert row.payload.get("user_message_event_id") is None
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        StartTask(**op(expected_version=1, question="伪造宿主来源", origin="host_continuation"))


def test_defer_with_actual_user_restriction_supersedes_current_independent_turn(ordinary):
    actions, owner, research_id, _, _ = ordinary
    result, _ = start(ordinary)
    original = result["delegations"][0]
    source = original["task_id"]
    assert actions.tasks.write(source, 1, "progress", {}, status="running")
    question = actions.publish(
        owner,
        research_id,
        c.PublishQuestion(
            **op(
                context={"task_id": source, "generation": 1},
                blocking=False,
                question="可以稍后判断的问题",
                gaps=["无需阻塞独立读取"],
            )
        ),
    )
    raw = "  暂缓这个问题；不要计算，只核对原来源。  "
    choice = actions.reply_user(
        owner,
        research_id,
        c.UserChoice(
            **op(
                question_id=question["id"],
                outcome="defer",
                text=raw,
            )
        ),
    )
    child_id = choice["continuation_task_id"]
    assert child_id and actions.tasks.get(owner, research_id, child_id)["origin"] == "user"
    message = actions.user_request(
        owner, research_id, c.ActionContext(task_id=child_id, generation=1)
    )
    assert message.text == raw
    assert not actions.tasks.write(source, 1, "result", {}, status="succeeded")
    assert read(ordinary)["delegations"][0]["request"] == original["request"]


@pytest.mark.parametrize(
    "count,source_status", [(1, "waiting_for_input"), (2, "waiting_for_input"), (1, "failed")]
)
def test_ordinary_conversation_reply_binds_only_one_unambiguous_blocking_question(
    ordinary,
    count,
    source_status,
):
    from grammosaic.assistant.tasks.store import TaskCommand

    actions, owner, research_id, _, _ = ordinary
    result, _ = start(ordinary)
    source = result["delegations"][0]["task_id"]
    questions = [
        actions.publish(
            owner,
            research_id,
            c.PublishQuestion(
                **op(
                    context={"task_id": source, "generation": 1},
                    question=f"需要补充的第{index}个问题",
                    gaps=["尚需专家限定"],
                )
            ),
        )
        for index in range(count)
    ]
    assert actions.tasks.write(
        source, 1, "error", {"message": "Synthetic waiting/failure"}, status=source_status
    )
    previous = actions.tasks.get(owner, research_id, source)
    raw = "  这是当前对话的真实补充；不代表科学上已经充分回答。  "
    reply = actions.tasks.command(
        owner,
        research_id,
        "reply",
        TaskCommand(
            **op(
                expected_version=previous["version"],
                reply=raw,
            )
        ),
        source,
    )
    assert reply["generation"] == 2 and reply["status"] == "queued"
    assert not actions.tasks.write(source, 1, "result", {}, status="succeeded")
    pending = actions.pending_questions(owner, research_id, task_id=source)
    assert len(pending) == (0 if count == 1 else count)
    state = actions.state(owner, research_id, c.ActionContext(task_id=source, generation=2))
    if count == 1:
        choice = next(
            value for value in state["choices"] if value["question_id"] == questions[0]["id"]
        )
        assert choice["outcome"] == "free_text" and choice["text"] == raw
        assert choice["continuation_task_id"] == source
    else:
        assert state["choices"] == []
    assert (
        actions.user_request(owner, research_id, c.ActionContext(task_id=source, generation=2)).text
        == raw
    )


@pytest.mark.parametrize("kind", ["material", "analysis"])
def test_question_affected_targets_are_owned_objects_not_implicit_execution_authority(
    ordinary, kind
):
    actions, owner, research_id, _, _ = ordinary
    result, _ = start(ordinary)
    source = result["delegations"][0]["task_id"]
    with pytest.raises(ConflictError, match="对象不属于当前研究"):
        actions.publish(
            owner,
            research_id,
            c.PublishQuestion(
                **op(
                    context={"task_id": source, "generation": 1},
                    question="所影响的原对象",
                    targets=[{"kind": kind, "id": "unowned-object"}],
                    gaps=["需专家确认"],
                )
            ),
        )
    assert actions.pending_questions(owner, research_id) == []


def test_multiple_questions_in_an_independent_turn_survive_a_real_reply_and_restart(ordinary):
    from grammosaic.assistant.tasks.store import StartTask, TaskCommand

    actions, owner, research_id, _, _ = ordinary
    source = actions.tasks.command(
        owner,
        research_id,
        "start",
        StartTask(
            **op(
                expected_version=read(ordinary)["version"],
                question="只讨论当前两项概念。",
            )
        ),
    )
    assert not source.get("delegation_id")
    questions = [
        actions.publish(
            owner,
            research_id,
            c.PublishQuestion(
                **op(
                    context={"task_id": source["id"], "generation": 1},
                    question=f"第{index}项概念的限定",
                    gaps=["需专家限定"],
                )
            ),
        )
        for index in range(2)
    ]
    assert actions.tasks.write(source["id"], 1, "result", {}, status="waiting_for_input")
    prior = actions.tasks.get(owner, research_id, source["id"])
    response = actions.tasks.command(
        owner,
        research_id,
        "reply",
        TaskCommand(
            **op(
                expected_version=prior["version"],
                reply="先核对这两项原定义。",
            )
        ),
        source["id"],
    )
    assert response["generation"] == 2
    assert {q.id for q in actions.pending_questions(owner, research_id)} == {
        q["id"] for q in questions
    }
    actions.tasks.recover()
    assert actions.tasks.get(owner, research_id, source["id"])["status"] == "interrupted"
    assert {q.id for q in actions.pending_questions(owner, research_id)} == {
        q["id"] for q in questions
    }
    choice = actions.reply_user(
        owner,
        research_id,
        c.UserChoice(
            **op(
                question_id=questions[0]["id"],
                outcome="free_text",
                text="明确回答第一项概念。",
            )
        ),
    )
    assert choice["continuation_task_id"] != source["id"]
    assert [
        q.id
        for q in actions.pending_questions(
            owner,
            research_id,
            task_id=choice["continuation_task_id"],
        )
    ] == [questions[1]["id"]]
    assert not actions.tasks.write(source["id"], 2, "result", {}, status="succeeded")


def test_new_expert_evidence_reopens_related_work_without_rewriting_completed_delivery(ordinary):
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.research.records import SaveResearchRecord, read_records, save
    from grammosaic.storage.workspace import ReportRow

    actions, owner, research_id, _, _ = ordinary
    original = start(ordinary)[0]["delegations"][0]
    context = {"task_id": original["task_id"], "generation": 1}
    assert actions.tasks.write(original["task_id"], 1, "started", {}, status="running")

    def record(summary, *, task_context, **extra):
        return save(
            actions.research,
            owner,
            research_id,
            SaveResearchRecord(
                **op(
                    record_type="reason",
                    title=summary,
                    summary=summary,
                    content=summary,
                    basis="researcher_decision",
                    **extra,
                )
            ),
            task_context=task_context,
        )

    basis = record("Expert confirms the measure concerns norms.", task_context=context)
    ended = record(
        "A limited answer based on the original definition.",
        task_context=context,
        related_record_ids=[basis.id],
        reconsider_when="An original definition changes the coding.",
        closure_review={
            "outcome": "evidence_limited",
            "answer": "The measure describes norms.",
            "stop_reason": "Behavioral observations are unavailable.",
            "remaining_uncertainties": ["Observed behavior is unknown."],
        },
    )
    # Stand in only for the already-finished delivery; report creation is exercised
    # by the complete synthetic journey. Its stored content must never be relabeled.
    saved_report = {"html": "<p>Original limited answer</p>", "closure_record_id": ended.id}
    with actions.database.session() as session:
        research = session.get(ResearchRecord, research_id)
        d.put(research, {**d.find(research, original["id"]), "status": "completed"})
        source = session.get(TaskRow, original["task_id"])
        source.status = "succeeded"
        session.add(
            ReportRow(id="original-delivery", research_id=research_id, payload=saved_report)
        )
        session.commit()
    current = read(ordinary)
    user_text = (
        "The definition distinguishes reported norms from actual practice. Reconsider the answer."
    )
    followup = actions.tasks.command(
        owner,
        research_id,
        "start",
        StartTask(
            **op(
                expected_version=current["version"],
                parent_id=original["task_id"],
                question=user_text,
                origin="user",
            )
        ),
    )
    # Continuing the conversation alone does not revive or overwrite the old mandate.
    assert followup.get("delegation_id") is None
    assert actions.tasks.write(
        followup["id"], followup["generation"], "started", {}, status="running"
    )
    reopened = d.start_research(
        actions.research,
        owner,
        research_id,
        d.StartResearchDelegation(**op(request="Do not substitute this model summary")),
        task_context={"task_id": followup["id"], "generation": followup["generation"]},
    )
    new = next(value for value in reopened["delegations"] if value["id"] != original["id"])
    assert new["request"] == user_text and new["status"] == "active"
    assert (
        next(value for value in reopened["delegations"] if value["id"] == original["id"])["status"]
        == "completed"
    )
    changed = record(
        "Separate norms from reports of actual practice.",
        task_context={"task_id": followup["id"], "generation": followup["generation"]},
        action="correct",
        supersedes=basis.id,
    )
    with actions.database.session() as session:
        research = session.get(ResearchRecord, research_id)
        memory = {item.id: item for item in read_records(session, research)}
        assert memory[ended.id].status == "needs_review"
        assert memory[changed.id].status == "active"
        assert memory[ended.id].closure_review.answer == "The measure describes norms."
        assert session.get(ReportRow, "original-delivery").payload == saved_report


def test_followup_without_the_agreed_report_keeps_original_work_eligible(ordinary):
    from grammosaic.assistant.tasks.store import StartTask

    actions, owner, research_id, _, _ = ordinary
    study, _ = start(ordinary, requested_outputs=["report"])
    delegation = study["delegations"][0]
    source = delegation["task_id"]
    assert actions.tasks.write(source, 1, "progress", {}, status="running")
    question = actions.tasks.command(
        owner, research_id, "start", StartTask(**op(
            parent_id=source, expected_version=read(ordinary)["version"],
            question="解释刚才的对照，并在这里核对完这一轮。",
        ))
    )
    assert actions.tasks.write(question["id"], 1, "result", {
        "disposition": "answer", "text": "本轮核对已完成。",
        "interrupted_work_disposition": "fulfilled",
        "delivery": {"status": "complete", "items": []},
    }, status="succeeded")
    original = actions.tasks.get(owner, research_id, source)
    assert original["status"] == "running"
    assert not original.get("work_resolution")
    saved = read(ordinary)["delegations"][0]
    assert saved["status"] == "delivering"
    assert saved["task_id"] == source


def final_answer(text="根据目前证据，无法区分这两种解释。", **extra):
    return {
        "text": text, "disposition": "deliver", "status": "answered",
        "delivery": {"status": "complete", "items": []}, **extra,
    }


def save_product(ordinary, task_id, run_id, *, replaces=None, figure=False):
    from grammosaic.storage.workspace import CodeRunRow

    actions, _, research_id, _, _ = ordinary
    product = {"name": "table.csv", "media_type": "text/csv", "size": 34}
    if figure:
        product = {
            "name": "result.json", "media_type": "application/json", "size": 48,
            "view": {"title": "比较图"},
        }
        if replaces:
            product["view"]["replaces"] = {"run_id": replaces, "artifact_name": product["name"]}
    with actions.database.session() as session:
        session.add(CodeRunRow(
            id=run_id, operation_id=run_id, research_id=research_id,
            payload={"status": "succeeded", "task_context": {"task_id": task_id, "generation": 1},
                     "artifacts": [product]},
        ))
        session.commit()
    return {"kind": "code", "id": run_id, "artifact_name": product["name"]}


def test_reply_and_an_earlier_original_complete_once_in_one_transaction(ordinary, clients):
    from grammosaic.storage.workspace import CodeRunRow, ReportRow

    actions, _, research_id, _, _ = ordinary
    client, other, _ = clients
    previous, _ = task(ordinary, "请整理一个比较表。")
    table = save_product(ordinary, previous, "earlier")
    assert actions.tasks.write(previous, 1, "result", {"text": "已整理好。"}, status="succeeded")
    study, _ = start(ordinary, requested_outputs=["table"])
    mandate, = study["delegations"]
    owner = mandate["task_id"]
    with actions.database.session() as session:
        session.add(CodeRunRow(
            id="not-ours", research_id=research_id, operation_id="unrelated",
            payload={"background": True, "status": "running",
                     "task_context": {"task_id": previous, "generation": 1}},
        ))
        session.add(ReportRow(
            id="not-our-report", research_id=research_id,
            payload={"publication": "published", "final_for_delegation_id": "another"},
        ))
        session.commit()
    result = final_answer(
        "见[社会](E1.row1)和[语言](E1.row2)两个分母。",
        inline_links={f"E1.row{i}": {"kind": "evidence", "id": "earlier",
                      "location": {**table, "row_indices": [i - 1]}} for i in (1, 2)},
    )
    root = f"/api/researches/{research_id}"
    assert client.get(root + "/delivery").json() is None
    assert actions.tasks.write(owner, 1, "result", result, status="succeeded")
    assert not actions.tasks.write(owner, 1, "result", final_answer("重复"), status="succeeded")
    saved, = read(ordinary)["delegations"]
    assert saved["status"] == "completed"
    assert saved["delivered_reply"] == {"task_id": owner, "generation": 1}
    actual = client.get(root + "/delivery").json()
    assert "report_id" not in actual and "text" not in actual
    assert (actual["task_id"], actual["generation"]) == (owner, 1)
    (artifact,) = actual["artifacts"]
    assert artifact["target"]["id"] == "earlier" and artifact["artifact_category"] == "table"
    assert other.get(root + "/delivery").status_code == 404
    reply = client.get(root + "/tasks/" + owner).json()
    assert reply["result"]["text"] == result["text"]
    assert reply["reply_links"]["E1.row2"]["location"]["row_indices"] == [1]


@pytest.mark.parametrize("reason", [
    "answer", "incomplete", "no_text", "missing_table", "report", "unrelated", "replaced",
    "ambiguous", "shelf", "calculation", "blocked", "stale", "question", "partial",
])
def test_only_the_agreed_complete_work_settles_a_mandate(ordinary, reason):
    from grammosaic.research.delivery import read as outcome
    from grammosaic.storage.workspace import CodeRunRow

    actions, owner, research_id, _, _ = ordinary
    products = {
        "missing_table": ["figure", "table"], "report": ["table", "report"],
        "unrelated": ["table"], "replaced": ["figure"], "ambiguous": ["table"],
    }
    if reason == "unrelated":
        previous, _ = task(ordinary, "另一个问题")
        save_product(ordinary, previous, "other")
        assert actions.tasks.write(previous, 1, "result", {"text": "已答复。"}, status="succeeded")
    shelf = [{"label": "领属", "material_kind": "source", "excerpt": "领属表达"}]
    study, _ = start(ordinary, requested_outputs=products.get(reason, []),
                     shelf_materials=shelf if reason == "shelf" else [])
    tid = study["delegations"][0]["task_id"]
    data, status, expected = final_answer(), "succeeded", "active"
    if reason == "answer":
        data["disposition"] = "answer"
    elif reason == "incomplete":
        data["delivery"]["status"] = "partial"
    elif reason == "no_text":
        data["text"] = "  "
    elif reason in {"missing_table", "report", "ambiguous", "partial"}:
        save_product(ordinary, tid, "one", figure=reason == "missing_table")
        if reason == "ambiguous":
            save_product(ordinary, tid, "another")
        if reason == "partial":
            data["delivery"]["items"] = [{"id": "missing", "state": "missing", "description": "x"}]
            data["delivery"]["status"] = "partial"
    elif reason == "replaced":
        old = save_product(ordinary, tid, "prior", figure=True)
        save_product(ordinary, tid, "current", figure=True, replaces="prior")
        data = final_answer("[原图](E1)", inline_links={"E1": old})
    elif reason == "calculation":
        with actions.database.session() as session:
            session.add(CodeRunRow(
                id="pending", research_id=research_id, operation_id="pending",
                payload={"background": True, "status": "running",
                         "task_context": {"task_id": tid, "generation": 1}},
            ))
            session.commit()
    elif reason == "blocked":
        data = final_answer("外部数据库未响应。", disposition="blocked")
        expected = "blocked"
    elif reason == "stale":
        status, expected = "stale", "interrupted"
    elif reason == "question":
        status, expected = "waiting_for_input", "needs_input"
        data = {"question": "哪个时间范围？", "disposition": "wait_researcher"}
    assert actions.tasks.write(tid, 1, "result", data, status=status)
    current, = read(ordinary)["delegations"]
    assert current["status"] == expected
    assert not current.get("delivered_reply")
    assert outcome(actions.research, owner, research_id) is None


def test_delivery_keeps_the_original_figure_after_new_work(ordinary):
    from grammosaic.research.delivery import read as outcome

    actions, owner, rid, _, _ = ordinary
    study, _ = start(ordinary, requested_outputs=["figure"])
    tid = study["delegations"][0]["task_id"]
    save_product(ordinary, tid, "v1", figure=True)
    assert actions.tasks.write(tid, 1, "result", final_answer(), status="succeeded")
    saved = outcome(actions.research, owner, rid)
    assert saved.artifacts[0].target.id == "v1"
    save_product(ordinary, tid, "v2", figure=True, replaces="v1")
    assert outcome(actions.research, owner, rid) == saved


def test_report_selects_the_cited_original_when_distinct_tables_exist(ordinary):
    from grammosaic.research.delivery import requested_products

    actions, _, rid, _, _ = ordinary
    study, _ = start(ordinary, requested_outputs=["table", "report"])
    value, = study["delegations"]
    tid = value["task_id"]
    save_product(ordinary, tid, "intermediate")
    table = save_product(ordinary, tid, "cited")
    with actions.database.session() as session:
        research = session.get(ResearchRecord, rid)
        writer = session.get(TaskRow, tid)
        narrative = {
            "title": "Saved table",
            "blocks": [
                {
                    "kind": "artifact",
                    "id": "p_0000000000000001",
                    "run_id": "cited",
                    "name": "table.csv",
                }
            ],
        }
        result, = requested_products(session, research, value, writer, {}, narrative=narrative)
        assert result["target"] == table
