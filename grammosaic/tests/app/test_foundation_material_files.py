"""Code files retain complete foundation observations and native raw tables."""

import json
from uuid import uuid4

import pytest

from grammosaic.app.storage import ResearchRecord
from grammosaic.data.sources.domain_files import read_source_table
from grammosaic.research.code_inputs import MaterialsInput, ObservationsInput, resolve_files
from tests.fixtures.foundation import foundation_app as foundation_app


def test_material_observation_context_files_without_preparations(foundation_app, tmp_path):
    client, service = foundation_app
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research = created.json()["id"]
    ref = {key: service.evidence.cards["grambank:GB059"][key] for key in ("id", "sha256")}
    added = client.post(f"/api/researches/{research}/bag", json={"variables": [ref]})
    added.raise_for_status()
    material = added.json()["materials"][0]
    path = f"/api/researches/{research}/materials/{material['id']}/interpretation"
    saved = client.get(path).json()
    statement = "Expert correction retained by exported input."
    corrected = client.put(
        path,
        json={
            "measurement": saved["measurement_ref"],
            "expected_interpretations": saved["interpretation_refs"],
            "statement": statement,
            "basis": "Original source checked.",
            "category_rules": [],
        },
    )
    corrected.raise_for_status()
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research).owner_id
    requests = [
        MaterialsInput(name=kind, kind=kind, material_ids=[material["id"]])
        for kind in ("materials", "context", "sample")
    ]
    requests.append(
        ObservationsInput(
            name="observations", kind="observations", measurement_ids=["grambank:GB059"]
        )
    )
    resolved = resolve_files(service, owner, research, requests, tmp_path / "files")
    payloads = {
        item.name: json.loads((tmp_path / "files" / item.name).read_text()) for item in resolved
    }
    original = payloads["materials"]
    assert original["variables"][0]["adopted_interpretations"][-1]["statement"] == statement
    assert len(original["observations"]) > 1000
    assert payloads["observations"]["variables"][0]["adopted_interpretations"] == []
    assert [item.provenance["reading"] for item in resolved] == [
        "adopted_materials",
        "adopted_materials",
        "adopted_materials",
        "public_source",
    ]
    for field in ("object_id", "object_key", "raw_value", "raw_record", "raw_code"):
        assert [row.get(field) for row in original["observations"]] == [
            row.get(field) for row in payloads["observations"]["observations"]
        ]
    assert {row["object_key"] for row in original["observations"]} == {
        row["object_id"] for row in payloads["context"]["objects"]
    }
    for file in (resolved[0], resolved[-1]):
        sources = file.layout["column_sources"]
        assert "AUTOTYP" in sources["observations.society_area"]
        assert "language record's coordinates" in sources["observations.society_area"]
        assert "Glottolog" in sources["observations.family_root"]
    assert all(row["object_id"] for row in original["observations"])
    assert payloads["sample"]["counts"]["candidate_units"] > 1000


def test_area_names_the_geographic_endpoint_in_mixed_observation_file(foundation_app, tmp_path):
    client, service = foundation_app
    from tests.fixtures.foundation import setup_study

    research, _, owner, _ = setup_study(client, service, ["wals:49A"])
    request = ObservationsInput(
        name="both", kind="observations", measurement_ids=["wals:49A", "dplace:EA066"]
    )
    [file] = resolve_files(service, owner, research, [request], tmp_path / "mixed")
    meaning = file.layout["column_sources"]["observations.society_area"]
    assert all(term in meaning for term in ("AUTOTYP", "language record", "society record"))
    observations = json.loads((tmp_path / "mixed" / "both").read_text())["observations"]
    assert {row["unit"] for row in observations} == {
        "original_language_record",
        "original_society_record",
    }


