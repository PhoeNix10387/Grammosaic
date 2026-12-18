"""Startup interrupts persisted work without replaying external computation."""

from fastapi.testclient import TestClient

from grammosaic.app.http import create_app
from grammosaic.app.storage import CodeRunRow, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_actual_lifespan_recovers_saved_work_and_closes_workers(clients, monkeypatch):
    client, _, config = clients
    research = create(client)["id"]
    database = client.app.state.database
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
                    id="saved-code",
                    research_id=research,
                    operation_id="saved-code",
                    payload={"status": "running"},
                ),
            ]
        )
        session.commit()
    app = create_app(config)
    warmed = []
    monkeypatch.setattr(app.state.assets, "warmup", lambda: warmed.append(True))
    with TestClient(app) as started:
        assert started.get("/openapi.json").status_code == 200
        with database.session() as session:
            assert session.get(TaskRow, "saved-task").status == "interrupted"
            assert session.get(TaskRow, "saved-task").generation == 2
            assert session.get(CodeRunRow, "saved-code").payload["status"] == "stopped"
        assert not app.state.assistant.active
        assert warmed == [True]
    assert app.state.assistant.closing
    assert app.state.assistant.turns.closed
    assert app.state.assistant.warmup_pool._shutdown
    assert app.state.assets._pool._shutdown
    assert app.state.research.numerical_executor.long.closed
    assert app.state.research.numerical_executor.short.closed
