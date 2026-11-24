"""Scoped trial materials and independent plans; miniature sources, never a fit."""

from grammosaic.app.storage import PreparationRow
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import specification
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.measurements import bind_frozen_preparation, install_definitions
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op, plan_content, publish_trial, seed_trial, trial_item


def setup_plan(f, monkeypatch):
    service = f.a.app.state.relationships.research
    descriptions = {v.description.id: v.description for v in f.source.variables}
    install_definitions(service, monkeypatch, descriptions)
    monkeypatch.setattr(
        service.relationships.executor,
        "submit",
        lambda *args: (_ for _ in ()).throw(AssertionError("No execution in trial checks")),
    )
    design = design_from_specification(specification())
    variables = [
        {"id": identity, "sha256": "synthetic-original"}
        for identity in [design["y_id"], *[term["variable_id"] for term in design["terms"]]]
    ]
    root = f"/api/researches/{f.research['id']}"
    selected = f.a.post(root + "/bag", json={"variables": variables})
    assert selected.status_code == 200, selected.text
    with service.database.session() as session:
        record = service.owned(session, f.owner, f.research["id"])
        materials = selected.json()["materials"]
        f.payload = bind_frozen_preparation(
            session,
            record,
            session.get(PreparationRow, f.payload["id"]),
            materials,
            f.reader.header.measurements,
            f.reader.header.interpretations,
        )
        record.payload = {**record.payload, "materials": materials}
        session.commit()
    response = f.a.post(
        root + "/plans",
        json=op(
            title="Explicit target",
            question="Keep the original question",
            variables=f.a.get(root).json()["materials"],
            definition={k: v for k, v in design.items() if k != "scope"},
            objective={
                "kind": "description",
                "focus_variable_ids": [variables[0]["id"]],
                "detail": "Retain goal",
            },
            outputs={
                "interpretation_scale": "log_odds",
                "pairwise_contrasts": False,
                "prior_predictive": False,
                "posterior_predictive": True,
                "ess": False,
            },
        ),
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    with service.database.session() as session:
        record = service.owned(session, f.owner, f.research["id"])
        plan = {**plan, "preparation_job_id": f.payload["id"]}
        service.replace_plan(record, plan)
        session.commit()
    return root, plan, design, variables


def test_saved_trial_materials_preserve_plan_until_independent_selection(frozen, monkeypatch):
    f = frozen
    root, plan, original, variables = setup_plan(f, monkeypatch)
    item = trial_item(variables[1])
    term = {**original["terms"][0], "kind": "ordinal", "ordered_code_ids": ["b", "a"]}
    trial = seed_trial(f.a, root, variables=[item], focus={"variable_ids": [item["id"]]})
    published = publish_trial(f.a, root, trial)
    assert published["plans"] == [plan]
    assert f.b.get(root + "/trial").status_code == 404
    result = f.a.patch(
        root + "/plans/" + plan["id"],
        json=op(
            expected_version=plan["version"],
            **plan_content(plan, definition={**plan["definition"], "terms": [term]}),
        ),
    )
    assert result.status_code == 200, result.text
    chosen = result.json()
    assert chosen["definition"]["terms"] == [term]
    assert chosen["definition"]["parameters"] == original["parameters"]
    compiled = f.a.post(
        root + "/plans/" + plan["id"] + "/compile", json=op(expected_version=chosen["version"])
    )
    assert compiled.status_code == 200, compiled.text
    assert compiled.json()["specification"]["terms"][0]["ordered_code_ids"] == ["b", "a"]
    stale = f.a.post(root + "/trial/discard", json=op(expected_trial_version=trial["version"] + 1))
    assert stale.status_code == 409
    discarded = f.a.post(root + "/trial/discard", json=op(expected_trial_version=trial["version"]))
    assert discarded.status_code == 200
    assert discarded.json()["plans"] == [f.a.get(root + "/plans/" + plan["id"]).json()]
    assert discarded.json()["materials"] == published["materials"]


def test_transform_saved_owned_reused_and_does_not_adopt(frozen, monkeypatch):
    f = frozen
    root, plan, _, variables = setup_plan(f, monkeypatch)
    before = f.a.get(root).json()
    material = next(item for item in before["materials"] if item["measurement"] == variables[1])
    calls = []

    def process(
        assets,
        catalog,
        command,
        *,
        products,
        measurement_definitions,
        interpretations,
        research_id,
        category_selections,
    ):
        calls.append(command)
        from tests.fixtures.transforms import product as synthetic_product

        product = synthetic_product(
            variable_id=command.output_variable_id,
            assets_id="synthetic-only",
            research_id=research_id,
            inputs=[measurement_definitions[identity] for identity in command.input_variable_ids],
        )
        return type(product).model_validate(
            {
                **product.model_dump(mode="json"),
                "command": command.model_dump(mode="json"),
                "fixed_parameters": command.method.model_dump(exclude={"kind"}),
            }
        )

    monkeypatch.setattr("grammosaic.data.exploration.transforms.execute_transform", process)
    command = op(
        input_variable_ids=[material["id"]],
        method={"kind": "affine", "multiplier": 0.1, "unit": "tens"},
    )
    response = f.a.post(root + "/materials/transform", json=command)
    assert response.status_code == 200, response.text
    result = response.json()
    product = result["product"]
    identifier = product["measurement"]["id"]
    study = f.a.get(root).json()
    assert result["material"] in study["materials"]
    assert study["plans"] == [plan]
    assert study["trial"] is None
    assert f.a.post(root + "/materials/transform", json=command).json() == result
    assert len(calls) == 1
    read = f.a.get(root + "/transforms/" + identifier)
    assert read.status_code == 200, read.text
    assert read.json()["fixed_parameters"] == product["fixed_parameters"]
    assert f.a.get(root + "/transforms/" + identifier).json() == read.json()
    assert f.b.get(root + "/transforms/" + identifier).status_code == 404
    assert f.a.get(root).json()["products"] == [product]

    def edit_while_processing(*args, **kwargs):
        current = f.a.get(root).json()
        view = {
            **current["view"],
            "processing_pages": [
                {
                    "id": "other-draft",
                    "title": "Other draft",
                    "material_ids": [material["id"]],
                    "mode": "transform",
                    "draft": {"editor": "incomplete"},
                }
            ],
        }
        changed = f.a.put(
            root + "/view", json=op(expected_version=current["view_version"], view=view)
        )
        assert changed.status_code == 200, changed.text
        return process(*args, **kwargs)

    monkeypatch.setattr(
        "grammosaic.data.exploration.transforms.execute_transform", edit_while_processing
    )
    response = f.a.post(
        root + "/materials/transform",
        json=op(**{key: value for key, value in command.items() if key != "operation_id"}),
    )
    assert response.status_code == 200, response.text
    later = f.a.get(root).json()
    assert len(later["products"]) == 2
    assert later["view"]["processing_pages"][0]["draft"]["editor"] == "incomplete"
    assert later["plans"] == [plan]
