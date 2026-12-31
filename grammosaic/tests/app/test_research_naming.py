"""Research labels and user questions have independent lifetimes."""

from functools import partial

import pytest

from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import edit_payload, op


@pytest.fixture
def opening(clients, monkeypatch):
    client, _, _ = clients
    runtime = client.app.state.assistant
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args[2]))
    study = client.post("/api/researches", json=op(
        question="哪些语系的领属结构有差别？", start_discussion=True,
    )).json()
    root = "/api/researches/" + study["id"]
    task = submitted[0]
    first = client.get(f"{root}/tasks/{task['id']}/events").json()[0]
    assert first["kind"] == "message" and first["data"]["text"] == study["question"]

    def complete(title="领属结构的语系差异", status="succeeded", *, generation=task["generation"]):
        write = runtime.store.write
        key = task["id"], generation
        assert write(*key, "started", {}, status="running")
        assert write(*key, "model_completed", {"response": {"research_title": title}})
        assert client.get(root).json()["title"] != title
        if status == "failed":
            return write(*key, "error", {"message": "未完成"}, status=status)
        return write(*key, "result", {"text": "请先说明要比较的范围。"}, status=status)

    return client, root, study, {**task, "user_message_event_id": first["id"]}, complete


@pytest.fixture
def retried(opening):
    client, root, study, task, complete = opening
    assert complete("失败时的拟名", status="failed")
    url = f"{root}/tasks/{task['id']}"
    failed = client.get(url).json()
    assert failed["status"] == "failed"
    assert client.get(root).json()["title"] == "未命名研究"
    resumed = client.post(url + "/continue", json=op(expected_version=failed["version"]))
    resumed.raise_for_status()
    generation = resumed.json()["generation"]
    assert generation == task["generation"] + 1
    return client, root, study, task, partial(complete, generation=generation)


@pytest.mark.parametrize("status", ["succeeded", "waiting_for_input"])
def test_retry_names_the_study_from_this_attempt_and_the_original_user_event(retried, status):
    client, root, original, task, complete = retried
    assert complete("重试时的拟名", status=status)
    named = client.get(root).json()
    assert named["title"] == "重试时的拟名"
    assert named["version"] == original["version"] + 1
    assert named["title_origin"] == {
        "actor": "assistant",
        "task_id": task["id"],
        "message_event_id": task["user_message_event_id"],
    }
    replacement = client.post(root + "/messages/replace", json=op(
        event_id=task["user_message_event_id"], text="比较语序。",
    ))
    replacement.raise_for_status()
    assert client.get(root).json()["title"] == "未命名研究"


def test_retry_without_a_new_name_does_not_reuse_the_failed_draft(retried):
    client, root, original, _, complete = retried
    assert complete(None)
    current = client.get(root).json()
    assert current["title"] == "未命名研究"
    assert current["version"] == original["version"]


def test_manual_title_during_retry_wins(retried):
    client, root, original, _, complete = retried
    edited = client.patch(root, json=edit_payload(original, title="研究者的命名")).json()
    assert complete("重试时的拟名")
    current = client.get(root).json()
    assert current["title"] == "研究者的命名"
    assert current["title_origin"]["actor"] == "user"
    assert current["version"] == edited["version"]


@pytest.mark.parametrize("source", ["host", "altered", "another_task"])
def test_retry_ignores_unrelated_or_unverifiable_input_without_losing_the_answer(retried, source):
    from grammosaic.research.user_messages import read_user_message
    from grammosaic.storage.workspace import TaskRow

    client, root, original, task, complete = retried
    if source == "another_task":
        other = client.post(root + "/tasks", json=op(
            question="另一个问题。", expected_version=original["version"],
        )).json()
    with client.app.state.database.session() as session:
        row = session.get(TaskRow, task["id"])
        assert row.payload["user_message_event_id"] is None
        if source == "host":
            row.payload = {**row.payload, "origin": "host_continuation"}
        elif source == "altered":
            request = {**row.payload["delegated_request"], "text": "未经核实的内容。"}
            row.payload = {**row.payload, "delegated_request": request}
        else:
            message = read_user_message(session, session.get(TaskRow, other["id"]))
            row.payload = {**row.payload, "delegated_request": message.model_dump(mode="json")}
        session.commit()
    assert complete()
    assert client.get(f"{root}/tasks/{task['id']}").json()["status"] == "succeeded"
    assert client.get(root).json()["title"] == "未命名研究"


