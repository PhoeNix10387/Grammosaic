"""A question keeps its own attachments and targets only the interrupted generation."""

# ruff: noqa: F401,F811
import pytest

from grammosaic.assistant.tasks.store import TaskCommand
from grammosaic.errors import ConflictError
from grammosaic.storage.workspace import ArtifactRow, CodeRunRow, TaskRow
from tests.fixtures.assistant.actions import action_lab, clients, start, task
from tests.fixtures.workspace import op


def test_independent_draft_survives_a_race_and_cannot_resume_the_old_thread(action_lab):
    from grammosaic.assistant.tasks.session import recent_history
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.errors import InvalidInputError

    lab = action_lab
    research_id = lab.research["id"]
    store = lab.runtime.store
    source = start(lab, "讨论甲里的暂定解释")
    draft = StartTask(**op(
        question="从另一处证据开始", expected_version=lab.research["version"],
        new_discussion=True,
    ))

    def send(body):
        return store.command(lab.owner, research_id, "start", body)

    with pytest.raises(ConflictError, match="当前任务"):
        send(draft)
    assert store.live(source["id"], 1)
    assert store.write(source["id"], 1, "result", {"text": "甲的回复"}, status="succeeded")
    for conflict in (
        {"parent_id": source["id"]}, {"parent_message_event_id": 1},
        {"recommendation_index": 0}, {"origin": "initial_question"},
    ):
        with pytest.raises(InvalidInputError, match="另起讨论"):
            send(draft.model_copy(update=conflict))
    fresh = send(draft)
    assert send(draft) == fresh
    with pytest.raises(ConflictError, match="Operation ID reused"):
        send(draft.model_copy(update={"new_discussion": False}))
    assert not fresh["parent_id"] and not fresh.get("interrupted_work")

    def history(row):
        history = recent_history(lab.service, lab.owner, research_id, row["id"])
        return {entry["task_id"] for entry in history}

    assert not history(fresh)
    assert store.write(fresh["id"], 1, "result", {"text": "乙的回复"}, status="succeeded")
    back = start(lab, "回到讨论甲", parent_id=source["id"])
    assert history(back) == {source["id"]}
    assert store.write(back["id"], 1, "result", {"text": "继续解释"}, status="succeeded")
    again = start(lab, "只按刚才引的另一处证据", parent_id=fresh["id"])
    assert history(again) == {fresh["id"]}


