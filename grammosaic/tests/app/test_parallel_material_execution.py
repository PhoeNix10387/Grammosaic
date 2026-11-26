"""Parallel source readings retain the exact input of an already queued execution."""

from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.data.samples.frozen_review_types import FrozenBinding
from grammosaic.research.materials import exploration_query
from grammosaic.research.measurement_interpretations import exploration_readings, store_for
from grammosaic.research.objects import ResearchExplorationQuery
from tests.fixtures.measurements import preparation_foundation, source_materials
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def execution(clients, monkeypatch):
    client, _, config = clients
    study = create(client)
    root = "/api/researches/" + study["id"]
    service = client.app.state.preparations
    assets = preparation_foundation(service, monkeypatch)
    monkeypatch.setattr(service.research.evidence, "measurements", lambda values: None)
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"A"})
    queued = []
    monkeypatch.setattr(service, "dispatch", queued.append)
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        selected = source_materials(session, record, ["grambank:Y", "dplace:X"], y_id="grambank:Y")
        session.commit()
    return NS(
        client=client,
        root=root,
        service=service,
        study=study,
        selected=selected,
        assets=assets,
        config=config,
        queued=queued,
    )


def parallel(f):
    response = f.client.post(
        f.root + "/materials/scope",
        json=op(material_ids=[f.selected[1]["id"]], scope=f.selected[1]["scope"], save_as_new=True),
    )
    assert response.status_code == 200, response.text
    return response.json()["materials"][0]


def test_delayed_execution_uses_frozen_reading_after_parallel_current_edits(execution, monkeypatch):
    f = execution
    request = dict(
        variables=["grambank:Y", "dplace:X"],
        response_variable_id="grambank:Y",
        material_ids=[m["id"] for m in f.selected],
    )
    response = f.client.post(f.root + "/preparations/current", json=op(**request))
    assert response.status_code == 200, response.text
    job = response.json()
    old_input = deepcopy(job["input"])
    with f.service.database.session() as session:
        old_binding = deepcopy(session.get(PreparationRow, job["id"]).binding)

    other = parallel(f)
    assert other["id"] != f.selected[1]["id"]
    url = f.root + "/materials/" + f.selected[1]["id"] + "/interpretation"
    before = f.client.get(url).json()
    response = f.client.put(
        url,
        json={
            "measurement": before["measurement_ref"],
            "expected_interpretations": before["interpretation_refs"],
            "statement": "Treat the source unknown category as mixed",
            "basis": "Synthetic expert evidence",
            "category_rules": [
                {
                    "code": "b",
                    "semantic": "mixed",
                    "support": "project_interpreted",
                    "basis": "Synthetic expert evidence",
                }
            ],
        },
    )
    assert response.status_code == 200, response.text
    changed_refs = response.json()["interpretation_refs"]
    response = f.client.post(
        f.root + "/materials/scope",
        json=op(
            material_ids=[f.selected[1]["id"]], scope={"kind": "society", "society_areas": ["A"]}
        ),
    )
    assert response.status_code == 200, response.text

    exact = ResearchExplorationQuery(
        variables=[f.selected[1]["id"]], input_materials=[f.selected[1]]
    )
    current = ResearchExplorationQuery(variables=[f.selected[1]["id"]])
    with f.service.database.session() as session:
        record = session.get(ResearchRecord, f.study["id"])
        _, old_readings = exploration_readings(session, record.id, record.payload, exact)
        _, new_readings = exploration_readings(session, record.id, record.payload, current)
        assert old_readings["dplace:X"] != new_readings["dplace:X"]
        assert new_readings["dplace:X"][-1].category_rules[0].semantic == "mixed"
        assert exploration_query(record.payload, exact).society_areas is None
        assert exploration_query(record.payload, current).society_areas == ["A"]
        assert (
            store_for(session).execution_input(record.id, job["id"]).model_dump(mode="json")
            == old_input["execution_input"]
        )
    other_reading = f.client.get(f.root + "/materials/" + other["id"] + "/interpretation").json()
    assert other_reading["interpretation_refs"] == before["interpretation_refs"]
    assert other_reading["interpretation_refs"] != changed_refs

    # The numerical producer is deliberately synthetic. Exercise the real queue/execute
    # lifecycle and verify the producer receives the original scientific input.
    captured, saved = [], []
    catalog = NS(directory=f.config.runtime_root / "synthetic-catalog", check=lambda: None)
    binding = FrozenBinding(
        source_preparation_id="synthetic-wide",
        source_version="analysis-wide-preparation-v1",
        population_id="synthetic-population",
        matching_id="synthetic-matching",
        catalog_context_id="synthetic-catalog",
        request={"mode": "explicit", "society_collection_id": "EA"},
        actual_society_collection_id="EA",
        actual_society_collection_name=None,
        selection_method="explicit",
        state="verified",
        evidence=[],
        issues=[],
    )
    header = NS(
        id=binding.source_preparation_id,
        version=binding.source_version,
        population_id=binding.population_id,
        matching_id=binding.matching_id,
        catalog_context_id=binding.catalog_context_id,
    )

    def prepare(assets, variables, **kwargs):
        captured.append(
            deepcopy({k: kwargs[k] for k in ("measurements", "interpretations", "execution_input")})
        )
        assert variables == old_input["variables"]
        assert kwargs["measurements"] == old_binding["measurements"]
        assert kwargs["interpretations"] == old_binding["interpretations"]
        assert kwargs["execution_input"] == old_input["execution_input"]
        assert kwargs["execution_input"]["materials"][1]["scope"]["society_areas"] is None
        return header, [{"language_id": "synthetic-language", "dplace:X": 7.0}], catalog

    def write(header, table, *args, **kwargs):
        saved.append(deepcopy(table))

    def open_frozen(*args, **kwargs):
        assert kwargs["expected_preparation_id"] == header.id
        reader = FrozenPreparationReader()
        reader._binding, reader._guard, reader.catalog = binding, None, catalog
        return reader

    monkeypatch.setattr(
        "grammosaic.data.samples.foundation_preparation.prepare_foundation_wide", prepare
    )
    monkeypatch.setattr("grammosaic.data.samples.analysis_wide.write_analysis_wide", write)
    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide_reader.AnalysisWideReader.open", open_frozen
    )
    monkeypatch.setattr("grammosaic.app.research.initial_analysis.resume", lambda *args: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.comparison.resume_common_sample", lambda *args: None
    )
    monkeypatch.setattr("grammosaic.research.delegations.feedback", lambda *args: None)
    f.service._execute(job["id"], job["generation"], f.assets)
    ready = f.client.get(f.root + "/preparations/" + job["id"]).json()
    assert ready["status"] == "ready", ready
    assert ready["input"] == old_input
    assert len(captured) == 1
    assert saved == [[{"language_id": "synthetic-language", "dplace:X": 7.0}]]
    with f.service.database.session() as session:
        frozen = session.get(PreparationRow, job["id"])
        assert frozen.binding["measurements"] == old_binding["measurements"]
        assert frozen.binding["interpretations"] == old_binding["interpretations"]
    fresh = f.client.post(f.root + "/preparations/current", json=op(**request))
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["id"] != job["id"]
    assert (
        fresh.json()["input"]["execution_input"]["materials"]
        != old_input["execution_input"]["materials"]
    )
    assert saved == [[{"language_id": "synthetic-language", "dplace:X": 7.0}]]


