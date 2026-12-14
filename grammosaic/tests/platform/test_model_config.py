import pytest

from grammosaic.app.http import create_app
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.config import ResourceConfig
from grammosaic.platform.codex_cli import MODEL, REASONING_EFFORT, ContinuousCodexClient


def test_installed_api_credentials_do_not_change_the_default_workbench_model(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAMMOSAIC_ASSISTANT_REASONING_EFFORT", "none")
    monkeypatch.setenv("GRAMMOSAIC_MODEL_PROVIDER", "paratera")
    monkeypatch.setenv("PARATERA_API_KEY", "test-paratera-secret")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-web-secret")
    monkeypatch.delenv("GRAMMOSAIC_WEB_PROVIDER", raising=False)
    config = ResourceConfig(_env_file=None, environment="test", runtime_root=tmp_path)
    app = create_app(config)
    try:
        assert app.state.assistant.client_factory is ContinuousCodexClient
        assert (MODEL, REASONING_EFFORT) == ("gpt-6.3-astra", "high")
        assert "assistant_reasoning_effort" not in config.model_dump()
        assert config.web_provider == "codex"
        assert "deepseek_api_key" not in type(config).model_fields
        serialized = config.model_dump_json()
        assert "test-web-secret" not in serialized and "test-paratera-secret" not in serialized
        assert "model_provider" not in serialized
    finally:
        app.state.assistant.close()
        app.state.assistant.store.service.upload_preparation.close()
        app.state.assistant.store.service.numerical_executor.shutdown()
        app.state.preparations.close()
        app.state.database.dispose()


@pytest.mark.parametrize(
    "provider, key, permitted, effective",
    [
        ("codex", None, True, "codex"),
        ("codex", "unused", True, "codex"),
        ("codex", "unused", False, "disabled"),
        ("disabled", "unused", True, "disabled"),
    ],
)
def test_public_retrieval_has_exactly_one_route(
    tmp_path, monkeypatch, provider, key, permitted, effective
):
    from types import SimpleNamespace

    if key:
        monkeypatch.setenv("DEEPSEEK_API_KEY", key)
    else:
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    config = ResourceConfig(
        _env_file=None,
        runtime_root=tmp_path,
        literature_root=tmp_path,
        web_provider=provider,
    )
    tools = ResearchTools(SimpleNamespace(evidence=None), config, allow_web=permitted)
    try:
        assert tools.web_provider == effective
        # Search has a single provider. Saving a known public page is a
        # distinct operation and requires the same research permission.
        assert "web.search" not in tools.tools
        assert ("web.fetch" in tools.tools) == (effective != "disabled")
        assert {"evidence.find_passages", "evidence.sources"} <= tools.tools.keys()
        assert "literature.read" in tools.tools
    finally:
        tools.close()
