"""Shared synthetic code-measurement preparation and sealed input assertions."""

import json

from tests.fixtures.workspace import op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def prepare_model_input(f, plan):
    from grammosaic.data.measurements.models import ContentReference
    from grammosaic.research.measurement_interpretations import store_for

    with f.service.research.database.session() as session:
        store = store_for(session)
        expected = [
            store.adoption_content(f.research["id"], ContentReference.model_validate(m["adoption"]))
            for m in plan["variables"]
        ]
    path = f.root + "/plans/" + plan["id"]
    preparation = ok(f.a.post(path + "/prepare", json=op(expected_version=plan["version"])))
    f.service.research.preparations._execute(preparation["id"], 1, f.assets)
    ready = ok(f.a.get(f.root + "/preparations/" + preparation["id"]))
    assert ready["status"] == "ready", ready
    frozen_root = f.config.runtime_root / "preparations" / preparation["id"]
    f.frozen = f.reader_type.open(
        frozen_root / "ordinary",
        frozen_root / "context",
        expected_preparation_id=ready["preparation_id"],
    )
    execution = f.frozen.header.execution_input
    assert execution.model_dump(mode="json") == ready["input"]["execution_input"]
    assert {a.material_id: a for a in execution.materials} == {a.material_id: a for a in expected}
    assert execution.parameters["plan_definition"] == plan["definition"]
    for material in plan["variables"]:
        vid = material["measurement"]["id"]
        adopted = ok(f.a.get(f.root + "/materials/" + material["id"] + "/interpretation"))
        assert f.frozen.header.measurements[vid].model_dump(mode="json") == adopted["measurement"]
        assert [i.model_dump(mode="json") for i in f.frozen.header.interpretations[vid]] == adopted[
            "interpretations"
        ]
    compiled = ok(
        f.a.post(path + "/compile", json=op(expected_version=ok(f.a.get(path))["version"]))
    )
    started = ok(
        f.a.post(
            f.root + "/relationships/plans/" + compiled["id"] + "/start",
            json=op(expected_revision=compiled["revision"]),
        )
    )
    job = started["job"]
    f.service.work(job["id"], 1)  # Synthetic prepare producer only; never execute the queued fit.
    job = ok(f.a.get(f.root + "/relationships/jobs/" + job["id"]))
    assert job["status"] == "ready", job
    assert f.actions == ["prepare"]
    f.input_path = f.config.runtime_root / "relationships" / job["id"] / "1/input.json"
    f.input_bytes = f.input_path.read_bytes()
    metadata = json.loads(f.input_bytes)
    assert metadata["execution_input"] == execution.model_dump(mode="json")
    assert metadata["specification"]["y_codes"] == plan["definition"]["y_codes"]
    for vid in f.frozen.header.measurements:
        assert metadata["measurement_readings"][vid]["interpretations"] == [
            i.model_dump(mode="json") for i in f.frozen.header.interpretations[vid]
        ]
    return job
