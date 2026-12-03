"""Task resource identities are read before taking the research write lock."""

import json

import pytest
from sqlalchemy import text

from grammosaic.assistant.tasks.store import StartTask
from grammosaic.errors import ConflictError
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_task_resources_read_without_write_lock_and_keep_current_identities(
    clients, tmp_path, monkeypatch
):
    client, _, _ = clients
    research = create(client)
    store = client.app.state.assistant.store
    owner = client.get("/api/auth/me").json()["id"]
    store.config = store.config.model_copy(update={"variable_search_root": tmp_path / "search"})
    pointer = store.config.variable_search_root / "current.json"
    pointer.parent.mkdir(parents=True)
    pointer.write_text(json.dumps({"manifest_sha256": "first-installed-identity"}))
    original = store.resources

    def resources():
        with store.database.session() as session:
            session.execute(text("PRAGMA busy_timeout=10"))
            session.execute(text("BEGIN IMMEDIATE"))
            session.commit()
        return original()

    monkeypatch.setattr(store, "resources", resources)
    command = StartTask(**op(expected_version=research["version"], question="检查资料"))
    first = store.command(owner, research["id"], "start", command)
    assert first["resources"]["variables"] == "first-installed-identity"
    pointer.write_text(json.dumps({"manifest_sha256": "second-installed-identity"}))
    second = store.command(
        owner,
        research["id"],
        "start",
        StartTask(**op(expected_version=research["version"], question="读取当前资料")),
    )
    assert second["resources"]["variables"] == "second-installed-identity"

    def no_reread():
        raise AssertionError("An idempotent task must retain its original resource identities")

    monkeypatch.setattr(store, "resources", no_reread)
    assert store.command(owner, research["id"], "start", command) == first
    with pytest.raises(ConflictError, match="Operation ID reused"):
        changed = command.model_copy(update={"requested_output": "report"})
        store.command(owner, research["id"], "start", changed)