@pytest.mark.parametrize("select_both_readings", [False, True])
def test_formal_preparation_rejects_ambiguous_readings_without_state_changes(
    execution, select_both_readings
):
    f = execution
    other = parallel(f)
    before = f.client.get(f.root).json()
    with f.service.database.session() as session:
        old_rows = list(session.scalars(select(PreparationRow.id)))
    request = dict(variables=["grambank:Y", "dplace:X"], response_variable_id="grambank:Y")
    ambiguous = dict(request)
    if select_both_readings:
        ambiguous["material_ids"] = [m["id"] for m in [*f.selected, other]]
    response = f.client.post(f.root + "/preparations/current", json=op(**ambiguous))
    assert response.status_code == 400, response.text
    assert f.client.get(f.root).json() == before
    assert f.queued == []
    with f.service.database.session() as session:
        assert list(session.scalars(select(PreparationRow.id))) == old_rows
    response = f.client.post(
        f.root + "/preparations/current",
        json=op(**request, material_ids=[m["id"] for m in f.selected]),
    )
    assert response.status_code == 200, response.text
    assert [a["material_id"] for a in response.json()["input"]["execution_input"]["materials"]] == [
        m["id"] for m in f.selected
    ]


def test_preview_resolves_only_unambiguous_supplied_material_copies(execution):
    x = execution.selected[1]
    source = x["measurement"]["id"]
    q = ResearchExplorationQuery(variables=[source], sample_variables=[source], input_materials=[x])
    assert q.variables == q.sample_variables == [x["id"]]
    other = parallel(execution)
    with pytest.raises(ValueError, match="intended material ID"):
        ResearchExplorationQuery(variables=[source], input_materials=[x, other])
    exact = ResearchExplorationQuery(variables=[other["id"]], input_materials=[x, other])
    assert exact.variables == [other["id"]]
