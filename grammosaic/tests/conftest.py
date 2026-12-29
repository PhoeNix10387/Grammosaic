import pytest


@pytest.fixture
def recovery_root(tmp_path_factory):
    """Each restore needs an empty destination outside the source research store."""
    from grammosaic.platform.directories import remove_directory

    root = tmp_path_factory.mktemp("recovery")
    try:
        yield root
    finally:
        remove_directory(root)


@pytest.fixture(scope="session")
def public_data_root():
    """Use the same public snapshot as the app, including an external installation."""
    from grammosaic.config import ResourceConfig

    return ResourceConfig(_env_file=None).research_data_root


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
    monkeypatch.setattr("grammosaic.policy.MULTI_AGENT_ENABLED", True)
