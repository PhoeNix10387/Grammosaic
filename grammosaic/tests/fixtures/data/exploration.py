"""Native release with duplicate observations, shared identity and ambiguous matches."""

import pytest

from tests.fixtures.data.code_foundation import make_sources


@pytest.fixture
def exploration(tmp_path):
    return make_sources(tmp_path, ambiguous=True)


def with_pairs(monkeypatch, assets, language, societies):
    """Hold the pair decision fixed when varying scope and contribution."""
    installed = assets.connections.decisions
    calls = []

    def decide(source, collection):
        calls.append((source, collection))
        saved = installed(source, collection)
        return {
            **saved,
            "matches": [
                {**m, "state": "matched", "language_object_id": language}
                if m["society_object_id"] in societies
                else m
                for m in saved["matches"]
            ],
        }

    monkeypatch.setattr(assets.connections, "decisions", decide)
    return calls
