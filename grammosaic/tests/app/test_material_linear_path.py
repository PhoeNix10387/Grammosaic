"""HTTP material lifecycle with synthetic processing, preparation and input/run producers.

This checks identity/scope transport and isolation, not numerical or scientific validity.
New scoped jobs get new synthetic artifacts; original saved evidence is never relabelled.
"""

import json
from copy import deepcopy
from types import SimpleNamespace

from grammosaic.app.storage import PreparationRow, RelationshipJobRow
from grammosaic.modeling.methods import additive_service
from grammosaic.modeling.methods.additive_contracts import Specification
from tests.fixtures.measurements import install_definitions
from tests.fixtures.relationships import clients as clients  # noqa: F401
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.relationships import saved as saved  # noqa: F401
from tests.fixtures.transforms import product, source_definition
from tests.fixtures.workspace import op


def checked(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_saved_scoped_material_reaches_synthetic_input_and_run_without_rebinding_old_result(
    owned, monkeypatch
):
    o = owned
    research = o.service.research
    root = f"/api/researches/{o.research['id']}"
    old_binding = dict(input_id=o.input_id, content_result_id=o.result_id)
    original = checked(o.a.get(o.root + "/results/saved-result", params=old_binding))
    monkeypatch.setattr(
        "grammosaic.research.material_scope.classification_nodes",
        lambda _: {
            "family-a": {"ancestors": []},
            "lang-a": {"ancestors": ["family-a"]},
            "family-b": {"ancestors": []},
        },
    )
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"Area A", "Area B"})
    monkeypatch.setattr(research.evidence, "measurements", lambda _: None)
    monkeypatch.setattr(
        research.evidence, "card", lambda identity: dict(parameter=dict(Name=identity))
    )
    definitions = {
        "grambank:Y": source_definition("grambank:Y", "Synthetic Y", "language"),
        "dplace:X0": source_definition("dplace:X0", "Synthetic X", "society"),
    }
    install_definitions(research, monkeypatch, definitions)

    # Original source measurements enter the shelf without a model role.
    measurements = [
        dict(id="grambank:Y", sha256="synthetic-y"),
        dict(id="dplace:X0", sha256="synthetic-x"),
    ]
    added = checked(o.a.post(root + "/bag", json=dict(variables=measurements)))
    materials = {item["id"]: item for item in added["materials"]}
    language, society = [materials[identifier] for identifier in added["bag"]]
    language_scope = dict(kind="language", family_roots=["family-a"], excluded_family_roots=[])
    society_scope = dict(kind="society", society_areas=["Area A"], excluded_society_areas=[])
    scoped_y, scoped_society = [
        checked(
            o.a.post(root + "/materials/scope", json=op(material_ids=[material["id"]], scope=scope))
        )["materials"][0]
        for material, scope in ((language, language_scope), (society, society_scope))
    ]

    calls = []
    monkeypatch.setattr(research.preparations.assets, "ready", lambda: None)

    def process(_, __, command, **kwargs):
        calls.append(command)
        value = product(
            command.output_variable_id,
            research_id=kwargs["research_id"],
            inputs=[
                kwargs["measurement_definitions"][identity]
                for identity in command.input_variable_ids
            ],
        )
        return value.model_copy(
            update={"command": command, "input_variable_ids": command.input_variable_ids}
        )

    monkeypatch.setattr("grammosaic.data.exploration.transforms.execute_transform", process)
    generated = checked(
        o.a.post(
            root + "/materials/transform",
            json=op(
                input_variable_ids=[scoped_society["id"]],
                method=dict(kind="numeric", function="ln"),
            ),
        )
    )
    assert calls[0].input_variable_ids == ["dplace:X0"]
    assert calls[0].scope.society_areas == ["Area A"]
    assert calls[0].scope.family_roots is None
    scoped_x = generated["material"]
    assert scoped_y["scope"] == language_scope
    assert scoped_x["scope"] == society_scope
    derived_id = scoped_x["measurement"]["id"]

    # Use a complete continuous synthetic specification, with fixed known choices.
    old_spec = deepcopy(o.plan["specification"])
    old_spec.update(
        source_preparation_id="scoped-source",
        y_id="grambank:Y",
        scope=dict(family_roots=None, glottocodes=["family-a", "lang-a"], society_areas=["Area A"]),
    )
    old_spec["terms"] = [
        dict(
            variable_id=derived_id,
            kind="continuous",
            source_declared_type="continuous",
            source=dict(
                source_preparation_id="scoped-source",
                artifact="preparation",
                pointer="/variables/derived",
            ),
            representation_reason="Synthetic linear path",
            transform="identity",
            unit="ln(source)",
            scale=dict(kind="language_weighted_sd"),
            prior=dict(version="independent-gaussian-v1", center=0, sd=1),
        )
    ]
    specification = Specification.model_validate(old_spec)
    definition = {
        key: value
        for key, value in specification.model_dump(mode="json").items()
        if key
        in {"y_id", "y_codes", "society_collection_id", "terms", "intercept_prior", "parameters"}
    }
    definition["terms"] = [
        {
            k: v
            for k, v in term.items()
            if k
            in {
                "variable_id",
                "kind",
                "representation_reason",
                "transform",
                "unit",
                "scale",
                "prior",
            }
        }
        for term in definition["terms"]
    ]
    plan = checked(
        o.a.post(root + "/plans", json=op(variables=[scoped_y, scoped_x], definition=definition))
    )
    assert plan["scope"]["family_roots"] == ["family-a"]
    assert plan["scope"]["society_areas"] == ["Area A"]
    assert plan["definition"]["y_id"] == "grambank:Y"
    assert plan["definition"]["terms"][0]["variable_id"] == derived_id

    prepared_template = o.service.preparations.get(o.owner, o.research["id"], "preparation-job")
    requests = []
    preparation_binding = dict(
        preparation_job_id="scoped-preparation",
        preparation_id="scoped-source",
        source_preparation_id="scoped-source",
        catalog_context_id="scoped-catalog",
    )

    def prepare(session, owner, research_id, command, *, request_digest, origin=None):
        requests.append(command)
        payload = {
            **deepcopy(prepared_template),
            **{k: v for k, v in preparation_binding.items() if k != "preparation_job_id"},
            "id": "scoped-preparation",
        }
        payload["frozen_binding"].update(
            source_preparation_id="scoped-source", catalog_context_id="scoped-catalog"
        )
        payload["input"].update(
            variables=command.variables,
            response_variable_id=command.response_variable_id,
            society_collection_id=command.society_collection_id,
        )
        from grammosaic.research.preparation_adoptions import freeze_preparation

        record = research.owned(session, owner, research_id)
        execution, _, _ = freeze_preparation(
            session,
            record,
            payload["id"],
            [scoped_y, scoped_x],
            parameters={"scope": old_spec["scope"]},
        )
        payload["input"]["execution_input"] = execution.model_dump(mode="json")
        session.add(
            PreparationRow(
                id=payload["id"],
                research_id=research_id,
                owner_id=owner,
                status="ready",
                generation=1,
                payload=payload,
                binding=dict(
                    ordinary="scoped-synthetic-source", catalog="scoped-synthetic-catalog"
                ),
            )
        )
        return payload, False

    monkeypatch.setattr(research.preparations, "create_in_session", prepare)
    path = root + "/plans/" + plan["id"]
    checked(o.a.post(path + "/prepare", json=op(expected_version=plan["version"])))
    assert requests[0].variables == ["grambank:Y", derived_id]
    assert requests[0].workspace_plan_id == plan["id"]

    def bind(owner, research_id, job, command):
        assert command.design.scope.family_roots is None
        assert command.design.scope.glottocodes == ["family-a", "lang-a"]
        assert command.design.scope.society_areas == ["Area A"]
        assert command.design.terms[0].variable_id == derived_id
        return SimpleNamespace(preparation=preparation_binding, specification=specification)

    monkeypatch.setattr(research.frozen_reviews, "bind_design", bind)
    compiled = checked(o.a.post(path + "/compile", json=op(expected_version=plan["version"])))
    started = checked(
        o.a.post(
            o.root + "/plans/" + compiled["id"] + "/start",
            json=op(expected_revision=compiled["revision"]),
        )
    )
    input_job = started["job"]
    with o.service.database.session() as session:
        row = session.get(RelationshipJobRow, input_job["id"])
        assert row.binding["plan"]["workspace_plan"]["variables"] == [scoped_y, scoped_x]
        assert row.binding["plan"]["specification"] == specification.model_dump(mode="json")
        assert row.payload["run_requested"] is True

    # Producers/readers below are synthetic transport substitutes, not numerical work.

    produced = {}
    original_input_reader = additive_service.read_input_view
    original_result_reader = additive_service.read_result_view
    monkeypatch.setattr(
        "grammosaic.data.samples.frozen_review.FrozenPreparationReader.open",
        lambda *a, **k: SimpleNamespace(
            binding=lambda: SimpleNamespace(catalog_context_id="scoped-catalog")
        ),
    )

    def prepare_input(source, catalog, spec, directory, **kwargs):
        assert spec == specification.model_dump(mode="json")
        assert kwargs["stop_requested"]() is False
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_text(json.dumps(dict(id="synthetic-scoped-input")))
        produced[str(directory)] = dict(
            input_id="synthetic-scoped-input",
            contract=spec["version"],
            specification=deepcopy(spec),
            bindings=dict(
                source_preparation_id="scoped-source", catalog_context_id="scoped-catalog"
            ),
        )

    def read_input(directory, **kwargs):
        return (
            produced[str(directory)]
            if str(directory) in produced
            else original_input_reader(directory, **kwargs)
        )

    def run_input(source, directory, **kwargs):
        assert kwargs["expected_input_id"] == "synthetic-scoped-input"
        assert produced[str(source)]["specification"] == specification.model_dump(mode="json")
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_text(json.dumps(dict(id="synthetic-scoped-result")))
        produced[str(directory)] = dict(
            result_id="synthetic-scoped-result", input_id="synthetic-scoped-input"
        )

    monkeypatch.setattr(additive_service, "prepare_saved", prepare_input)
    monkeypatch.setattr(additive_service, "read_input_view", read_input)
    monkeypatch.setattr(additive_service, "fit_saved", run_input)
    monkeypatch.setattr(
        additive_service,
        "read_result_view",
        lambda source, directory, **kw: (
            produced[str(directory)]
            if str(directory) in produced
            else original_result_reader(source, directory, **kw)
        ),
    )
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *a, **kw: None,
    )
    monkeypatch.setattr(o.service, "calculate_ess", lambda *a: None)
    monkeypatch.setattr("grammosaic.modeling.methods.loo.calculate_loo", lambda *a, **kw: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *a: None
    )
    o.service.work(input_job["id"], 1)
    ready = checked(o.a.get(o.root + "/jobs/" + input_job["id"]))
    assert ready["status"] == "ready", ready
    o.service.work(ready["run_job_id"], 1)
    run = checked(o.a.get(o.root + "/jobs/" + ready["run_job_id"]))
    assert run["status"] == "succeeded", run
    assert run["input_id"] == "synthetic-scoped-input"
    assert run["content_result_id"] == "synthetic-scoped-result"

    # A new scope variation leaves saved plans and old results bound to their original inputs.
    checked(
        o.a.post(
            root + "/materials/scope",
            json=op(
                material_ids=[language["id"]],
                save_as_new=True,
                scope={**language_scope, "family_roots": ["family-b"]},
            ),
        )
    )
    assert checked(o.a.get(path))["variables"] == [scoped_y, scoped_x]
    assert checked(o.a.get(o.root + "/results/saved-result", params=old_binding)) == original
