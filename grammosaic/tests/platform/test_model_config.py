import pytest

from grammosaic.config import ResourceConfig


@pytest.fixture
def provider_environment(monkeypatch):
    for name in (
        "GRAMMOSAIC_MODEL_PROVIDER",
        "GRAMMOSAIC_DEEPSEEK_MODEL",
        "GRAMMOSAIC_DEEPSEEK_BASE_URL",
        "GRAMMOSAIC_DEEPSEEK_NATIVE_WEB",
        "GRAMMOSAIC_PARATERA_MODEL",
        "GRAMMOSAIC_PARATERA_BASE_URL",
        "GRAMMOSAIC_ASSISTANT_REASONING_EFFORT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek-test-key")
    monkeypatch.setenv("PARATERA_API_KEY", "paratera-test-key")


def test_default_model_connection_uses_paratera(provider_environment):
    config = ResourceConfig(_env_file=None)

    assert config.model_provider == "paratera"
    assert config.model_api_key.get_secret_value() == "paratera-test-key"
    assert config.model_name == "DeepSeek-V4.1-Flash"
    assert config.model_base_url == "https://llmapi.paratera.com/v1"
    assert config.assistant_reasoning_effort == "high"
    assert not config.model_native_web


def test_explicit_deepseek_connection_uses_its_own_settings(provider_environment, monkeypatch):
    monkeypatch.setenv("GRAMMOSAIC_MODEL_PROVIDER", "deepseek")
    config = ResourceConfig(_env_file=None)

    assert config.model_provider == "deepseek"
    assert config.model_api_key.get_secret_value() == "deepseek-test-key"
    assert config.model_name == "deepseek-flash"
    assert config.model_base_url == "https://api.deepseek.com"
    assert not config.model_native_web


def test_selected_provider_does_not_fall_back_to_the_other_key(provider_environment, monkeypatch):
    monkeypatch.delenv("PARATERA_API_KEY")
    config = ResourceConfig(_env_file=None)

    assert config.model_provider == "paratera"
    assert config.model_api_key is None
    assert config.model_base_url == "https://llmapi.paratera.com/v1"
    assert config.deepseek_api_key.get_secret_value() == "deepseek-test-key"
