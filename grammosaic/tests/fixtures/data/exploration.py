"""Native release with duplicate observations, shared identity and ambiguous matches."""

import pytest

from tests.fixtures.data.code_foundation import make_sources


@pytest.fixture
def exploration(tmp_path):
    return make_sources(tmp_path, ambiguous=True)


def adopted_columns(clients, exploration, measurements):
    """Select columns from the miniature release through the study's material API."""
    from tests.fixtures.foundation import setup_study

    client, _, _ = clients
    service = client.app.state.research
    service.evidence = exploration[1]
    study, _, owner, materials = setup_study(client, service, measurements)
    return service, owner, study, [materials[key]["id"] for key in measurements]


def with_pairs(monkeypatch, assets, language, societies):
    """Hold the pair decision fixed when varying scope and contribution."""
    installed = assets.connections.decisions
    calls = []

    def decide(source, collection, *, object_ids=None):
        calls.append((source, collection))
        saved = installed(source, collection)
        matches = [
            {**m, "state": "matched", "language_object_id": language}
            if m["society_object_id"] in societies
            else m
            for m in saved["matches"]
        ]
        if object_ids is not None:
            # Filtering the original profile could omit a newly assigned language.
            keys = set(object_ids)
            matches = [
                m for m in matches
                if m["society_object_id"] in keys or m["language_object_id"] in keys
            ]
        return {**saved, "matches": matches}

    monkeypatch.setattr(assets.connections, "decisions", decide)
    return calls
