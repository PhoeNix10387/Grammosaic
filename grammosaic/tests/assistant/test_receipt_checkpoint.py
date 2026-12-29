"""Exercise the stepped CLI through the real worker, replacing only the transport."""

# ruff: noqa: F401,F811
import json

import pytest
from sqlalchemy import event, select, text

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, TaskCommand
from grammosaic.assistant.tasks.surrogate_threads import ResearchThreadBinding
from grammosaic.platform.codex_cli import ContinuousCodexClient
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.knowledge import personal
from grammosaic.storage.workspace import EventRow, KnowledgeUseRow, TaskThreadRow
from tests.fixtures.assistant.actions import action_lab, clients, start, task
from tests.fixtures.workspace import op

USAGE = {"input_tokens": 51, "cached_input_tokens": 12, "output_tokens": 7}


class Step(ContinuousCodexClient):
    def __init__(self):
        super().__init__()
        self.executable = "unused"
        self.session.step = self.step
        self.session.receipt = {"codex_thread_id": "cli", "codex_thread_usage": USAGE}

    async def step(self, *args, **kwargs):
        return {
            "text": "",
            "calls": [{"name": "finish", "arguments": json.dumps(
                {"disposition": "answer", "text": "The sample is empty."}
            )}],
        }, self.session.receipt


def run(lab, row, client):
    lab.runtime.client_factory = lambda: client
    lab.runtime._execute(lab.owner, lab.research["id"], row)
    with lab.runtime.store.database.session() as session:
        return session.scalars(
            select(EventRow.payload).filter_by(task_id=row["id"], generation=row["generation"])
            .where(EventRow.payload["kind"].as_string().in_(
                ("model_completed", "model_failed", "late_model_completed", "late_model_failed")
            ))
        ).all()


@pytest.mark.parametrize("compacted", [False, True])
def test_one_commit_publishes_receipt_catalog_and_prompt(action_lab, compacted):
    lab = action_lab
    row = start(lab)
    client = Step()
    client.session.receipt["codex_context_compacted"] = compacted
    snapshots = []

    def observe(connection):
        # Read this writer's own state immediately before each commit. A separate
        # checkpoint would expose a usable CLI cursor without the matching receipt.
        cursor = connection.execute(
            select(TaskThreadRow.thread_id, TaskThreadRow.prompt_state, TaskThreadRow.tool_catalog)
            .filter_by(task_id=row["id"])
        ).first()
        received = connection.scalar(
            select(EventRow.id).filter_by(task_id=row["id"])
            .where(EventRow.payload["kind"].as_string() == "model_completed")
        )
        if received or (cursor and cursor.thread_id):
            snapshots.append((received, cursor))

    engine = lab.runtime.store.database.engine
    event.listen(engine, "commit", observe)
    try:
        receipt, = run(lab, row, client)
    finally:
        event.remove(engine, "commit", observe)
    assert receipt["data"]["metrics"]["codex_thread_usage"] == USAGE
    assert task(lab, row["id"])["status"] == "succeeded"
    assert snapshots
    for received, cursor in snapshots:
        assert received and cursor.thread_id == "cli"
        assert cursor.prompt_state["frame"]
        if compacted:
            assert cursor.prompt_state["compacted"]
            assert "seen_refs" not in cursor.prompt_state
            assert cursor.tool_catalog == {}
        else:
            assert "finish" in cursor.tool_catalog["available"]


@pytest.mark.parametrize("fault", ["timeout", "invalid_reply", "projection", "checkpoint"])
def test_sent_step_failure_invalidates_previous_cli_projection(action_lab, fault):
    lab = action_lab
    first = start(lab)
    run(lab, first, Step())
    row = start(lab, "Can you explain why?", parent_id=first["id"])
    database = lab.runtime.store.database

    class Fault(Step):
        calls = 0

        def save_prompt_state(self, state):
            super().save_prompt_state(state)
            if fault == "projection":
                raise RuntimeError("projection failed")

        async def step(self, *args, **kwargs):
            self.calls += 1
            assert self.thread_id == "cli" and self.tool_catalog["available"]
            if fault == "timeout":
                raise TimeoutError
            if fault == "invalid_reply":
                self.session.receipt["codex_context_compacted"] = True
                return {"text": "missing required calls"}, self.session.receipt
            if fault == "projection":
                return await super().step(*args, **kwargs)
            # Simulate a cursor table that no longer accepts updates. The
            # journal and the ability to retire the old cursor are available.
            with database.session() as session:
                session.execute(text("""
                    CREATE TRIGGER refuse_checkpoint
                    BEFORE UPDATE ON workspace_task_threads
                    BEGIN SELECT RAISE(ABORT, 'checkpoint refused'); END
                """))
                session.commit()
            return await super().step(*args, **kwargs)

    client = Fault()
    receipt, = run(lab, row, client)
    assert client.calls == 1
    assert task(lab, row["id"])["status"] == "failed"
    assert receipt["data"]["metrics"]["codex_thread_usage"] == USAGE
    if fault in {"projection", "checkpoint"}:
        assert receipt["kind"] == "model_completed"
        assert receipt["data"]["response"]["output"][0]["name"] == "finish"
    else:
        assert receipt["kind"] == "model_failed"
        assert receipt["data"]["code"] == (
            "provider_timeout" if fault == "timeout" else "provider_error"
        )
    with database.session() as session:
        cursor = session.get(TaskThreadRow, row["id"])
        if cursor and cursor.thread_id and not cursor.consumed:
            assert not cursor.tool_catalog
            assert cursor.prompt_state["compacted"]
            assert "seen_refs" not in cursor.prompt_state


