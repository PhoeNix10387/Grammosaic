"""Synthetic HTTP/assistant, export and processing use the same category adoption."""
# ruff: noqa: F401,F811

import json
from uuid import uuid4

from grammosaic.app.storage import TaskRow
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research.code_inputs import MaterialsInput, ObservationsInput, resolve_files
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_selection_exploration_export_processing_and_retained_adoption(journey, tmp_path):
    f = journey
    state = ok(
        f.a.post(
            f.root + "/bag",
            json={
                "variables": [
                    {"id": "grambank:Y1", "sha256": f.variables.cards["grambank:Y1"]["sha256"]}
                ]
            },
        )
    )
    original = state["materials"][0]
    selected = ok(
        f.a.post(
            f.root + "/materials/categories",
            json=op(material_id=original["id"], included_codes=["Y1-1"], save_as_new=True),
        )
    )["materials"][0]

    def read(material, **kwargs):
        return ok(
            f.a.post(f.root + "/exploration/read", json={"variables": [material["id"]], **kwargs})
        )

    view = read(selected)
    assert view["variables"][0]["coverage"]["single_usable_units"] == 4
    assert view["variables"][0]["selected_units"] == 2
    assert view["variables"][0]["excluded_by_selection_units"] == 2
    assert view["descriptive"]["common_units"] == 2
    assert all(row["unit_usable"] for row in view["observations"])
    assert sum(row.get("selection_eligible", True) for row in view["observations"]) == 2
    assert read(original)["descriptive"]["common_units"] == 4

    files = resolve_files(
        f.service.research,
        f.owner,
        f.research["id"],
        [
            MaterialsInput(name="selected", kind="materials", material_ids=[selected["id"]]),
            MaterialsInput(name="sample", kind="sample", material_ids=[selected["id"]]),
            ObservationsInput(name="source", kind="observations", measurement_ids=["grambank:Y1"]),
        ],
        tmp_path / "files",
    )
    payload = {r.name: json.loads((tmp_path / "files" / r.name).read_text()) for r in files}
    assert payload["sample"]["counts"]["common_units"] == 2
    assert sum(r.get("selection_eligible", True) for r in payload["selected"]["observations"]) == 2
    assert all(r.get("selection_eligible", True) for r in payload["source"]["observations"])
    assert payload["selected"]["variables"][0]["adoption"] == selected["adoption"]

    processed = ok(
        f.a.post(
            f.root + "/materials/transform",
            json=op(
                input_variable_ids=[selected["id"]],
                method={
                    "kind": "category_merge",
                    "mapping": [
                        {"from_code": "Y1-0", "to_code": "combined"},
                        {"from_code": "Y1-1", "to_code": "combined"},
                    ],
                },
            ),
        )
    )
    material = processed["material"]
    derived = read(material)
    assert derived["descriptive"]["common_units"] == 2
    assert {r["status"] for r in derived["observations"]} == {
        "usable",
        "outside_category_selection",
    }
    assert processed["product"]["input_materials"][0]["included_codes"] == ["Y1-1"]

    tools = ResearchTools(f.service.research, f.config)
    ctx = tools.begin(f.owner, f.research["id"])
    ctx.task_id, ctx.task_generation = str(uuid4()), 1
    with f.service.research.database.session() as session:
        session.add(
            TaskRow(
                id=ctx.task_id,
                research_id=f.research["id"],
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={},
            )
        )
        session.commit()
    reply = tools.call(
        ctx,
        "materials.categories",
        op(
            material_id=selected["id"],
            included_codes=[],
        ),
    )
    assert reply.status == "ok", reply
    assert read(selected)["descriptive"]["common_units"] == 0
    assert read(selected, input_materials=[selected])["descriptive"]["common_units"] == 2
    assert read(material)["descriptive"]["common_units"] == 2
    assert payload["sample"]["counts"]["common_units"] == 2
