"""Exercise the real workbench validator, including writes during a read."""

from sqlalchemy import event

from grammosaic.assistant.tasks.surrogate_threads import ResearchThreadBinding
from grammosaic.storage.workspace import (
    EventRow,
    ReportRow,
    ResearchRecord,
    TaskRow,
    TaskThreadRow,
    WorkbenchRevisionRow,
)
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def running(client, monkeypatch):
    study = create(client)
    root = f"/api/researches/{study['id']}/tasks"
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    request = op(expected_version=study["version"], question="看一下语序")
    task = client.post(root, json=request).json()
    key = (task["id"], task["generation"])
    assert runtime.store.write(*key, "progress", {}, status="running")
    return runtime.store, root, key, study["id"]


def test_progress_is_streamed_without_reloading_the_workbench(clients, monkeypatch, tmp_path):
    client, other, _ = clients
    store, root, key, study = running(client, monkeypatch)
    url = root + "?view=workbench"
    events = root + "/" + key[0] + "/events"
    after = client.get(events).json()[-1]["id"]
    headers = {"If-None-Match": client.get(url).headers["etag"]}

    for author in (client, other):
        foreign, _, foreign_key, _ = running(author, monkeypatch)
        assert foreign.write(*foreign_key, "result", {"text": "已完成"}, status="succeeded")
    owner = client.get("/api/auth/me").json()["id"]
    cursor = ResearchThreadBinding(store.database, owner, study, *key, cwd=tmp_path)
    assert cursor.claim() is None
    cursor.save("cli", prompt_state={"step": 1})
    assert store.write(*key, "model_progress", {"state": "active"})
    assert client.get(url, headers=headers).status_code == 304
    assert other.get(url, headers=headers).status_code == 404
    assert [row["kind"] for row in client.get(events, params={"after": after}).json()] == [
        "model_progress"
    ]

    assert store.write(*key, "result", {"text": "已完成"}, status="succeeded")
    assert client.get(url, headers=headers).json()[0]["status"] == "succeeded"


def test_cli_progress_does_not_read_or_reserialize_the_task(clients, monkeypatch, tmp_path):
    client, _, _ = clients
    store, _, key, study = running(client, monkeypatch)
    owner = client.get("/api/auth/me").json()["id"]
    with store.database.session() as session:
        task = session.get(TaskRow, key[0])
        original = {**task.payload, "input": {**task.payload["input"], "inert": "x" * 1048576}}
        task.payload = original
        session.commit()
    cursor = ResearchThreadBinding(store.database, owner, study, *key, cwd=tmp_path)
    statements = []

    def capture(conn, raw, sql, parameters, context, many):
        if sql.startswith("SELECT"):
            for column in context.compiled.statement.selected_columns:
                for model in (ResearchRecord, EventRow, TaskRow):
                    assert not column.shares_lineage(model.__table__.c.payload)
        statements.append(sql.lower())

    event.listen(store.database.engine, "before_cursor_execute", capture)
    try:
        listed = store.summaries(owner, study)
        assert listed[0].editable_message.text == "看一下语序"
        assert cursor.claim() is None
        statements.clear()
        cursor.save("cli", prompt_state={"step": 1}, tool_catalog={"available": ["read"]})
        prior = len(statements)
        cursor.save("cli", prompt_state={"step": 2})
        assert all("tool_catalog" not in sql for sql in statements[prior:])
        assert cursor.lending(True)["prompt_state"] == {"step": 2}
        assert cursor.lending(False)["tool_catalog"] == {"available": ["read"]}
    finally:
        event.remove(store.database.engine, "before_cursor_execute", capture)
    assert all("workspace_tasks.payload" not in sql and "update workspace_tasks " not in sql
               for sql in statements)
    with store.database.session() as session:
        task = session.get(TaskRow, key[0])
        assert task.payload == original
        task.generation += 1
        session.commit()
    cursor.save("late")
    with store.database.session() as session:
        assert session.get(TaskThreadRow, key[0]).thread_id == "cli"


def test_publication_and_rollback_refresh_only_the_committed_view(clients, monkeypatch):
    client, _, _ = clients
    store, root, _, study = running(client, monkeypatch)
    url = root + "?view=workbench"
    headers = {"If-None-Match": client.get(url).headers["etag"]}
    with store.database.session() as session:
        draft = ReportRow(id="report", research_id=study, payload={"publication": "draft"})
        session.add(draft)
        session.commit()
        draft.payload = {"publication": "published"}
        session.flush()
        session.rollback()
        assert client.get(url, headers=headers).status_code == 304
        for publication in ("published", "draft"):
            draft.payload = {"publication": publication}
            session.commit()
            response = client.get(url, headers=headers)
            assert response.status_code == 200
            assert response.headers["etag"] != headers["If-None-Match"]
            headers = {"If-None-Match": response.headers["etag"]}


def test_commit_during_task_assembly_cannot_hide_completion(clients, monkeypatch):
    client, _, _ = clients
    store, root, key, _ = running(client, monkeypatch)
    url = root + "?view=workbench"
    original = store.summaries

    def finish_before_assembly(*args, **kwargs):
        monkeypatch.setattr(store, "summaries", original)
        assert store.write(*key, "result", {"text": "已完成"}, status="succeeded")
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "summaries", finish_before_assembly)
    first = client.get(url)
    assert first.json()[0]["status"] == "running"
    changed = client.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert changed.json()[0]["status"] == "succeeded"
    assert client.get(url, headers={"If-None-Match": changed.headers["etag"]}).status_code == 304


def test_replacing_message_retires_cursor_and_deleting_revokes_cached_view(
    clients, monkeypatch, tmp_path
):
    client, _, _ = clients
    store, tasks, key, study = running(client, monkeypatch)
    owner = client.get("/api/auth/me").json()["id"]
    cursor = ResearchThreadBinding(store.database, owner, study, *key, cwd=tmp_path)
    assert cursor.claim() is None
    cursor.save("original")
    root = f"/api/researches/{study}"
    url = tasks + "?view=workbench"
    before = client.get(url)
    event_id = before.json()[0]["editable_message"]["event_id"]
    edited = client.post(root + "/messages/replace", json=op(event_id=event_id, text="查语系"))
    assert edited.status_code == 202
    cursor.save("late")
    changed = client.get(url, headers={"If-None-Match": before.headers["etag"]})
    [current] = changed.json()
    assert current["id"] == edited.json()["id"] != key[0]
    assert current["editable_message"]["text"] == "查语系"
    with store.database.session() as session:
        assert session.get(TaskThreadRow, key[0]) is None
    new_key = current["id"], current["generation"]
    assert store.write(*new_key, "progress", {}, status="running")
    successor = ResearchThreadBinding(store.database, owner, study, *new_key, cwd=tmp_path)
    assert successor.claim() is None
    successor.save("corrected")
    assert store.write(*new_key, "result", {"text": "已核对。"}, status="succeeded")
    headers = {"If-None-Match": client.get(url).headers["etag"]}
    version = client.get(root).json()["version"]
    assert client.request("DELETE", root, json=op(expected_version=version)).status_code == 200
    assert client.get(url, headers=headers).status_code == 404
    with store.database.session() as session:
        assert session.get(WorkbenchRevisionRow, study) is None
        assert session.get(TaskThreadRow, new_key[0]) is None
