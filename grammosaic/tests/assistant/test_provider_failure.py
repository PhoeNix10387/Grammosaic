"""An ordinary first message exposes provider access failures without losing its request."""

from uuid import uuid4

import pytest

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.platform.model_requests import ModelResponseError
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
