from grammosaic.app.http import create_app
from grammosaic.config import ResourceConfig
from grammosaic.platform.codex_cli import ContinuousCodexSol, MODEL


def test_installed_api_credentials_do_not_change_the_default_workbench_model(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAMMOSAIC_MODEL_PROVIDER", "paratera")
    monkeypatch.setenv("PARATERA_API_KEY", "test-paratera-secret")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-web-secret")
    monkeypatch.delenv("GRAMMOSAIC_STANDALONE_WEB_ENABLED", raising=False)
    config = ResourceConfig(_env_file=None, environment="test", runtime_root=tmp_path)
    app = create_app(config)
    try:
        assert app.state.assistant.client_factory is ContinuousCodexSol
        assert MODEL == "gpt-6.2-sol"
        assert not config.standalone_web_enabled
        assert config.deepseek_api_key.get_secret_value() == "test-web-secret"
        serialized = config.model_dump_json()
        assert "test-web-secret" not in serialized and "test-paratera-secret" not in serialized
        assert "model_provider" not in serialized
    finally:
        app.state.assistant.close()
        app.state.assistant.store.service.upload_preparation.close()
        app.state.assistant.store.service.numerical_executor.shutdown()
        app.state.preparations.close()
        app.state.database.dispose()