@pytest.mark.parametrize("change", ["revoke", "replace", "stop"])
def test_late_reply_cannot_republish_a_retired_cursor(action_lab, change, tmp_path):
    lab = action_lab
    store = lab.runtime.store
    study = lab.research["id"]
    row = start(lab)
    successor = {}

    class Retired(Step):
        async def step(self, *args, **kwargs):
            # Run the user transaction after dispatch, before the provider replies.
            if change == "revoke":
                with store.database.session() as session:
                    session.add(KnowledgeUseRow(
                        research_id=study, task_id=row["id"], generation=row["generation"],
                        edition_id="note",
                    ))
                    session.flush()
                    personal.remove(session, "note", utc_now_iso())
                    session.commit()
                return await super().step(*args, **kwargs)
            if change == "replace":
                message = store.summaries(lab.owner, study)[0].editable_message
                new, _ = replace_message(store, lab.owner, study, ReplaceUserMessage(
                    **op(event_id=message.event_id, text="Use a different sample.")
                ))
            else:
                new = task(lab, row["id"])
                for action in ("stop", "continue"):
                    new = store.command(
                        lab.owner, study, action,
                        TaskCommand(**op(expected_version=new["version"])), row["id"],
                    )
            successor.update(new)
            key = new["id"], new["generation"]
            assert store.write(*key, "progress", {}, status="running")
            next_thread = ResearchThreadBinding(
                store.database, lab.owner, study, *key, cwd=tmp_path,
            )
            assert next_thread.claim() is None
            next_thread.save("replacement", prompt_state={"new": True}, tool_catalog={})
            return await super().step(*args, **kwargs)

    receipt, = run(lab, row, Retired())
    assert receipt["kind"] == "late_model_completed"
    data = receipt["data"]
    assert data["discarded"] and data["metrics"]["codex_thread_usage"] == USAGE
    if change != "stop":
        assert "response" not in data
    with store.database.session() as session:
        if change == "revoke":
            assert session.get(TaskThreadRow, row["id"]) is None
        else:
            cursor = session.get(TaskThreadRow, successor["id"])
            assert cursor.generation == successor["generation"]
            assert cursor.thread_id == "replacement"
            assert cursor.prompt_state == {"new": True}
            assert cursor.tool_catalog == {}
            assert task(lab, successor["id"])["status"] == "running"


@pytest.mark.parametrize("attachment", ["page", "document"])
def test_failed_turn_with_unconfirmed_visual_evidence_retires_the_cursor(
    action_lab, monkeypatch, attachment
):
    from grammosaic.assistant.tasks.page_delivery import PageDelivery

    lab = action_lab
    first = start(lab)
    run(lab, first, Step())
    row = start(lab, "Check the authorized page.", parent_id=first["id"])

    def loader(self, used):
        def dispatch():
            if attachment == "page":
                self.attached["reading"] = {"upload:a": 1}
            else:
                self.documents["upload:a"] = 1
        return dispatch

    class Failed(Step):
        async def step(self, *args, **kwargs):
            assert self.thread_id == "cli"
            kwargs["image_inputs"]()
            raise TimeoutError

    monkeypatch.setattr(PageDelivery, "loader", loader)
    failure, = run(lab, row, Failed())
    assert failure["kind"] == "model_failed"
    assert failure["data"]["code"] == "provider_timeout"
    assert failure["data"]["metrics"]["codex_thread_usage"] == USAGE
    with lab.runtime.store.database.session() as session:
        cursor = session.get(TaskThreadRow, row["id"])
        assert not cursor or (not cursor.thread_id and not cursor.prompt_state)
