"""Current preparation binds source collections before queueing; no preparation executes."""

from types import SimpleNamespace as NS

import pytest

from grammosaic.app.preparations.contracts import PrepareCurrentSelection
from grammosaic.app.storage import ResearchRecord
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


@pytest.mark.parametrize(
    "native_collection", ["EA", "dplace-dataset-binford", "dplace-dataset-ccmc"]
)
@pytest.mark.parametrize("explicit_collection", [False, True])
def test_unique_collection_is_bound_and_retry_reuses_job(
    clients, monkeypatch, native_collection, explicit_collection
):
    collection = native_collection if explicit_collection else None
    a, _, _ = clients
    research = a.post("/api/researches", json=op()).json()
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships.preparations
    monkeypatch.setattr(
        service.research.evidence,
        "cards",
        {v: {"sha256": "test"} for v in ("grambank:Y", "dplace:X", "grambank:Z")},
    )
    with service.database.session() as session:
        row = session.get(ResearchRecord, research["id"])
        from tests.fixtures.measurements import source_materials

        source_materials(session, row, ["grambank:Y", "dplace:X", "grambank:Z"], y_id="grambank:Y")
        session.commit()
    from tests.fixtures.measurements import preparation_foundation

    preparation_foundation(service, monkeypatch, collection=native_collection)
    queued = []
    monkeypatch.setattr(service, "dispatch", queued.append)
    command = PrepareCurrentSelection(
        **op(
            variables=["grambank:Y", "dplace:X"],
            response_variable_id="grambank:Y",
            society_collection_id=collection,
        )
    )
    result = service.create(owner, research["id"], command)
    assert result["input"]["society_collection_id"] == native_collection
    assert result["input"]["request_intent"]["society_collection_id"] == collection
    assert service.create(owner, research["id"], command) == result
    assert len(queued) == 1
    mixed = PrepareCurrentSelection(
        **op(variables=["grambank:Y", "grambank:Z", "dplace:X"], response_variable_id="grambank:Y")
    )
    mixed_result = service.create(owner, research["id"], mixed)
    assert mixed_result["input"]["society_collection_id"] == native_collection
    language = PrepareCurrentSelection(
        **op(variables=["grambank:Y", "grambank:Z"], response_variable_id="grambank:Y")
    )
    language_result = service.create(owner, research["id"], language)
    assert language_result["input"]["society_collection_id"] is None


def test_collection_directory_uses_current_profiles_and_original_names(tmp_path):
    import json
    import sqlite3

    from grammosaic.data.samples.preparation_selection import installed_collections

    path = tmp_path / "reads.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript(
            "CREATE TABLE matching_profiles(source,collection_id); CREATE TABLE variables(payload);"
        )
        db.executemany(
            "INSERT INTO matching_profiles VALUES (?,?)",
            [("grambank", "EA"), ("wals", "EA"), ("wals", "OTHER")],
        )
        db.execute(
            "INSERT INTO variables VALUES (?)",
            (
                json.dumps(
                    {
                        "database": "dplace",
                        "source_metadata": {
                            "context": {"contribution": {"ID": "EA", "Name": "Ethnographic Atlas"}}
                        },
                    }
                ),
            ),
        )
    handle = NS(connect=lambda: sqlite3.connect(path))
    assert installed_collections(handle, "grambank") == [{"id": "EA", "name": "Ethnographic Atlas"}]
    assert installed_collections(handle) == [
        {"id": "EA", "name": "Ethnographic Atlas"},
        {"id": "OTHER", "name": "OTHER"},
    ]


@pytest.mark.parametrize("spatial", [False, True])
def test_y_only_preparation_needs_social_assets_only_for_spatial(clients, monkeypatch, spatial):
    a, _, _ = clients
    research = a.post("/api/researches", json=op()).json()
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.preparations
    monkeypatch.setattr(service.research.evidence, "cards", {"grambank:Y": {"sha256": "test"}})
    with service.database.session() as session:
        from tests.fixtures.measurements import source_materials

        source_materials(
            session, session.get(ResearchRecord, research["id"]), ["grambank:Y"], y_id="grambank:Y"
        )
        session.commit()
    calls = []

    def collections(*args):
        assert spatial, "Disabled social component must not read matching profiles"
        calls.append(args)
        return [{"collection_id": "EA"}]

    from tests.fixtures.measurements import preparation_foundation

    preparation_foundation(service, monkeypatch, profiles=collections)
    monkeypatch.setattr(service, "dispatch", lambda *_: None)
    command = PrepareCurrentSelection(
        **op(
            variables=["grambank:Y"],
            response_variable_id="grambank:Y",
            society_collection_id="EA" if spatial else None,
        )
    )
    job = service.create(owner, research["id"], command)
    assert job["input"]["variables"] == ["grambank:Y"]
    assert job["input"]["society_collection_id"] == ("EA" if spatial else None)
    assert len(calls) == int(spatial)
