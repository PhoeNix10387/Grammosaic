"""Native data, authentic application services and an isolated queue for user journeys."""

from types import SimpleNamespace

import pytest

from tests.fixtures.workspace import create, study_clients


@pytest.fixture
def journey(code_foundation, monkeypatch, tmp_path):
    assets, variables = code_foundation
    # An invented source release cannot use the developer's installed variable index.
    for a, b, config in study_clients(
        tmp_path, research_data_root=assets.root, variable_search_root=None
    ):
        submitted = []
        app = a.app
        monkeypatch.setattr(
            app.state.assistant, "submit", lambda *args, queue=submitted: queue.append(args)
        )
        study = create(a)
        yield SimpleNamespace(
            a=a,
            b=b,
            config=config,
            assets=assets,
            variables=variables,
            service=app.state.research,
            owner=a.get("/api/auth/me").json()["id"],
            research=study,
            root=f"/api/researches/{study['id']}",
            queued=submitted,
        )
        app.state.assistant.close()
        app.state.assets.close()
