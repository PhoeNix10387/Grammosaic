"""Source observation exports stay independent of adopted research readings."""

# ruff: noqa: F401,F811

import json
from types import SimpleNamespace

import pytest

from grammosaic.app.storage import CodeRunRow
from grammosaic.errors import InvalidInputError
from grammosaic.research.code_inputs import MaterialsInput, ObservationsInput, resolve_files
from tests.fixtures.data.exploration import exploration
from tests.fixtures.data.preparation import sources
from tests.fixtures.judgment_impacts import (
    change_interpretation,
    change_scope,
    current,
    lab,  # noqa: F401
    record,
)
from tests.fixtures.workspace import clients  # noqa: F401


def test_observation_code_finding_tracks_frozen_readings_only(lab, monkeypatch, tmp_path):
    monkeypatch.setitem(lab.service.evidence.cards, lab.material["measurement"]["id"], {})
    calls = []

    def read_observations(foundation, evidence, query, **kwargs):
        calls.append((query, kwargs))
        return SimpleNamespace(
            observations=[],
            variables=[],
            model_dump=lambda **_: {
                "observations": [],
                "read_assets_id": "synthetic-assets",
                "query": query.model_dump(mode="json"),
                "variables": [],
            },
        )

    monkeypatch.setattr(
        lab.service, "exploration_assets", lambda: SimpleNamespace(connections=None)
    )
    monkeypatch.setattr("grammosaic.data.exploration.reader.read_observations", read_observations)
    files = resolve_files(
        lab.service,
        lab.owner,
        lab.research_id,
        [
            ObservationsInput(
                kind="observations",
                name="observations.json",
                measurement_ids=[lab.material["measurement"]["id"]],
            )
        ],
        tmp_path / "files",
    )
    frozen = files[0].provenance["materials"]
    assert frozen == []
    assert files[0].provenance["reading"] == "public_source"
    assert calls[0][1] == {}
    with lab.service.database.session() as session:
        session.add(
            CodeRunRow(
                id="synthetic-observation-code",
                research_id=lab.research_id,
                operation_id="synthetic-observation-code",
                payload={"resolved_files": [f.model_dump(mode="json") for f in files]},
            )
        )
        session.commit()
    judgment = record(
        lab,
        record_type="finding",
        judgment_kind="hypothesis",
        targets=[{"kind": "code", "id": "synthetic-observation-code"}],
    )
    assert current(lab, judgment).material_dependencies == []
    change_scope(lab)
    assert current(lab, judgment).pending_impacts == []
    change_interpretation(lab)
    assert current(lab, judgment).pending_impacts == []
    assert frozen == []


def test_source_exports_ignore_shelf_and_readings_but_materials_freeze_adoption(
    lab, monkeypatch, tmp_path
):
    from grammosaic.research import material_description

    monkeypatch.setitem(lab.service.evidence.cards, lab.material["measurement"]["id"], {})
    calls = []
    raw = {
        "object_id": "original-1",
        "object_key": "synthetic:original-1",
        "column_id": lab.material["measurement"]["id"],
        "observation_id": "original-row",
        "selection_eligible": True,
        "unit_observation_count": 1,
        "unit_usable": False,
        "raw_value": "b",
        "source_codes": ["b"],
        "value": None,
        "missing_reason": "source_unknown",
        "raw_record": {"ID": "original-row", "Value": "b"},
    }

    def reader(foundation, evidence, query, **kwargs):
        calls.append(kwargs)
        readings = kwargs.get("interpretations", {})
        column = {"column_id": raw["column_id"], "unit": "language"}
        payload = {
            "read_assets_id": "synthetic-assets",
            "query": query.model_dump(mode="json"),
            "variables": [column],
            "observations": [raw],
            "readings": {
                key: [item.model_dump(mode="json") for item in items]
                for key, items in readings.items()
            },
        }
        return SimpleNamespace(
            observations=[SimpleNamespace(**raw)],
            query=query,
            variables=[SimpleNamespace(**column, model_dump=lambda **_: column)],
            read_assets_id="synthetic-assets",
            model_dump=lambda **_: payload,
        )

    monkeypatch.setattr(
        lab.service, "exploration_assets", lambda: SimpleNamespace(connections=None)
    )
    monkeypatch.setattr("grammosaic.data.exploration.reader.read_observations", reader)

    def adopted_reader(foundation, evidence, query, inputs, products):
        return reader(
            foundation,
            evidence,
            query,
            interpretations={
                reading.measurement.id: reading.interpretations for _, reading in inputs
            },
        )

    monkeypatch.setattr(material_description, "read_material_population", adopted_reader)
    source = ObservationsInput(
        kind="observations", name="source", measurement_ids=[lab.material["measurement"]["id"]]
    )
    adopted = MaterialsInput(kind="materials", name="adopted", material_ids=[lab.material["id"]])

    def export(label):
        directory = tmp_path / label
        files = resolve_files(lab.service, lab.owner, lab.research_id, [source, adopted], directory)
        return files, [json.loads((directory / item.name).read_text()) for item in files]

    before_files, before = export("before")
    change_interpretation(lab)
    change_scope(lab)
    after_files, after = export("after")
    assert before[0] == after[0]
    assert before_files[0].sha256 == after_files[0].sha256
    assert before[0]["observations"] == [raw]
    assert calls[0] == calls[2] == {}
    assert before[1]["readings"] != after[1]["readings"]
    assert before_files[1].provenance["reading"] == "adopted_materials"
    assert after_files[1].provenance["materials"][0]["adoption"] != lab.material["adoption"]

    # Removing the shelf entirely cannot change a public source request either.
    from grammosaic.app.storage import ResearchRecord

    with lab.service.database.session() as session:
        record = session.get(ResearchRecord, lab.research_id)
        record.payload = {**record.payload, "materials": [], "bag": []}
        session.commit()
    empty_files = resolve_files(
        lab.service, lab.owner, lab.research_id, [source], tmp_path / "empty"
    )
    assert empty_files[0].sha256 == before_files[0].sha256


