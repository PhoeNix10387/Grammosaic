import pytest


@pytest.fixture(autouse=True)
def offline_cli(monkeypatch):
    """Ordinary tests must not submit model requests using the host's CLI login."""
    from grammosaic.platform.codex_cli import CodexClient

    monkeypatch.setenv("GRAMMOSAIC_ENVIRONMENT", "test")
    initialize = CodexClient.__init__

    def disconnected(self, **kwargs):
        initialize(self, **kwargs)
        self.executable = None
        self.available = False

    monkeypatch.setattr(CodexClient, "__init__", disconnected)


@pytest.fixture
def archived_multi_agent(monkeypatch):
    """Exercise historical role contracts explicitly; production uses the main assistant."""
    monkeypatch.setattr("grammosaic.assistant.MULTI_AGENT_ENABLED", True)