def test_name_appears_in_directory_and_can_be_edited_without_changing_the_question(opening):
    client, root, original, task, complete = opening
    assert complete(status="waiting_for_input")
    named = client.get(root).json()
    assert named["title"] == "领属结构的语系差异"
    assert named["title_origin"] == {
        "actor": "assistant",
        "task_id": task["id"],
        "message_event_id": task["user_message_event_id"],
    }
    assert named["version"] == original["version"] + 1
    assert client.get("/api/researches").json()[0]["title"] == named["title"]
    later = client.patch(root, json=edit_payload(original, notes="尚未选定范围")).json()
    assert later["title_origin"] == named["title_origin"]
    custom = client.patch(root, json=edit_payload(original, title="  领属关系的比较  ")).json()
    assert custom["question"] == original["question"]
    assert custom["notes"] == later["notes"]
    assert custom["title_origin"]["actor"] == "user"
    assert client.get("/api/researches").json()[0]["title"] == "领属关系的比较"
    assert client.patch(root, json=edit_payload(named, title="另一个名字")).status_code == 409
    assert client.patch(root, json=edit_payload(custom, title="   ")).status_code == 422


def test_manual_title_before_delivery_wins_even_if_equal_to_first_question(opening):
    client, root, original, _, complete = opening
    manual = client.patch(root, json=edit_payload(original, title=original["question"])).json()
    assert complete()
    current = client.get(root).json()
    assert current["title"] == current["question"] == original["question"]
    assert current["version"] == manual["version"]
    assert current["title_origin"]["actor"] == "user"


def test_unattributed_question_copy_never_becomes_an_edit_on_a_late_notes_save(opening):
    from sqlalchemy import select

    from grammosaic.storage.workspace import ResearchRecord, RevisionRecord

    client, root, original, _, complete = opening
    with client.app.state.database.session() as session:
        record = session.get(ResearchRecord, original["id"])
        revision = session.scalar(select(RevisionRecord).where(
            RevisionRecord.research_id == record.id, RevisionRecord.version == record.version,
        ))
        record.payload = {**record.payload, "title": original["question"]}
        revision.payload = {
            **revision.payload,
            "research": {**revision.payload["research"], "title": original["question"]},
        }
        session.commit()
    loaded = client.get(root).json()
    assert loaded["title"] == client.get("/api/researches").json()[0]["title"] == "未命名研究"
    assert complete()
    changed = client.patch(root, json=edit_payload(loaded, notes="先看语系")).json()
    assert changed["title"] == "领属结构的语系差异"
    assert changed["title_origin"]["actor"] == "assistant"
    assert changed["question"] == original["question"]


@pytest.mark.parametrize("manual", [False, True])
def test_replacing_first_question_only_undoes_assistant_naming(opening, manual):
    client, root, _, task, complete = opening
    assert complete()
    named = client.get(root).json()
    if manual:
        changed = client.patch(root, json=edit_payload(named, title="新名字")).json()
        client.patch(root, json=edit_payload(changed, title=named["title"])).raise_for_status()
    result = client.post(root + "/messages/replace", json=op(
        event_id=task["user_message_event_id"], text="我想改为比较语序。",
    ))
    assert result.status_code == 202, result.text
    current = client.get(root).json()
    assert current["question"] == "我想改为比较语序。"
    assert current["title"] == (named["title"] if manual else "未命名研究")
    assert (current.get("title_origin") or {}).get("actor") == ("user" if manual else None)


@pytest.mark.parametrize("title,status", [
    ("哪些语系的领属结构有差别？", "succeeded"),
    ("未完成的答案", "failed"),
    ("很长" * 100, "succeeded"),
    (None, "succeeded"),
])
def test_unusable_draft_does_not_affect_delivery_or_create_a_revision(opening, title, status):
    client, root, original, _, complete = opening
    assert complete(title, status)
    current = client.get(root).json()
    assert current["title"] == "未命名研究"
    assert current["version"] == original["version"]


def test_only_automatic_naming_may_race_an_already_composed_message(opening):
    client, root, original, _, complete = opening
    assert complete()
    body = op(question="再看一下分布。", expected_version=original["version"])
    assert client.post(root + "/tasks", json=body).status_code == 202
    named = client.get(root).json()
    client.patch(root, json=edit_payload(named, question="改变研究方向")).raise_for_status()
    following = op(question="继续。", expected_version=named["version"])
    assert client.post(root + "/tasks", json=following).status_code == 409
