import pytest


@pytest.fixture
def archived_multi_agent(monkeypatch):
    """Exercise historical role contracts explicitly; production uses the main assistant."""
    monkeypatch.setattr("grammosaic.assistant.MULTI_AGENT_ENABLED", True)
