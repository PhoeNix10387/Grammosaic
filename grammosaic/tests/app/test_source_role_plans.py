"""Plan adoption follows actual material kinds without predictor-count or source-prefix gates."""

from grammosaic.app.storage import ResearchRecord
from grammosaic.data.measurements.models import Category, ValueDomain
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.data.measurements.store import content_reference
from grammosaic.research.objects import Material
from tests.fixtures.measurements import adopt_frozen_materials, definition, install_definitions
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op, plan_content


def test_many_language_predictors_keep_their_role_and_no_society_context(clients, monkeypatch):
    a, _, _ = clients
    study = create(a)
    service = a.app.state.relationships.research
    y = definition("wals:outcome")
    y.value_domain = ValueDomain(
        categories=[Category(code="0", label="0"), Category(code="1", label="1")]
    )
    xs = [definition(f"custom-language-{i}", name=f"Predictor {i}") for i in range(12)]
    for value in xs:
        value.value_domain = ValueDomain(
            datatype="decimal", declared_scale="continuous", unit="points"
        )
    definitions = {m.id: m for m in [y, *xs]}
    install_definitions(service, monkeypatch, definitions)
    values = [
        dict(
            id="material-" + m.id,
            name=m.name,
            measurement={"id": m.id, "sha256": content_reference(m).digest},
            scope={"kind": "language"},
        )
        for m in definitions.values()
    ]
    values = [Material.model_validate(v).model_dump(mode="json") for v in values]
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        adopt_frozen_materials(
            session,
            record,
            values,
            definitions,
            {m.id: [default_interpretation(m)] for m in definitions.values()},
        )
        record.payload = {**record.payload, "materials": values, "bag": [v["id"] for v in values]}
        session.commit()
    root = f"/api/researches/{study['id']}"
    values = a.get(root).json()["materials"]
    response = a.post(
        root + "/plans",
        json=op(
            title="Language predictors",
            variables=values,
            definition={
                "y_id": y.id,
                "y_codes": {"0": 0, "1": 1},
                "society_collection_id": "unused",
            },
        ),
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    assert len(plan["definition"]["terms"]) == 12
    assert plan["definition"]["society_collection_id"] is None
    assert {t["variable_id"] for t in plan["definition"]["terms"]} == {x.id for x in xs}
    assert y.id not in {t["variable_id"] for t in plan["definition"]["terms"]}
    owner = a.get("/api/auth/me").json()["id"]
    reading = service.plan_reading(owner, study["id"], plan)
    assert reading["method_readiness"]["complete"], reading["method_readiness"]
    # Explicitly removed coefficients stay removed when the plan is resaved.
    definition_no_x = {**plan["definition"], "terms": []}
    changed = a.patch(
        root + "/plans/" + plan["id"],
        json=op(expected_version=plan["version"], **plan_content(plan, definition=definition_no_x)),
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["definition"]["terms"] == []