def test_derived_observations_require_explicit_material_ids(lab, monkeypatch, tmp_path):
    monkeypatch.setattr(
        lab.service, "exploration_assets", lambda: SimpleNamespace(connections=None)
    )
    with pytest.raises(InvalidInputError, match="kind='materials'.*material_ids"):
        resolve_files(
            lab.service,
            lab.owner,
            lab.research_id,
            [
                ObservationsInput(
                    kind="observations", name="derived", measurement_ids=["derived:score"]
                )
            ],
            tmp_path / "files",
        )


def test_public_observations_read_synthetic_source_without_research_access(exploration, tmp_path):
    assets, catalog = exploration
    assets.connections = None

    def forbidden(*args, **kwargs):
        raise AssertionError("Public observations must not consult the research shelf")

    service = SimpleNamespace(
        exploration_assets=lambda: assets,
        evidence=catalog,
        database=SimpleNamespace(session=forbidden),
        owned=forbidden,
    )
    request = ObservationsInput(kind="observations", name="source", measurement_ids=["grambank:Y1"])
    files = resolve_files(service, "owner", "research", [request], tmp_path / "source")
    payload = json.loads((tmp_path / "source/source").read_text())
    rows = payload["observations"]
    assert len(rows) == 6  # Repeated records, explicit null and absent observations survive.
    assert [row["object_id"] for row in rows].count("l4") == 2
    assert all(row["source"] == "grambank" and row["object_key"] for row in rows)
    original = next(row for row in rows if row["object_id"] == "l1")
    assert original["raw_value"] == "0"
    assert original["raw_record"]["Comment"] == "original"
    assert original["raw_code"] == "Y1-0"
    assert payload["variables"][0]["adopted_interpretations"] == []
    assert files[0].provenance["materials"] == []


def test_conflicting_adoptions_cannot_change_public_source_exports(
    clients, exploration, monkeypatch, tmp_path
):
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.data.exploration.reader import read_observations
    from grammosaic.data.measurements.models import CategoryInterpretation
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.research.objects import Material
    from tests.fixtures.measurements import adopt_frozen_materials
    from tests.fixtures.workspace import create

    client, _, _ = clients
    service = client.app.state.relationships.research
    research = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    assets, catalog = exploration
    assets.connections = None
    monkeypatch.setattr(service, "exploration_assets", lambda: assets)
    service.evidence = catalog
    source = ObservationsInput(kind="observations", name="source", measurement_ids=["grambank:Y1"])
    baseline = resolve_files(service, owner, research, [source], tmp_path / "before")[0]
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    definition = population.variables[0].measurement
    initial = default_interpretation(definition)
    changed = initial.model_copy(
        update={
            "id": "synthetic-correction",
            "author": "expert",
            "statement": "Synthetic missing category correction",
            "category_rules": [
                CategoryInterpretation(
                    code="Y1-0",
                    semantic="source_missing",
                    support="project_interpreted",
                    basis="Synthetic source audit",
                )
            ],
        }
    )
    materials = [
        Material(
            id=name,
            name=name,
            measurement={key: catalog.cards["grambank:Y1"][key] for key in ("id", "sha256")},
            scope={"kind": "language"},
        ).model_dump(mode="json")
        for name in ("original", "corrected")
    ]
    with service.database.session() as session:
        record = session.get(ResearchRecord, research)
        for material, reading in zip(materials, (initial, changed), strict=True):
            adopt_frozen_materials(
                session, record, [material], {definition.id: definition}, {definition.id: [reading]}
            )
        record.payload = {
            **record.payload,
            "materials": materials,
            "bag": [m["id"] for m in materials],
        }
        session.commit()
    requests = [source] + [
        MaterialsInput(kind="materials", name=m["id"], material_ids=[m["id"]]) for m in materials
    ]
    files = resolve_files(service, owner, research, requests, tmp_path / "after")
    assert files[0].sha256 == baseline.sha256
    payloads = [json.loads((tmp_path / "after" / item.name).read_text()) for item in files]
    original = next(row for row in payloads[1]["observations"] if row["object_id"] == "l1")
    corrected = next(row for row in payloads[2]["observations"] if row["object_id"] == "l1")
    assert original["semantic"] == "substantive"
    assert corrected["semantic"] == "source_missing"
    for field in ("object_id", "object_key", "raw_value", "raw_code", "raw_record"):
        assert original[field] == corrected[field]
    original_coverage, corrected_coverage = (
        export["coverage_stages"]["columns"][0] for export in payloads[1:]
    )
    assert original_coverage["source_observed_objects"] == corrected_coverage["source_observed_objects"]
    assert original_coverage["usable_objects"] > corrected_coverage["usable_objects"]
    assert files[1].provenance["materials"][0]["adoption"] == materials[0]["adoption"]
    assert files[2].provenance["materials"][0]["adoption"] == materials[1]["adoption"]
    resolve_files(
        service,
        owner,
        research,
        [MaterialsInput(kind="materials", name="joint", material_ids=[m["id"] for m in materials])],
        tmp_path / "joint",
    )
    joint = json.loads((tmp_path / "joint/joint").read_text())
    assert {column["column_id"] for column in joint["variables"]} == {"original", "corrected"}
    paired = [row for row in joint["observations"] if row["object_id"] == "l1"]
    assert {row["column_id"]: row["semantic"] for row in paired} == {
        "original": "substantive", "corrected": "source_missing"
    }
