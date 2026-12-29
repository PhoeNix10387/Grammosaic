"""An ordinary first message exposes provider access failures without losing its request."""

import asyncio
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.research.workbench.state import CreateResearch
from tests.fixtures.assistant.native import response
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.mark.parametrize(
    "code,explanation",
    [
        ("provider_empty_response", "助手未返回可读答复，可重试。"),
        ("provider_access_denied", "模型授权"),
        ("provider_authentication", "更新凭据"),
        ("provider_usage_limit", "额度恢复后重试"),
        ("provider_rate_limit", "稍后重试"),
        ("provider_content_refusal", "内容检查拒绝"),
        ("provider_invalid_prompt", "无法接受这次输入"),
        ("provider_timeout", "继续可能重复计入模型用量"),
        ("provider_connection", "继续可能重复计入模型用量"),
    ],
)
def test_first_message_preserves_request_and_reports_provider_remedy(
    tools, monkeypatch, code, explanation
):
    question = "Is alienability related to social hierarchy?"
    research = tools.service.command(
        "alice", "create", CreateResearch(operation_id=str(uuid4()), question=question)
    )
    runtime = AssistantRuntime(tools.service, tools.config)

    async def denied(*args):
        raise ModelResponseError("Model provider rejected request", code=code)

    monkeypatch.setattr(runtime, "_assist", denied)
    try:
        task = runtime.store.command(
            "alice",
            research["id"],
            "start",
            StartTask(
                operation_id=str(uuid4()),
                expected_version=research["version"],
                question=question,
                origin="initial_question",
            ),
        )
        runtime._execute("alice", research["id"], task)
        saved = runtime.store.get("alice", research["id"], task["id"])
        assert saved["status"] == "failed"
        assert saved["question"] == question
        assert explanation in saved["error"]
        current = tools.service.get("alice", research["id"])
        assert current["question"] == question
        assert current["delegations"] == []
    finally:
        runtime.close()


@pytest.mark.parametrize("code,flag,outcome,attempts", [
    ("provider_timeout", True, "not_sent", 2),
    ("provider_connection", True, "not_sent", 2),
    ("provider_timeout", False, "unknown", 1),
    ("provider_connection", None, "unknown", 1),
    ("provider_invalid_prompt", True, "not_sent", 1),
    ("provider_invalid_prompt", None, "rejected", 1),
    ("provider_content_refusal", None, "rejected", 1),
    ("provider_authentication", True, "not_sent", 1),
])
def test_reconnect_only_on_positive_non_dispatch_receipt(tools, code, flag, outcome, attempts):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    called = []

    class Client:
        client = None

        async def respond(self, **kwargs):
            called.append(kwargs)
            if len(called) == 1:
                metrics = {} if flag is None else {"codex_not_sent": flag}
                raise ModelResponseError(code=code, metrics=metrics)
            return response({"step": {"kind": "answer", "text": "只对照原表。"}}), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(tools.service, tools.config, Client)
    try:
        row = runtime.store.command("alice", study["id"], "start", StartTask(
            operation_id=str(uuid4()), expected_version=study["version"], question="请对照原表。",
        ))
        runtime._execute("alice", study["id"], row)
        events = runtime.store.events("alice", study["id"], row["id"])
        assert len(called) == attempts
        failures = [e["data"] for e in events if e["kind"] == "model_failed"]
        assert [item["outcome"] for item in failures] == [outcome]
        assert sum(e["kind"] == "result" for e in events) == attempts - 1
        if attempts == 2:
            assert called[0]["input"] == called[1]["input"]
            starts = [e["data"]["call_id"] for e in events if e["kind"] == "model_started"]
            assert failures[0]["call_id"] == starts[0] != starts[1]
    finally:
        runtime.close()


@pytest.mark.parametrize("stopped,expected", [(False, 2), (True, 1)])
def test_connection_recovery_stops_after_one_retry_or_user_cancellation(stopped, expected):
    cancelled = asyncio.Event()
    attempts = []

    class Disconnected:
        async def respond(self, **kwargs):
            attempts.append(kwargs)
            raise ModelResponseError(code="provider_connection", metrics={"codex_not_sent": True})

    def emit(kind, data):
        if stopped and kind == "model_failed":
            cancelled.set()
        return True

    client = LoggedClient(Disconnected(), emit, cancelled)
    with pytest.raises(ModelResponseError):
        asyncio.run(client.respond(name="research_opening", input=[]))
    assert len(attempts) == expected
