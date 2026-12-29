"""Large tool reads must not rewrite the task's frozen research snapshot."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event, select

from grammosaic.assistant.tasks import store as store_module
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.storage.workspace import ArtifactRow, EventRow, TaskRow
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_inherited_reads_keep_order_in_one_commit_and_reject_late_attempts(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task_id, parent = str(uuid4()), str(uuid4())
    with store.database.session() as session:
        session.add(TaskRow(
            id=task_id, research_id=ctx.research_id, kind="assistant",
            status="running", version=3, generation=3, payload={},
        ))
        session.commit()

    commits = []
    refs = ["result:z", "result:a", "result:f"]
    record_commit = commits.append
    event.listen(store.database.engine, "commit", record_commit)
    try:
        assert not store.record_inherited_reads(task_id, 1, parent, refs)
        assert store.record_inherited_reads(task_id, 3, parent, [])
        assert not commits
        assert store.record_inherited_reads(task_id, 3, parent, refs + refs)
        assert store.record_inherited_reads(task_id, 3, parent, refs)
        assert len(commits) == 1
    finally:
        event.remove(store.database.engine, "commit", record_commit)

    with store.database.session() as session:
        row = session.get(TaskRow, task_id)
        assert row.version == 3 and row.payload == {}
        row.status = "stopped"
        session.commit()
    assert not store.record_inherited_reads(task_id, 3, parent, refs)
    events = store.events(ctx.owner, ctx.research_id, task_id)
    assert [(e["generation"], e["kind"], e["data"]) for e in events] == [
        (3, "evidence_inherited", {"from_task": parent, "result_refs": refs})
    ]
    assert store.artifacts(ctx.owner, ctx.research_id, task_id) == {}


def test_progress_duplicates_do_not_commit_or_hide_new_states(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task_id = str(uuid4())
    with store.database.session() as session:
        session.add(TaskRow(
            id=task_id, research_id=ctx.research_id, kind="assistant",
            status="running", version=1, generation=1, payload={},
        ))
        session.commit()
    commits = []
    listener = commits.append
    event.listen(store.database.engine, "commit", listener)
    try:
        state = {"state": "accepted"}
        assert store.write(task_id, 1, "model_progress", state)
        for _ in range(75):
            assert store.write(task_id, 1, "model_progress", state)
        assert len(commits) == 1
        assert not store.write(task_id, 2, "model_progress", state)
        for code in ("network", "capacity"):
            assert store.write(task_id, 1, "model_progress", {"state": "retrying", "code": code})
        assert store.write(task_id, 1, "model_progress", state)
        assert store.write(task_id, 1, "model_started", {"name": "another"})
        assert store.write(task_id, 1, "model_progress", state)
        assert len(commits) == 6
    finally:
        event.remove(store.database.engine, "commit", listener)
    events = store.events(ctx.owner, ctx.research_id, task_id)
    kinds = [e["kind"] for e in events]
    assert kinds == ["model_progress"] * 4 + ["model_started", "model_progress"]


def test_journal_costs_include_small_writes_without_interleaving_side_questions(
    tools, monkeypatch, caplog,
):
    from grammosaic.assistant.tasks.store import observe_journal

    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    first, second = str(uuid4()), str(uuid4())
    with store.database.session() as session:
        for key in (first, second):
            session.add(TaskRow(
                id=key, research_id=ctx.research_id, kind="assistant",
                status="running", version=1, generation=1, payload={},
            ))
        session.commit()
    times = iter([0, .1, .3, .7, 1, 1.1, 2, 2.1, 2.3, 2.7, 3, 3.1, 3.3, 3.7])
    monkeypatch.setattr("grammosaic.assistant.tasks.store.monotonic", lambda: next(times))
    with caplog.at_level("INFO"), observe_journal(first, 1):
        assert store.write(first, 1, "progress", {"text": "locating"})
        assert store.write(first, 1, "progress", {"text": "locating"})
        with observe_journal(second, 1):
            assert store.write(second, 1, "progress", {"text": "private"})
        assert store.write(first, 1, "progress", {"text": "reading"})
    logs = [r for r in caplog.records if "Assistant journal" in r.getMessage()]
    assert [r.levelname for r in logs] == ["INFO", "WARNING"]
    assert f"{second} generation=1 writes=1" in logs[0].message
    assert f"{first} generation=1 writes=2" in logs[1].message
    assert "wait_seconds=0.200 hold_seconds=1.200 commit_seconds=0.800" in logs[1].message
    assert "private" not in logs[0].message


def test_reader_inherits_only_meter_and_restores_pool_after_failure():
    from grammosaic.assistant.tasks.store import _journal_timings, journal_reader, observe_journal

    unrelated = ContextVar("unrelated", default="unset")

    def failed_read():
        assert _journal_timings.get() is current
        assert unrelated.get() == "worker"
        raise RuntimeError("source unavailable")

    with ThreadPoolExecutor(max_workers=1) as pool, observe_journal("research", 1):
        pool.submit(unrelated.set, "worker").result()
        current = _journal_timings.get()
        token = unrelated.set("caller")
        try:
            with pytest.raises(RuntimeError, match="source unavailable"):
                pool.submit(journal_reader(failed_read)).result()
            assert pool.submit(_journal_timings.get).result() is None
            assert pool.submit(unrelated.get).result() == "worker"
            assert _journal_timings.get() is current
            assert unrelated.get() == "caller"
        finally:
            unrelated.reset(token)
    assert journal_reader(failed_read) is failed_read


def test_ongoing_output_advances_last_confirmation_without_repeated_commits(tools, monkeypatch):
    from datetime import UTC, datetime, timedelta

    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task_id = str(uuid4())
    with store.database.session() as session:
        session.add(TaskRow(
            id=task_id, research_id=ctx.research_id, kind="assistant",
            status="running", version=1, generation=1, payload={},
        ))
        session.commit()
    start = datetime(2026, 1, 2, tzinfo=UTC)
    current = start
    monkeypatch.setattr("grammosaic.assistant.tasks.store.utc_now_iso", lambda: current.isoformat())
    for offset in (0, 0, 2, 30, 31, 60, 61):
        current = start + timedelta(seconds=offset)
        assert store.write(task_id, 1, "model_progress", {"state": "responding"})
    times = [e["at"] for e in store.events(ctx.owner, ctx.research_id, task_id)]
    assert times == [(start + timedelta(seconds=i)).isoformat() for i in (0, 30, 60)]


def test_artifact_only_updates_task_when_literature_source_changes(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task_id = str(uuid4())
    frozen = {"input": {"synthetic_large_snapshot": "x" * 2_000_000}}
    with store.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=ctx.research_id,
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload=frozen,
            )
        )
        session.commit()

    task_updates, task_reads = [], []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("UPDATE workspace_tasks "):
            task_updates.append(statement)
        if statement.startswith("SELECT ") and "\nFROM workspace_tasks \n" in statement:
            task_reads.append(statement)

    event.listen(store.database.engine, "before_cursor_execute", capture)
    try:
        assert store.live(task_id, 1)
        assert not store.live(task_id, 2)
        assert not store.live("absent", 1)
        assert store.write(task_id, 1, "tool_started", {"name": "example"})
        assert not store.write(task_id, 2, "tool_started", {"name": "example"})
        assert task_reads
        assert all("workspace_tasks.payload" not in sql for sql in task_reads)
        task_reads.clear()
        predictive = {
            "tool": "code.artifact",
            "status": "ok",
            "result_ref": "predictive:1",
            "data": {"value": {"synthetic_large_result": "y" * 2_000_000}},
        }
        assert store.write(task_id, 1, "tool_completed", {}, artifact=predictive)
        assert task_updates == []
        assert len(task_reads) == 1 and "workspace_tasks.payload" not in task_reads[0]
        with store.database.session() as session:
            assert session.get(TaskRow, task_id).payload == frozen
            assert session.get(ArtifactRow, (task_id, "predictive:1")).payload == predictive
            assert session.scalar(select(EventRow).where(EventRow.task_id == task_id)) is not None

        literature = {
            "tool": "literature.read",
            "status": "ok",
            "result_ref": "source:1",
            "resource_versions": {"literature": "synthetic-release"},
            "data": {
                "value": {
                    "source": {"work_id": "work", "document_id": "doc", "file_sha256": "sha"},
                    "content": {"id": "section", "page": 2, "title": "Synthetic source"},
                }
            },
        }
        assert store.write(task_id, 1, "tool_completed", {}, artifact=literature)
        assert len(task_updates) == 1
        assert store.write(task_id, 1, "tool_completed", {}, artifact=literature)
        assert len(task_updates) == 1
        literature["data"]["value"]["content"]["page"] = 3
        assert store.write(task_id, 1, "tool_completed", {}, artifact=literature)
        assert len(task_updates) == 2
        with store.database.session() as session:
            sources = session.get(TaskRow, task_id).payload["partial_sources"]
            assert len(sources) == 1 and sources[0]["page"] == 3
    finally:
        event.remove(store.database.engine, "before_cursor_execute", capture)


def test_diagnostic_completion_keeps_prior_judgments_and_exact_artifact(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task_id = str(uuid4())
    with store.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=ctx.research_id,
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={"partial_sources": [{"result_ref": "keep:original"}]},
            )
        )
        session.commit()
    artifact = {
        "tool": "code.artifact",
        "status": "ok",
        "result_ref": "predictive:1",
        "data": {"value": {"status": "not_performed", "kind": "posterior"}},
    }
    assert store.write(task_id, 1, "tool_completed", {}, artifact=artifact)
    with store.database.session() as session:
        payload = session.get(TaskRow, task_id).payload
        assert payload["partial_sources"] == [{"result_ref": "keep:original"}]
        assert session.get(ArtifactRow, (task_id, "predictive:1")).payload == artifact


@pytest.mark.parametrize("change", [None, "stop", "generation"])
def test_encoding_does_not_hold_writer_lock_and_late_artifact_is_discarded(
    tools, monkeypatch, change
):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task_id = str(uuid4())
    with store.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=ctx.research_id,
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={},
            )
        )
        session.commit()
    artifact = {
        "tool": "code.artifact",
        "status": "ok",
        "result_ref": "predictive:1",
        "data": {"value": {"unicode": "语言", "values": [None, True, 1.25, "x" * 1_000_000]}},
    }
    encoding, release = Event(), Event()
    original_dumps = store_module.json.dumps

    def encode(value, *args, **kwargs):
        if value is artifact:
            encoding.set()
            assert release.wait(10), "Test did not release artifact encoding"
        return original_dumps(value, *args, **kwargs)

    monkeypatch.setattr(store_module.json, "dumps", encode)
    with ThreadPoolExecutor(max_workers=2) as pool:
        large = pool.submit(store.write, task_id, 1, "large_completed", {}, artifact=artifact)
        try:
            assert encoding.wait(10)
            # This commit must finish while the first writer is still encoding.
            small = pool.submit(store.write, task_id, 1, "small_completed", {})
            assert small.result(timeout=3)
            if change is not None:
                with store.database.session() as session:
                    row = session.get(TaskRow, task_id)
                    if change == "stop":
                        row.status = "stopped"
                    else:
                        row.generation += 1
                    session.commit()
        finally:
            release.set()
        assert large.result(timeout=10) is (change is None)

    with store.database.session() as session:
        saved = session.get(ArtifactRow, (task_id, "predictive:1"))
        events = [
            row.payload["kind"]
            for row in session.scalars(
                select(EventRow).where(EventRow.task_id == task_id).order_by(EventRow.id)
            )
        ]
        if change is None:
            assert saved.payload == artifact
            assert events == ["small_completed", "large_completed"]
        else:
            assert saved is None
            assert events == ["small_completed"]


def test_task_list_projects_public_fields_without_decoding_internal_transcript(tools):
    from grammosaic.assistant.tasks.store import StartTask, task_output

    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    research = tools.service.get(ctx.owner, ctx.research_id)
    task = store.command(
        ctx.owner, ctx.research_id, 'start',
        StartTask(operation_id=uuid4().hex, expected_version=research['version'], question='Read'),
    )
    with store.database.session() as session:
        row = session.get(TaskRow, task['id'])
        row.payload = {
            **row.payload,
            'internal_transcript': ['not for the task catalogue' * 10000],
            'memory': None,
            'background_delivery': False,
        }
        sample_payload = row.payload.copy()
        expected = task_output(row)
        session.commit()
    statements = []

    def capture(_connection, _cursor, statement, _parameters, context, _many):
        if statement.startswith('SELECT') and 'FROM workspace_tasks' in statement:
            projected = context.compiled.statement.selected_columns
            assert not any(c.shares_lineage(TaskRow.__table__.c.payload) for c in projected)
            statements.append(statement)

    event.listen(store.database.engine, 'before_cursor_execute', capture)
    try:
        listed = store.list(ctx.owner, ctx.research_id)
        assert len(listed) == 1
        assert listed[0]["id"] == expected["id"]
        assert listed[0]["question"] == expected["question"]
        assert "input" not in listed[0] and "memory" not in listed[0]
        assert "not for the task catalogue" not in str(listed)
        single = len(statements)
        assert single > 0
        with store.database.session() as session:
            for _ in range(4):
                session.add(TaskRow(
                    id=uuid4().hex, research_id=ctx.research_id, kind="assistant",
                    status=task["status"], version=1, generation=1, payload=sample_payload,
                ))
            session.commit()
        statements.clear()
        assert len(store.list(ctx.owner, ctx.research_id)) == 5
        assert len(statements) == single
    finally:
        event.remove(store.database.engine, 'before_cursor_execute', capture)
    assert store.get(ctx.owner, ctx.research_id, task["id"]) == expected


def test_task_readers_authorize_by_identity_before_loading_the_requested_object(tools):
    from grammosaic.errors import NotFoundError

    ctx = begin(tools)
    other = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task_id, ref = str(uuid4()), "result:source"
    artifact = {"tool": "variables.read", "status": "ok", "result_ref": ref, "data": {"items": []}}
    with store.database.session() as session:
        session.add(TaskRow(
            id=task_id, research_id=ctx.research_id, kind="assistant", status="running",
            version=1, generation=1, payload={"input": {"frozen": "x" * 100_000}},
        ))
        session.flush()
        session.add(ArtifactRow(task_id=task_id, ref=ref, payload=artifact))
        request_event = EventRow(task_id=task_id, generation=1, payload={
            "kind": "model_started", "at": "2026-01-01T00:00:00Z", "data": {"input": ["original"]},
        })
        session.add(request_event)
        session.flush()
        event_id = request_event.id
        session.commit()

    queries = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("SELECT ") and "workspace_tasks" in statement:
            queries.append(statement)

    def readers(owner, research):
        return [
            lambda: store.model_request(owner, research, task_id, event_id),
            lambda: store.events(owner, research, task_id),
            lambda: store.artifacts(owner, research, task_id),
            lambda: store.artifact(owner, research, task_id, ref),
        ]

    event.listen(store.database.engine, "before_cursor_execute", capture)
    try:
        archived, events, all_items, item = (read() for read in readers(ctx.owner, ctx.research_id))
        assert archived == {"input": ["original"]}
        assert [e["id"] for e in events] == [event_id]
        assert all_items == {ref: artifact} and item == artifact
        for owner, research in [("bob", ctx.research_id), (ctx.owner, other.research_id)]:
            for read in readers(owner, research):
                with pytest.raises(NotFoundError):
                    read()
        projections = [query.split("\nFROM ", 1)[0] for query in queries]
        assert projections
        assert all("workspace_tasks.payload" not in projection for projection in projections)
    finally:
        event.remove(store.database.engine, "before_cursor_execute", capture)


def test_source_reads_do_not_query_research_state(tools):
    from grammosaic.storage.workspace import ResearchRecord

    ctx = begin(tools)
    db = tools.service.database
    with db.session() as session:
        record = session.get(ResearchRecord, ctx.research_id)
        record.payload = {**record.payload, "question": "Updated question"}
        session.commit()

    statements = []

    def capture(_connection, _cursor, statement, *_):
        statements.append(statement)

    event.listen(db.engine, "before_cursor_execute", capture)
    try:
        arguments = {"ids": ["grambank:GB059"]}
        first = tools.call(ctx, "variables.read", arguments)
        assert first.status == "ok"
        assert tools.call(ctx, "variables.read", arguments) == first
        assert all("workspace_researches" not in statement for statement in statements)
    finally:
        event.remove(db.engine, "before_cursor_execute", capture)

    assert tools.read_current(ctx)["question"] == "Updated question"
    ctx.cancel()
    stopped = tools.call(ctx, "variables.read", arguments)
    assert stopped.status == "error" and stopped.error.code == "cancelled"
