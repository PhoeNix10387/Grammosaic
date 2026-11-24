"""Owned reads preserve domain availability and full-language pagination semantics."""

from copy import deepcopy

import pytest

from grammosaic.app.storage import PreparationRow
from grammosaic.data.samples.value_availability import review_value_availability
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.modeling.additive import fixture, rebind, slim
from tests.fixtures.modeling.classification_topology import example as topology_example
from tests.fixtures.workspace import clients as clients  # noqa: F401


def test_old_saved_availability_has_original_identity_and_subset(frozen):
    f = frozen
    for ids in (None, [], ["dplace:X"]):
        body = {**f.ref, "query": {"variable_ids": ids}}
        response = f.a.post(f.base + "/availability", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["value"] == review_value_availability(
            f.reader, body["query"]
        ).model_dump(mode="json")
    assert f.b.post(f.base + "/availability", json=body).status_code == 404
    assert (
        f.a.post(f.base + "/availability", json={**body, "expected_generation": 99}).status_code
        == 409
    )
    assert (
        f.a.post(
            f.base + "/availability", json={**body, "source_preparation_id": "wrong"}
        ).status_code
        == 409
    )


def test_wide_endpoints_and_stop_during_read(frozen, monkeypatch):
    f = frozen
    source, catalog, _, _ = fixture()
    reader = slim(source, catalog)
    # Domain construction is covered by M; this exercises shared dispatch/permission/commit checks.
    monkeypatch.setattr(f.service, "_open", lambda *args: reader)
    for path, extra, expected in (
        ("schema", {}, reader.schema()),
        (
            "summary",
            {"query": {"variable_ids": []}},
            reader.summary({"variable_ids": []}).model_dump(mode="json"),
        ),
        (
            "page",
            {"query": {"variable_ids": []}, "limit": 1},
            reader.page({"variable_ids": []}, limit=1).model_dump(mode="json"),
        ),
    ):
        response = f.a.post(f.base + "/wide/" + path, json={**f.ref, **extra})
        assert response.status_code == 200, response.text
        assert response.json()["value"] == expected
    specification = rebind(fixture()[2], reader).model_dump(mode="json")
    response = f.a.post(f.base + "/wide/summary", json={**f.ref, "specification": specification})
    assert response.status_code == 200, response.text
    assert response.json()["value"]["sample_languages"] == 8
    assert response.json()["value"]["sample_pairs"] == 16
    response = f.a.post(f.base + "/wide/export", json={**f.ref, "query": {"variable_ids": []}})
    assert response.status_code == 200
    assert response.text == reader.export_csv({"variable_ids": []})
    original = reader.availability

    def stopped(query=None):
        value = original(query)
        with f.a.app.state.database.session() as session:
            row = session.get(PreparationRow, f.payload["id"])
            row.status = "stopped"
            row.payload = {**deepcopy(row.payload), "status": "stopped"}
            session.commit()
        return value

    monkeypatch.setattr(reader, "availability", stopped)
    response = f.a.post(f.base + "/wide/page", json=f.ref)
    assert response.status_code == 409


def test_new_preparation_saves_only_single_table(frozen, monkeypatch):
    monkeypatch.setattr(frozen.a.app.state.assistant, "submit", lambda *args: None)
    from types import SimpleNamespace

    from grammosaic.app.research import initial_analysis
    from grammosaic.data.samples import analysis_wide_reader

    f = frozen
    service = f.service.preparations
    source, catalog, _, _ = fixture()
    compact = slim(source, catalog)
    monkeypatch.setattr(
        "grammosaic.data.samples.foundation_preparation.prepare_foundation_wide",
        lambda *a, **kw: (compact.header, compact.table, f.catalog),
    )
    monkeypatch.setattr(analysis_wide_reader.AnalysisWideReader, "open", lambda *a, **kw: compact)
    monkeypatch.setattr(initial_analysis, "resume", lambda *a: None)
    from grammosaic.data.samples import catalog_context_store

    monkeypatch.setattr(catalog_context_store, "CatalogContextReader", lambda *a, **kw: f.catalog)
    with service.database.session() as session:
        row = session.get(PreparationRow, f.payload["id"])
        row.status = "queued"
        row.payload = {**row.payload, "status": "queued"}
        row.binding = {
            **row.binding,
            "measurements": {
                k: v.model_dump(mode="json") for k, v in f.reader.header.measurements.items()
            },
            "interpretations": {
                k: [v.model_dump(mode="json") for v in values]
                for k, values in f.reader.header.interpretations.items()
            },
        }
        session.commit()
    service._execute(f.payload["id"], 1, SimpleNamespace())
    result = service.get(f.owner, f.research["id"], f.payload["id"])
    assert result["status"] == "ready", result
    assert result["ordinary_version"] == "analysis-wide-preparation-v1"
    assert result["source_preparation_id"] == compact.header.id
    assert result["preparation_id"] == compact.header.id
    from sqlalchemy import select

    from grammosaic.app.storage import TaskRow

    with service.database.session() as session:
        row = session.get(PreparationRow, f.payload["id"])
        assert not row.binding.get("delegation_id")
        # Rebuilding a saved table has no request to explain; only an actual
        # preparation/research delegation schedules an assistant continuation.
        assert not list(session.scalars(select(TaskRow)))
    root = f.config.runtime_root / "preparations" / f.payload["id"]
    assert sorted(p.name for p in root.iterdir()) == ["ordinary"]
    assert sorted(p.name for p in (root / "ordinary").iterdir()) == [
        "manifest.json",
        "preparation.json",
        "wide.csv",
    ]


def test_classification_owned_route(frozen, tmp_path, monkeypatch):
    from grammosaic.data.samples.classification_topology import read_classification_topology

    f = frozen
    reader, root, _ = topology_example.__wrapped__(tmp_path / "topology")
    monkeypatch.setattr(f.service, "_open", lambda *args: reader)
    monkeypatch.setattr(
        f.service.preparations,
        "config",
        f.service.preparations.config.model_copy(update={"data_root": root}),
    )
    body = {**f.ref, "language_ids": ["a"]}
    response = f.a.post(f.base + "/wide/classification", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["value"] == read_classification_topology(
        reader, language_ids=["a"], data_root=root
    ).model_dump(mode="json")
    assert f.b.post(f.base + "/wide/classification", json=body).status_code == 404
    assert (
        f.a.post(
            f.base + "/wide/classification", json={**body, "expected_generation": 99}
        ).status_code
        == 409
    )
    assert (
        f.a.post(
            f.base + "/wide/classification", json={**body, "language_ids": ["nonexistent"]}
        ).status_code
        == 422
    )


def test_overview_opens_once_and_shares_availability(frozen, monkeypatch):
    from grammosaic.app.preparations import wide
    from grammosaic.modeling.methods.additive_support import summarize_wide

    f = frozen
    source, catalog, _, _ = fixture()
    reader = slim(source, catalog)
    query = {"variable_ids": list(reader._variables)}
    specification = rebind(fixture()[2], reader).model_dump(mode="json")
    expected_rows = reader.page(query, limit=500).rows
    expected_summary = summarize_wide(reader, query, specification=specification)
    opens, reviews = [], []
    original = wide.review_value_availability

    def opened(*args):
        opens.append(args)
        return reader

    def reviewed(*args):
        reviews.append(args)
        return original(*args)

    monkeypatch.setattr(f.service, "_open", opened)
    monkeypatch.setattr(wide, "review_value_availability", reviewed)
    monkeypatch.setattr(reader, "availability", lambda *a: pytest.fail("Availability recomputed"))
    body = {**f.ref, "query": query, "specification": specification}
    response = f.a.post(f.base + "/wide/overview", json=body)
    assert response.status_code == 200, response.text
    value = response.json()["value"]
    assert value["rows"] == expected_rows
    assert value["summary"] == expected_summary.model_dump(mode="json")
    assert len(opens) == len(reviews) == 1
    assert f.b.post(f.base + "/wide/overview", json=body).status_code == 404
    assert (
        f.a.post(f.base + "/wide/overview", json={**body, "expected_generation": 99}).status_code
        == 409
    )

    def stopped(*args):
        value = original(*args)
        with f.a.app.state.database.session() as session:
            row = session.get(PreparationRow, f.payload["id"])
            row.status = "stopped"
            row.payload = {**deepcopy(row.payload), "status": "stopped"}
            session.commit()
        return value

    monkeypatch.setattr(wide, "review_value_availability", stopped)
    assert f.a.post(f.base + "/wide/overview", json=body).status_code == 409
