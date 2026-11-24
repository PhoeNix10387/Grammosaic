"""Source-row cancellation checks never load saved measurement bindings."""

from types import SimpleNamespace as NS

from sqlalchemy import event, update

from grammosaic.app.storage import PreparationRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def test_cancellation_reads_only_state_and_observes_changes(clients, monkeypatch):
    client, _, config = clients
    research = client.post("/api/researches", json=op()).json()
    owner = client.get("/api/auth/me").json()["id"]
    service = client.app.state.preparations
    identity = "cancellation-projection"
    with service.database.session() as session:
        session.add(
            PreparationRow(
                id=identity,
                research_id=research["id"],
                owner_id=owner,
                status="queued",
                generation=1,
                payload={
                    "input": {
                        "catalog_context_id": "catalog",
                        "variables": ["grambank:Y"],
                        "response_variable_id": "grambank:Y",
                        "society_collection_id": None,
                        "execution_input": {},
                    }
                },
                binding={
                    "catalog": "catalog",
                    "large_saved_values": "x" * 1000000,
                    "measurements": {},
                    "interpretations": {},
                },
            )
        )
        session.commit()
    monkeypatch.setattr(
        "grammosaic.data.samples.catalog_context_store.CatalogContextReader",
        lambda *args, **kwargs: NS(directory=config.runtime_root / "catalog"),
    )
    callbacks = []

    def capture_callback(*args, stop_requested, **kwargs):
        callbacks.append(stop_requested)
        raise InterruptedError("Test stops before source reads")

    monkeypatch.setattr(
        "grammosaic.data.samples.foundation_preparation.prepare_foundation_wide", capture_callback
    )
    monkeypatch.setattr(service, "_phase", lambda *args, **kwargs: True)
    monkeypatch.setattr("grammosaic.research.delegations.feedback", lambda *args: None)
    with service.database.session() as session:
        session.execute(
            update(PreparationRow).where(PreparationRow.id == identity).values(status="running")
        )
        session.commit()
    service._execute(identity, 1, NS())
    stop_requested = callbacks[0]
    statements = []

    def capture_sql(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(service.database.engine, "before_cursor_execute", capture_sql)
    try:
        assert not stop_requested()
    finally:
        event.remove(service.database.engine, "before_cursor_execute", capture_sql)
    assert len(statements) == 1
    assert "binding" not in statements[0] and "payload" not in statements[0]
    for changes in ({"status": "stopped"}, {"status": "running", "generation": 2}):
        with service.database.session() as session:
            session.execute(
                update(PreparationRow).where(PreparationRow.id == identity).values(**changes)
            )
            session.commit()
        assert stop_requested()
    with service.database.session() as session:
        session.delete(session.get(PreparationRow, identity))
        session.commit()
    assert stop_requested()
