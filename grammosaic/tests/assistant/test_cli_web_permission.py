"""Study edits, task grants and the actual CLI turn configuration."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import TaskCommand
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.codex_cli import ContinuousCodexClient
from grammosaic.platform.codex_session import CodexSession
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, task, tools
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import edit_payload, op


def set_web(lab, enabled):
    current = lab.a.get(lab.root).json()
    result = lab.a.patch(lab.root, json={**edit_payload(current), "web_search_enabled": enabled})
    assert result.status_code == 200 and result.json()["web_search_enabled"] is enabled


@pytest.mark.parametrize("name", ["web.fetch", "web.import_data"])
def test_queued_external_tool_cannot_spend_a_revoked_grant(action_lab, name):
    lab = action_lab
    set_web(lab, True)
    row = start(lab, "Consult the original public data.")
    assert row["input"]["web_search_enabled"]
    suite, ctx = tools(lab, row)
    timing = {}
    try:
        set_web(lab, False)
        # Another editor may have since enabled web access for a new request.
        set_web(lab, True)
        with pytest.raises(ToolFailure) as denied:
            suite.execute_handler(ctx, name, {}, pytest.fail, None, timing=timing)
        assert denied.value.code == "invalid_authorization"
        assert "web_attempt" not in timing
    finally:
        suite.close()


@pytest.fixture
def cli(action_lab, monkeypatch):
    """Keep the real lease, process selection and dispatch. Stub only stdio."""
    lab = action_lab
    thread = str(uuid4())
    lab.opens, lab.sent = [], []
    lab.on_open = lab.on_send = lambda: None

    async def spawn(*args, **kwargs):
        return SimpleNamespace(
            command=args, returncode=None, communicate=lambda: asyncio.sleep(0),
            stdin=SimpleNamespace(is_closing=lambda: False),
            stdout=SimpleNamespace(at_eof=lambda: False),
        )

    async def rpc(session, method, params, *, early=None):
        if method == "initialize":
            return {}
        if method == "config/read":
            return {"config": {}}
        if method in {"thread/start", "thread/resume"}:
            mode = params["config"]["web_search"]
            assert f'web_search="{mode}"' in session.process.command
            if method == "thread/resume":
                assert params["threadId"] == thread
            lab.opens.append((method, mode))
            session.process.mode = mode
            lab.on_open()
            return {"thread": {"id": thread}}
        assert method == "turn/start"
        lab.sent.append(session.process.mode)
        action = lab.on_send() or {"text": "Done.", "calls": []}
        early.extend([
            {"method": "item/completed", "params": {
                "threadId": thread, "turnId": "t",
                "item": {"type": "agentMessage", "text": json.dumps(action)},
            }},
            {"method": "turn/completed", "params": {
                "threadId": thread, "turn": {"id": "t", "status": "completed"},
            }},
        ])
        return {"turn": {"id": "t"}}

    def factory():
        client = ContinuousCodexClient()
        client.executable = "offline"
        return client

    lab.runtime.client_factory = factory
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(CodexSession, "_rpc", rpc)
    monkeypatch.setattr(CodexSession, "_send", lambda *args: asyncio.sleep(0))
    return lab


def execute(lab, row):
    lab.runtime._execute(lab.owner, lab.research["id"], row)
    result = task(lab, row["id"])
    assert result["status"] == "succeeded", result["error"]


@pytest.mark.parametrize("reenable", [False, True])
def test_web_revocation_reopens_the_same_thread_offline_for_the_next_step(cli, reenable):
    def change():
        if len(cli.sent) == 1:
            set_web(cli, False)
            if reenable:
                set_web(cli, True)
            return {"text": "", "work_intent": None, "calls": [{
                "name": "tools", "arguments": json.dumps({"names": ["research.history"]}),
            }]}

    cli.on_send = change
    execute(cli, start(cli))
    assert cli.opens == [("thread/start", "live"), ("thread/resume", "disabled")]
    assert cli.sent == ["live", "disabled"]


def test_web_revoked_while_starting_cli_dispatches_only_once_offline(cli):
    def revoke():
        if len(cli.opens) == 1:
            set_web(cli, False)

    cli.on_open = revoke
    execute(cli, start(cli))
    assert cli.opens == [("thread/start", "live"), ("thread/start", "disabled")]
    assert cli.sent == ["disabled"]


def test_revocation_survives_restart_even_when_search_is_back_on(cli):
    row = start(cli)
    set_web(cli, False)
    set_web(cli, True)
    cli.runtime.close()
    cli.runtime = AssistantRuntime(cli.service, cli.config, cli.runtime.client_factory)
    restored = task(cli, row["id"])
    assert restored["input"]["web_search_enabled"]
    execute(cli, restored)
    assert cli.sent == ["disabled"]


@pytest.mark.parametrize("path", ["queued", "continue", "automatic"])
def test_enabling_search_does_not_enlarge_an_existing_request(cli, path):
    set_web(cli, False)
    row = start(cli)
    set_web(cli, True)
    store = cli.runtime.store
    if path == "continue":
        for command in ("stop", "continue"):
            row = store.command(
                cli.owner, row["research_id"], command,
                TaskCommand(**op(expected_version=row["version"])), row["id"],
            )
    if path == "automatic":
        with store.database.session() as session:
            source = session.get(TaskRow, row["id"])
            source.status = "succeeded"
            child = cli.actions._continue(
                session, cli.service.owned(session, cli.owner, row["research_id"]),
                source, cli.owner, "Report the calculation.", resources=source.payload["resources"],
                continuation_reason="background_work",
            )
            session.commit()
        row = task(cli, child)
        assert row["input"]["web_search_enabled"]
    execute(cli, row)
    assert cli.sent == ["disabled"]
    execute(cli, start(cli, "A fresh request."))
    assert cli.sent == ["disabled", "live"]
