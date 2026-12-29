"""Only the columns in a scientific read can contribute saved products."""

import json

from sqlalchemy import event

from grammosaic.research.code_inputs import MaterialsInput, resolve_files
from grammosaic.research.knowledge.models import MaterialTable
from grammosaic.research.knowledge.tables import _material
from grammosaic.storage.workspace import TransformRow
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.workspace import op


def test_selected_derivations_survive_an_unrelated_broken_product(journey, tmp_path):
    f = journey
    study = f.research["id"]

    def post(path, **body):
        response = f.a.post(f.root + path, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    source = {"id": "dplace:X1", "sha256": f.variables.cards["dplace:X1"]["sha256"]}
    original, = post("/bag", variables=[source])["materials"]
    with f.service.database.session() as session:
        session.add(TransformRow(variable_id="derived:unrelated", research_id=study, payload={}))
        session.commit()

    def transform(material):
        return post(
            "/materials/transform",
            **op(
                input_variable_ids=[material["id"]],
                input_materials=[material],
                method={"kind": "affine", "offset": 1, "unit": "score"},
            ),
        )["material"]

    parent = transform(original)
    child = transform(parent)
    sibling = transform(original)
    # Reopening several products needs just their original meanings, not rows.
    queries = []

    def capture(connection, cursor, sql, *args):
        if "FROM workspace_transforms" in sql:
            queries.append(sql)

    engine = f.service.database.engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        reopened = post("/bag", variables=[child["measurement"], sibling["measurement"]])
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(queries) == 1 and "variable_id IN" in queries[0]
    assert reopened["materials"] == [original, parent, child, sibling]
    # The child is absent from display but its rows determine the common sample.
    query = dict(variables=[original["id"]], sample_variables=[child["id"]])
    _, _, products = f.service.exploration_parameters(f.owner, study, query)
    assert set(products) == {item["measurement"]["id"] for item in (parent, child)}
    left = dict(variables=[sibling["id"]])
    right = dict(variables=[child["id"]])
    comparison = post("/exploration/compare", left=left, right=right)
    assert comparison["counts"]["shared"] == 4
    sample = post("/samples/form", uses=[dict(label="score", material_ids=[child["id"]])])
    assert sample["joint"]["members"] == 4
    item = MaterialsInput(name="scores.json", kind="materials", material_ids=[child["id"]])
    resolve_files(f.service, f.owner, study, [item], tmp_path / "inputs")
    mounted = json.loads((tmp_path / "inputs" / item.name).read_bytes())
    rows, _, adoption, definition = _material(
        (f.service, f.owner, study),
        MaterialTable(kind="material", material_id=child["id"]),
        ["record_key", "record_kind", "value"],
    )
    assert adoption == child["adoption"] and definition.id == child["measurement"]["id"]
    assert len({r["record_key"] for r in rows}) == len(rows)
    assert {r["record_kind"] for r in rows} == {"derived"}
    assert [r["value"] for r in rows] == [r["value"] for r in mounted["observations"]]
    assert rows[0]["value"] == 14.5
