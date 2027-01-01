"""Startup interrupts lost work without replaying external computation."""

from unittest.mock import Mock

from fastapi.testclient import TestClient

from grammosaic.app.http import create_app
from grammosaic.research.code import CodeRun
from grammosaic.storage.workspace import CodeRunRow, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_actual_lifespan_recovers_saved_work_and_closes_workers(clients, monkeypatch):
    client, _, config = clients
    research = create(client)["id"]
    database = client.app.state.database
    run = CodeRun(
        id="saved-code",
        research_id=research,
        operation_id="saved-code",
        status="running",
        title="Lost worker",
        language="python",
        code="print('once')",
        created_at="2026-01-01T00:00:00Z",
        queued_at="2026-01-01T00:00:01Z",
        started_at="2026-01-01T00:00:02Z",
    )
    with database.session() as session:
        session.add_all(
            [
                TaskRow(
                    id="saved-task",
                    research_id=research,
                    kind="assistant",
                    status="running",
                    version=1,
                    generation=1,
                    payload={},
                ),
                CodeRunRow(
                    id=run.id,
                    research_id=research,
                    operation_id=run.operation_id,
                    payload=run.model_dump(mode="json"),
                ),
            ]
        )
        session.commit()
    app = create_app(config)
    submit = Mock(side_effect=AssertionError("Startup must not replay a lost calculation"))
    monkeypatch.setattr(app.state.research.numerical_executor, "submit_run", submit)
    warmed = []
    monkeypatch.setattr(app.state.assets, "warmup", lambda: warmed.append(True))
    with TestClient(app) as started:
        assert started.get("/openapi.json").status_code == 200
        with database.session() as session:
            assert session.get(TaskRow, "saved-task").status == "interrupted"
            assert session.get(TaskRow, "saved-task").generation == 2
            saved = session.get(CodeRunRow, run.id).payload
            assert saved["status"] == "stopped"
            assert saved["interrupted_at"] == "running"
            assert saved["recovery_state"] == "rerun_required"
        submit.assert_not_called()
        assert not app.state.assistant.active
        assert warmed == [True]
    assert app.state.assistant.closing
    assert app.state.assistant.turns.closed
    assert app.state.assistant.warmup_pool._shutdown
    assert app.state.assets._pool._shutdown
    assert app.state.research.numerical_executor.closed
