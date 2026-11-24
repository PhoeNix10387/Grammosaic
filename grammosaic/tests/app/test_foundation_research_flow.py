"""Current materials, expert interpretation, processing and views share new sources."""

from uuid import uuid4

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research.visualizations import (
    CreateVisualization,
    create,
    drawing,
    observation_details,
)
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def test_joint_description_drawing_and_assistant_use_same_materials(foundation_app):
    client, service = foundation_app
    rid, root, owner, materials = setup_study(
        client, service, ["grambank:GB059", "dplace:EA066", "dplace:BirdRichness"]
    )
    query = {
        "variables": [m["id"] for m in materials.values()],
        "society_collection_id": "dplace-dataset-ea",
        "limit": 5,
    }
    response = client.post(root + "/exploration/read", json=query)
    response.raise_for_status()
    value = response.json()
    assert value["descriptive"]["language_count"] == 464
    assert value["descriptive"]["society_count"] == 564
    assert value["has_more"] and len(value["observations"]) == 5
    assert value["topology"]["nodes"] and value["descriptive"]["grouped_coverage"]
    tools = ResearchTools(service, service.config)
    result = tools.call(tools.begin(owner, rid), "exploration.read", {"query": query})
    assert result.status == "ok", result.model_dump()
    assistant = result.data["value"]
    assert assistant["variables"] == value["variables"]
    assert {k: v for k, v in assistant["descriptive"].items() if k != "grouped_coverage"} == {
        k: v for k, v in value["descriptive"].items() if k != "grouped_coverage"
    }
    visualization = create(
        service,
        owner,
        rid,
        CreateVisualization(
            operation_id=str(uuid4()),
            title="Joint source coverage",
            material_ids=query["variables"],
            society_collection_id=query["society_collection_id"],
            view="linked",
        ),
    )
    plot = drawing(visualization)
    assert len(plot.data.observations) == value["total"]
    selected = plot.data.observations[0].object_key
    assert observation_details(service, owner, rid, visualization.id, selected)
    assert plot.data.descriptive == visualization.data.descriptive


def test_expert_correction_changes_sample_and_processing_without_changing_source(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, ["grambank:GB059"])
    material = materials["grambank:GB059"]
    query = {"variables": [material["id"]]}
    before = client.post(root + "/exploration/read", json=query)
    before.raise_for_status()
    original = before.json()
    code = next(row["raw_code"] for row in original["observations"] if row["status"] == "usable")
    # A working copy retains its exact adoption after the current material is edited.
    baseline = dict(material)
    url = root + f"/materials/{material['id']}/interpretation"
    reading = client.get(url).json()
    changed = client.put(
        url,
        json={
            "measurement": reading["measurement_ref"],
            "expected_interpretations": reading["interpretation_refs"],
            "statement": "Expert excludes this coding from the present question.",
            "basis": "Synthetic expert interpretation test, not a source correction.",
            "category_rules": [
                {
                    "code": code,
                    "semantic": "not_applicable",
                    "support": "project_interpreted",
                    "basis": "Test scope",
                }
            ],
        },
    )
    changed.raise_for_status()
    after = client.post(root + "/exploration/read", json=query)
    after.raise_for_status()
    assert after.json()["descriptive"]["common_units"] < original["descriptive"]["common_units"]
    comparison = client.post(
        root + "/exploration/compare",
        json={
            "left": {"variables": [baseline["id"]], "input_materials": [baseline]},
            "right": query,
        },
    )
    comparison.raise_for_status()
    assert comparison.json()["counts"]["left_only"] > 0
    source = client.get("/api/measurements/grambank:GB059").json()
    assert not any(
        r["statement"] == changed.json()["interpretations"][-1]["statement"]
        for r in source["interpretations"]
    )


def test_scoped_processing_reuse_and_continuation(foundation_app):
    client, service = foundation_app
    rid, root, owner, materials = setup_study(client, service, ["dplace:BirdRichness"])
    scoped = client.post(
        root + "/materials/scope",
        json={
            "operation_id": str(uuid4()),
            "material_ids": [materials["dplace:BirdRichness"]["id"]],
            "scope": {"kind": "society", "society_areas": ["S Africa"]},
        },
    )
    scoped.raise_for_status()
    material = scoped.json()["materials"][0]
    response = client.post(
        root + "/materials/transform",
        json={
            "operation_id": str(uuid4()),
            "input_variable_ids": [material["id"]],
            "method": {"kind": "numeric", "function": "ln"},
            "name": "Log richness",
        },
    )
    response.raise_for_status()
    saved = response.json()
    derived = saved["material"]
    product = service.transform(owner, rid, derived["measurement"]["id"])
    assert product.input_definitions and product.input_interpretations
    original_observations = product.model_dump(mode="json")["observations"]
    changed_scope = client.post(
        root + "/materials/scope",
        json={
            "operation_id": str(uuid4()),
            "material_ids": [derived["id"]],
            "scope": {
                "kind": "society",
                "excluded_society_areas": ["__unknown__"],
                "society_areas": ["S Africa"],
            },
        },
    )
    changed_scope.raise_for_status()
    current = changed_scope.json()["materials"][0]
    query = {"variables": [current["id"]], "society_collection_id": "dplace-dataset-ea"}
    read = client.post(root + "/exploration/read", json=query)
    read.raise_for_status()
    assert read.json()["observations"]
    assert all(r["society_area"] == "S Africa" for r in read.json()["observations"])
    again = service.transform(owner, rid, derived["measurement"]["id"])
    assert again.model_dump(mode="json")["observations"] == original_observations
    continued = client.post(
        root + "/materials/transform",
        json={
            "operation_id": str(uuid4()),
            "input_variable_ids": [current["id"]],
            "method": {"kind": "affine", "multiplier": 2, "offset": 0, "unit": "log units"},
            "name": "Rescaled log richness",
        },
    )
    continued.raise_for_status()
    final = client.post(
        root + "/exploration/read",
        json={
            "variables": [continued.json()["material"]["id"]],
            "society_collection_id": "dplace-dataset-ea",
        },
    )
    final.raise_for_status()
    assert final.json()["variables"][0]["coverage"]["units_with_usable_value"] > 0