def test_duplicate_stop_receipt_cannot_cancel_a_resumed_attempt(action_lab):
    from tests.fixtures.assistant.actions import tools

    lab = action_lab
    original = start(lab)
    url = f"/api/researches/{lab.research['id']}/tasks/{original['id']}"
    stop = op(expected_version=original["version"])

    def send(action, body):
        response = lab.a.post(f"{url}/{action}", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def register(row):
        tool, ctx = tools(lab, row)
        lab.runtime.contexts[row["id"], row["generation"]] = ctx
        tool.close()
        return ctx

    old = register(original)
    stopped = send("stop", stop)
    assert old.cancelled.is_set()
    resumed = send("continue", op(expected_version=stopped["version"]))
    current = register(resumed)
    assert send("stop", stop) == stopped
    assert not current.cancelled.is_set()
    assert lab.runtime.store.live(resumed["id"], resumed["generation"])
    send("stop", op(expected_version=resumed["version"]))
    assert current.cancelled.is_set()


@pytest.mark.parametrize("decision", ["stopped", "superseded", "fulfilled"])
def test_multiple_questions_preserve_source_and_resolve_only_its_work(action_lab, decision):
    lab = action_lab
    store = lab.runtime.store
    source = start(lab)
    first = start(lab, "解释这项指标")
    second = start(lab, "取消后续步骤", parent_id=first["id"])
    link = {"task_id": source["id"], "generation": source["generation"]}
    assert first["parent_id"] == source["id"]
    assert first["interrupted_work"] == second["interrupted_work"] == link
    assert store.live(source["id"], source["generation"])
    research_id = lab.research["id"]
    with store.database.session() as session:
        session.add(ArtifactRow(task_id=source["id"], ref="existing", payload={"tool": "test"}))
        session.add(
            CodeRunRow(
                id="pending",
                research_id=research_id,
                operation_id="pending",
                payload={"background": True, "task_context": link, "status": "running"},
            )
        )
        session.commit()
    assert store.write(
        first["id"], 1, "result", {"interrupted_work_disposition": "continue"}, status="succeeded"
    )
    assert store.live(source["id"], 1)
    assert store.write(
        second["id"], 1, "result", {"interrupted_work_disposition": decision}, status="succeeded"
    )
    store.resolve_interrupted_work(second["id"], 1, decision)
    assert not store.write(source["id"], 1, "result", {"text": "late"}, status="succeeded")
    final = task(lab, source["id"])
    assert final["generation"] == (1 if decision == "fulfilled" else 2)
    assert final["status"] == ("succeeded" if decision == "fulfilled" else "stopped")
    assert final["work_resolution"] == {
        "disposition": decision, "generation": 1, "by": {"task_id": second["id"], "generation": 1},
    }
    assert final["result"] is None
    if decision in {"stopped", "superseded"}:
        with pytest.raises(ConflictError, match="撤回或替换"):
            store.command(
                lab.owner, research_id, "continue",
                TaskCommand(**op(expected_version=final["version"])), source["id"],
            )
    with store.database.session() as session:
        assert session.get(CodeRunRow, "pending").payload["status"] == (
            "running" if decision == "fulfilled" else "stopped"
        )
        assert session.get(ArtifactRow, (source["id"], "existing")).payload["tool"] == "test"
    assert {v.id: v for v in store.summaries(lab.owner, research_id)}[
        second["id"]
    ].interrupted_work.model_dump() == link


def test_reply_to_answered_interjection_keeps_work_separate_from_discussion(action_lab):
    lab = action_lab
    store = lab.runtime.store
    history = start(lab, "旧讨论")
    assert store.write(history["id"], 1, "result", {"text": "停止旧核查。"}, status="succeeded")
    saved = next(
        item for item in store.summaries(lab.owner, lab.research["id"]) if item.id == history["id"]
    )
    original = start(lab, "核对全表")
    first = start(lab, "首图为什么缺了几种语言？", references=[{
        "kind": "activity",
        "source": {"kind": "message", "id": str(saved.assistant_message_event_id)},
        "excerpt": "停止旧核查。",
    }])
    assert first["parent_id"] == original["id"]
    assert first["interrupted_work"] == {"task_id": original["id"], "generation": 1}
    assert store.write(
        first["id"], 1, "result", {"disposition": "answer", "text": "这些语言缺少编码。"},
        status="succeeded",
    )
    second = start(lab, "再按地区核查这些缺失。", parent_id=first["id"])
    assert second["parent_id"] == first["id"]
    assert second["interrupted_work"] == {"task_id": original["id"], "generation": 1}
    unrelated = start(lab, "结束这一轮", parent_id=history["id"])
    assert not unrelated.get("interrupted_work")
    assert store.write(
        unrelated["id"], 1, "result", {"interrupted_work_disposition": "stopped"},
        status="succeeded",
    )
    assert store.live(original["id"], 1)


def test_recovered_question_cannot_stop_a_resumed_parent(action_lab):
    lab = action_lab
    store = lab.runtime.store
    source = start(lab)
    question = start(lab, "一个追问")
    store.recover()

    def resume(row):
        current = task(lab, row["id"])
        return store.command(
            lab.owner,
            lab.research["id"],
            "continue",
            TaskCommand(**op(expected_version=current["version"])),
            row["id"],
        )

    resumed_source = resume(source)
    resumed_question = resume(question)
    assert resumed_question["interrupted_work"] == {"task_id": source["id"], "generation": 1}
    assert store.write(
        resumed_question["id"],
        resumed_question["generation"],
        "result",
        {"interrupted_work_disposition": "stopped"},
        status="succeeded",
    )
    assert store.live(resumed_source["id"], resumed_source["generation"])


def test_saved_answer_is_preserved_and_its_late_code_notice_is_suppressed(action_lab):
    from grammosaic.assistant.tasks.code_continuation import _deliver

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    source = start(lab)
    with store.database.session() as session:
        row = session.get(TaskRow, source["id"])
        row.payload = {**row.payload, "background_delivery": True}
        row.status = "running"
        session.commit()
    question = start(lab, "只说明已保存的结果")
    link = {"task_id": source["id"], "generation": 1}
    assert question["interrupted_work"] == link
    with store.database.session() as session:
        session.add(
            CodeRunRow(
                id="complete",
                research_id=research_id,
                operation_id="complete",
                payload={
                    "background": True,
                    "task_context": link,
                    "status": "succeeded",
                    "created_at": "2026-12-10",
                },
            )
        )
        session.commit()
    assert store.write(
        source["id"],
        1,
        "result",
        {
            "disposition": "wait_background",
            "text": "已保存",
            "delivery": {
                "status": "blocked",
                "items": [
                    {"id": "pending:complete", "state": "blocked", "description": "正在等待输出"},
                ],
            },
        },
        status="succeeded",
    )
    assert store.write(
        question["id"], 1, "result", {"interrupted_work_disposition": "stopped"}, status="succeeded"
    )
    published = task(lab, source["id"])
    assert (published["generation"], published["status"], published["result"]["text"]) == (
        1,
        "succeeded",
        "已保存",
    )
    _deliver(lab.runtime, lab.owner, research_id, link, "complete")
    assert not lab.submitted
    with store.database.session() as session:
        assert session.get(CodeRunRow, "complete").payload["status"] == "succeeded"


def test_independently_delivered_parent_keeps_its_own_completion(action_lab):
    lab = action_lab
    store = lab.runtime.store
    source = start(lab)
    question = start(lab, "请说明分母")
    assert store.write(
        source["id"], 1, "result", {"disposition": "answer", "text": "原任务已单独交付"},
        status="succeeded",
    )
    assert store.write(
        question["id"], 1, "result",
        {
            "disposition": "answer", "text": "分母已经核对",
            "interrupted_work_disposition": "fulfilled",
        },
        status="succeeded",
    )
    original = task(lab, source["id"])
    assert original["result"]["text"] == "原任务已单独交付"
    assert not original.get("work_resolution")
