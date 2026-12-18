"""Direct transformations retain their operands through discussion and paired sampling."""

import pytest

from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.workspace import op


def members(f, columns, **scope):
    receipt = ok(
        f.a.post(
            f.root + "/samples/form",
            json={
                **scope,
                "mode": "freeze",
                "uses": [{"label": "Paired records", "material_ids": columns}],
            },
        )
    )
    sample = receipt["joint"]["sample_ref"]
    return ok(f.a.post(f.root + "/samples/read", json={"sample_ref": sample, "view": "members"}))


def bag_materials(study):
    materials = {material["id"]: material for material in study["materials"]}
    return [materials[identity] for identity in study["bag"]]


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_transform_reference_is_local_to_its_study(journey):
    f = journey
    assert f.research["bag"] == []
    variables = [
        {"id": identity, "sha256": f.variables.cards[identity]["sha256"]}
        for identity in ("grambank:Y1", "dplace:X1")
    ]
    study = ok(f.a.post(f.root + "/bag", json={"variables": variables}))
    assert [item["measurement"] for item in bag_materials(study)] == variables
    exploration = ok(f.a.post(f.root + "/exploration/read", json={"variables": study["bag"]}))
    assert exploration["total"] > 0
    language, society = bag_materials(study)
    transformed = ok(
        f.a.post(
            f.root + "/materials/transform",
            json=op(
                input_variable_ids=[society["id"]],
                method={"kind": "numeric", "function": "ln"},
            ),
        )
    )
    product = transformed["product"]
    derived = product["measurement"]
    saved = ok(f.a.get(f.root + "/transforms/" + derived["id"]))
    assert saved["observations"]
    import pytest

    from grammosaic.app.research.discussion_contracts import VariableReference
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.errors import ConflictError

    reference = VariableReference(measurement=derived)
    frozen = freeze_reference(f.service, f.owner, f.research["id"], reference)
    assert frozen["value"] == derived
    current = ok(f.a.get(f.root))
    view = {**current["view"], "card": derived}
    viewed = ok(
        f.a.put(f.root + "/view", json=op(expected_version=current["view_version"], view=view))
    )
    assert viewed["view"]["card"] == derived
    another = ok(f.a.post("/api/researches", json=op(title="Other synthetic study")))
    with pytest.raises(ConflictError):
        freeze_reference(f.service, f.owner, another["id"], reference)

    assert members(f, [language["id"], transformed["material"]["id"]])["members"]


def test_ordered_inputs_and_values_reach_the_frozen_contributions(journey):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.types import Invocation
    from grammosaic.research.objects import TransformMaterials

    f = journey
    originals = [
        {"id": identity, "sha256": f.variables.cards[identity]["sha256"]}
        for identity in ("grambank:Y1", "dplace:X1")
    ]
    study = ok(f.a.post(f.root + "/bag", json={"variables": originals}))
    language, society = bag_materials(study)
    first = ok(
        f.a.post(
            f.root + "/materials/transform",
            json=op(
                input_variable_ids=[society["id"]],
                method={"kind": "affine", "multiplier": 2, "offset": 1, "unit": "score"},
            ),
        )
    )
    affine = first["product"]["measurement"]
    draft = {
        "input_variable_ids": [society["id"], first["material"]["id"]],
        "method": {"kind": "formula", "expression": "x2 - x1", "unit": "score"},
    }
    # The assistant uses the same exact ordered materials as the workbench.
    tools = ResearchTools(f.service, f.config)
    from tests.fixtures.assistant.actions import start

    f.runtime = f.a.app.state.assistant
    task = start(f, "Execute the ordered formula; do not fit")
    f.runtime.store.write(task["id"], task["generation"], "progress", {}, status="running")
    ctx = Invocation(
        f.owner,
        f.research["id"],
        task["input"],
        task_id=task["id"],
        task_generation=task["generation"],
    )
    transformed = tools.material_transform(ctx, TransformMaterials(**op(**draft)))["value"]
    formula = transformed["product"]["measurement"]
    saved = ok(f.a.get(f.root + "/transforms/" + formula["id"]))
    assert saved["input_variable_ids"] == ["dplace:X1", affine["id"]]
    assert saved["source_variable_ids"] == ["dplace:X1"]
    assert [step["method"]["kind"] for step in saved["operation_chain"]] == ["formula"]
    upstream = ok(f.a.get(f.root + "/transforms/" + affine["id"]))
    assert [step["method"]["kind"] for step in upstream["operation_chain"]] == ["affine"]
    usable = next(row for row in saved["observations"] if row["status"] == "usable")
    inputs = usable["raw_record"]["inputs"]
    assert list(inputs) == ["dplace:X1", affine["id"]]
    affine_input = inputs[affine["id"]][0]
    assert "raw_record" not in affine_input
    upstream_row = next(
        row
        for row in upstream["observations"]
        if row["object_id"] == usable["object_id"] and row["status"] == "usable"
    )
    assert list(upstream_row["raw_record"]["inputs"]) == ["dplace:X1"]
    assert affine_input["value"] == upstream_row["value"]
    assert usable["value"] == pytest.approx(
        float(affine_input["value"]) - float(inputs["dplace:X1"][0]["value"])
    )

    tools.close()
    identifier = transformed["material"]["id"]
    table = members(f, [language["id"], identifier])
    assert len(table["members"]) == 4
    scoped = ok(
        f.a.post(
            f.root + "/materials/scope",
            json=op(
                material_ids=[language["id"]],
                scope={"kind": "language", "family_roots": ["lang0001", "lang0002", "lang0003"]},
            ),
        )
    )["materials"][0]
    table = members(f, [scoped["id"], identifier])
    assert {
        row["society_key"].split(":")[-1]: row["values"][identifier] for row in table["members"]
    } == pytest.approx({"s1": 13.5, "s3": 4, "s4": 5})
    assert ok(f.a.get(f.root + "/transforms/" + formula["id"])) == saved


def test_categorical_codes_preserve_source_levels_before_any_parameterization(journey):
    f = journey
    variables = [
        {"id": identity, "sha256": f.variables.cards[identity]["sha256"]}
        for identity in ("grambank:Y1", "dplace:Xcat")
    ]
    study = ok(f.a.post(f.root + "/bag", json={"variables": variables}))
    exploration = ok(f.a.post(f.root + "/exploration/read", json={"variables": study["bag"][:1]}))
    assert exploration["total"] > 0

    rows = members(f, study["bag"], society_collection_id="sample")
    key = study["bag"][1]
    levels = ok(
        f.a.post(
            f.root + "/samples/read",
            json={"sample_ref": rows["sample_ref"], "view": "levels", "column_id": key},
        )
    )
    assert set(levels["levels"]) == {"cat-0", "cat-1", "cat-2"}
    assert {m["values"][key] for m in rows["members"]} <= {"cat-0", "cat-1", "cat-2"}