@pytest.mark.parametrize("source", ["grambank", "wals", "dplace", "autotyp", "glottolog", "edge"])
def test_native_raw_source_tables(foundation_app, source):
    _, service = foundation_app
    foundation = service.evidence.foundation
    directory = read_source_table(foundation, source)
    info = directory["tables"][0]
    with foundation.open(source) as reader:
        first = next(reader.table(info["table"], raw=True))
    key = info["record_id_column"]
    selected = read_source_table(
        foundation, source, table=info["table"], columns=list(first), record_ids=[str(first[key])]
    )
    assert selected["rows"][0]["values"] == first
    assert selected["rows"][0]["ordinal"] == first["_source_row"]
    assert selected["metadata"] == directory["metadata"]
    with pytest.raises(KeyError):
        read_source_table(foundation, source, table=info["table"], record_ids=["absent-record"])


def test_foundation_code_measurement_save_and_exploration(foundation_app):
    """A synthetic completed run exercises registration without starting a sandbox."""
    import hashlib

    from grammosaic.app.storage import CodeRunRow
    from grammosaic.research import code, code_measurements
    from grammosaic.research.workspace import now

    client, service = foundation_app
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research = created.json()["id"]
    ref = {key: service.evidence.cards["grambank:GB059"][key] for key in ("id", "sha256")}
    added = client.post(f"/api/researches/{research}/bag", json={"variables": [ref]})
    added.raise_for_status()
    material = added.json()["materials"][0]
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research).owner_id
    run_id = uuid4().hex
    root = code._root(service, run_id)
    root.mkdir(parents=True)
    request = MaterialsInput(name="source.json", kind="materials", material_ids=[material["id"]])
    files = resolve_files(service, owner, research, [request], root / "files")
    population = json.loads((root / "files/source.json").read_text())
    originals = {row["object_key"]: row for row in population["observations"]}
    assert all(key.startswith("grambank:") for key in originals)
    values = [{"object_key": key, "value": float(index)} for index, key in enumerate(originals)]
    declaration = {
        "inputs": [{"file": "source.json", "variable_ids": ["grambank:GB059"]}],
        "anchor": {"file": "source.json", "variable_id": "grambank:GB059"},
        "name": "Foundation synthetic score",
        "description": "Synthetic saved code output",
        "declared_type": "continuous",
        "unit": "synthetic units",
        "values": values,
    }
    data = json.dumps(declaration).encode()
    outputs = root / "work/outputs"
    outputs.mkdir(parents=True)
    name = "score.measurement.json"
    (outputs / name).write_bytes(data)
    artifact = code.CodeArtifact(
        name=name,
        media_type="application/json",
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        url="/synthetic",
    )
    run = code.CodeRun(
        id=run_id,
        research_id=research,
        operation_id=run_id,
        title="Synthetic foundation calculation",
        language="python",
        code="pass",
        status="succeeded",
        created_at=now(),
        files=[request],
        resolved_files=files,
        artifacts=[artifact],
    )
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id=run_id,
                research_id=research,
                operation_id=run_id,
                payload=run.model_dump(mode="json"),
            )
        )
        session.commit()
    preview = code_measurements.list_measurements(service, owner, research, run_id)
    assert preview[0].error is None
    state = code_measurements.save(service, owner, research, run_id, name)
    derived = next(item for item in state["materials"] if item["name"] == declaration["name"])
    assert derived["measurement"]["id"].startswith("derived:")
    assert derived["id"] in state["bag"]
    adopted = client.get(f"/api/researches/{research}/materials/{derived['id']}/interpretation")
    adopted.raise_for_status()
    assert adopted.json()["adopted"] is True
    assert adopted.json()["measurement"]["id"] == derived["measurement"]["id"]
    product = client.get(f"/api/researches/{research}/transforms/{derived['measurement']['id']}")
    product.raise_for_status()
    assert (
        product.json()["input_interpretations"]["grambank:GB059"]
        == (population["variables"][0]["adopted_interpretations"])
    )
    assert product.json()["definition"] == adopted.json()["measurement"]
    reread = client.post(
        f"/api/researches/{research}/exploration/read",
        json={"variables": [derived["id"]], "limit": 1000},
    )
    reread.raise_for_status()
    result = reread.json()
    assert result["total"] == len(originals)
    expected = {row["object_key"]: row["value"] for row in values}
    assert all(row["value"] == expected[row["object_key"]] for row in result["observations"])
    assert all(
        row["object_id"] == originals[row["object_key"]]["object_id"]
        for row in result["observations"]
    )
