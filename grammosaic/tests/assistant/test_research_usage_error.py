"""The real task entry point shows the same public message for exhausted research."""

# ruff: noqa: F401,F811
from grammosaic.assistant.tasks import usage
from grammosaic.platform.deepseek import DeepSeekClient, MODEL_INPUT_LIMIT_MESSAGE
from tests.fixtures.assistant.actions import action_lab, start
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients


def test_runtime_blocks_exhausted_study_without_provider_dispatch(action_lab, monkeypatch):
    lab = action_lab
    row = start(lab, "请结合已经保存的结果解释。", references=[])
    monkeypatch.setattr(usage, "RESEARCH_TOKEN_LIMIT", 0)

    class NeverSend(DeepSeekClient):
        def __init__(self):
            super().__init__(api_key=None, model="test", base_url="https://example.invalid")

        async def respond(self, **kwargs):
            raise AssertionError("an exhausted research must never contact the provider")

    lab.runtime.client_factory = NeverSend
    lab.runtime._execute(lab.owner, lab.research["id"], row)
    result = lab.runtime.store.get(lab.owner, lab.research["id"], row["id"])
    assert result["status"] == "failed"
    assert result["error"] == MODEL_INPUT_LIMIT_MESSAGE
