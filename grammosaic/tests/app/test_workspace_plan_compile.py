"""Workspace compilation binds to the actual preparation; numerical work is not rerun."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.modeling.methods.additive_contracts import Specification
from grammosaic.research.materials import material_for
from tests.fixtures.relationships import clients as clients
from tests.fixtures.relationships import owned as owned
from tests.fixtures.relationships import saved as saved
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import op


def register_material(f, measurement, scope):
    material = material_for({"measurement": measurement, "name": measurement["id"], "scope": scope})
    with f.service.database.session() as session:
        record = f.service.owned(session, f.o.owner, f.o.research["id"])
        from grammosaic.research.measurement_interpretations import (
            adopt_materials,
        )

        origin = next(
            (m for m in record.payload["materials"] if m["measurement"]["id"] == measurement["id"]),
            None,
        )
        if origin is not None:
            adopt_materials(record, [material], origins={material["id"]: origin})
        else:
            from grammosaic.data.measurements.models import Category, ValueDomain
            from grammosaic.data.measurements.semantics import default_interpretation
            from tests.fixtures.measurements import adopt_frozen_materials
            from tests.fixtures.transforms import source_definition

            definition = source_definition(measurement["id"], object_kind=scope["kind"])
            definition.value_domain = ValueDomain(
                declared_scale="nominal",
                categories=[
                    Category(code="a", label="Present"),
                    Category(code="b", label="Absent"),
                ],
            )
            adopt_frozen_materials(
                session,
                record,
                [material],
                {definition.id: definition},
                {definition.id: [default_interpretation(definition)]},
            )
        record.payload = {**record.payload, "materials": [*record.payload["materials"], material]}
        session.commit()
    return material


@pytest.fixture
def editable(owned, monkeypatch):
    o = owned
    service = o.service.research
    monkeypatch.setattr(service.evidence, "measurements", lambda values: None)

    # Source description reads only; lifecycle checks still never prepare or fit.
    def read_variables(identities):
        return [
            SimpleNamespace(
                id=identity,
                values=SimpleNamespace(unit=None, codes=[]),
                value_semantics={
                    "entries": [{"code_id": code, "semantic": "substantive"} for code in ("a", "b")]
                },
            )
            for identity in identities
        ]

    monkeypatch.setattr(
        service.preparations.assets, "ready", lambda: SimpleNamespace(variables=read_variables)
    )
    design = design_from_specification(o.plan["specification"])
    design.pop("scope")
    variables = [
        {
            "id": "material-" + identity,
            "name": identity,
            "measurement": {"id": identity, "sha256": "synthetic"},
            "scope": {"kind": "language" if identity == design["y_id"] else "society"},
        }
        for identity in [design["y_id"], *(t["variable_id"] for t in design["terms"])]
    ]
    from grammosaic.research.objects import Material

    variables = [Material.model_validate(item).model_dump(mode="json") for item in variables]
    with service.database.session() as session:
        record = service.owned(session, o.owner, o.research["id"])
        record.payload = {**record.payload, "materials": variables}
        from grammosaic.app.storage import RelationshipJobRow
        from tests.fixtures.measurements import bind_frozen_preparation

        input_job = session.get(RelationshipJobRow, "input-job")
        directory = service.config.runtime_root / input_job.binding["directory"]
        metadata = json.loads((directory / "input.json").read_text())
        definitions = {v["id"]: v for v in json.loads((directory / "codebooks.json").read_text())}
        interpretations = {
            k: v["interpretations"] for k, v in metadata["measurement_readings"].items()
        }
        row = session.get(PreparationRow, o.plan["preparation"]["preparation_job_id"])
        bind_frozen_preparation(session, record, row, variables, definitions, interpretations)
        session.commit()
    root = f"/api/researches/{o.research['id']}"
    response = o.a.post(
        root + "/plans", json=op(title="Editable", variables=variables, definition=design)
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    with service.database.session() as session:
        record = service.owned(session, o.owner, o.research["id"])
        plan = {**plan, "preparation_job_id": o.plan["preparation"]["preparation_job_id"]}
        service.replace_plan(record, plan)
        session.commit()
    calls = []

    def bind(*args):
        # Stub only the scientific source binding. The actual save/receipt/ownership
        # path below runs against isolated SQLite and the existing no-fit fixture.
        calls.append(args)
        return SimpleNamespace(
            preparation=o.plan["preparation"],
            specification=Specification.model_validate(o.plan["specification"]),
        )

    monkeypatch.setattr(service.frozen_reviews, "bind_design", bind)
    return SimpleNamespace(o=o, service=service, plan=plan, root=root, calls=calls, bind=bind)


def test_compile_retry_preserves_original_after_edit(editable):
    f = editable
    path = f.root + "/plans/" + f.plan["id"]
    request = op(expected_version=1)
    response = f.o.a.post(path + "/compile", json=request)
    assert response.status_code == 200, response.text
    compiled = response.json()
    analysis = f.o.a.get(f.root).json()["analyses"][0]
    assert analysis["workspace_plan_ids"] == [f.plan["id"]]
    assert compiled["id"] in analysis["relationship_plan_ids"]
    assert compiled["preparation"] == f.o.plan["preparation"]
    assert compiled["workspace_plan"] == f.plan
    assert f.o.a.get(path).json()["analysis_plan_id"] == compiled["id"]
    changed = f.o.a.patch(
        path,
        json=op(
            expected_version=1,
            title="Different question",
            variables=f.plan["variables"],
            definition=f.plan["definition"],
            objective={"kind": "description", "focus_variable_ids": [], "detail": "Read overview"},
        ),
    ).json()
    assert changed["analysis_plan_id"] == compiled["id"]
    assert f.o.a.get(f.root).json()["analyses"] == [analysis]
    assert (
        f.o.service.plan(f.o.owner, f.o.research["id"], compiled["id"])["workspace_plan"] == f.plan
    )
    assert f.o.a.post(path + "/compile", json=request).json() == compiled
    assert f.o.a.get(path).json() == changed
    assert len(f.calls) == 1
    assert f.o.a.post(path + "/compile", json={**request, "expected_version": 2}).status_code == 409
    assert f.o.b.post(path + "/compile", json=op(expected_version=2)).status_code == 404
    assert not f.o.service.executor.calls


def test_compile_rejects_a_replaced_preparation_even_if_plan_text_unchanged(editable, monkeypatch):
    f = editable

    def changed_while_reading(*args):
        with f.service.database.session() as session:
            record = session.get(ResearchRecord, f.o.research["id"])
            f.service.replace_plan(record, {**f.plan, "preparation_job_id": "new-preparation"})
            session.commit()
        return f.bind(*args)

    monkeypatch.setattr(f.service.frozen_reviews, "bind_design", changed_while_reading)
    path = f.root + "/plans/" + f.plan["id"]
    response = f.o.a.post(path + "/compile", json=op(expected_version=1))
    assert response.status_code == 409, response.text
    current = f.o.a.get(path).json()
    assert current["preparation_job_id"] == "new-preparation"
    assert current["analysis_plan_id"] is None
    assert f.o.service.plans(f.o.owner, f.o.research["id"]) == [f.o.plan]


def test_concurrent_dependence_revisions_keep_original_frozen_work(editable):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from grammosaic.errors import StaleVersionError
    from grammosaic.research.objects import UpdateWorkspacePlanDependence

    f = editable
    path = f.root + "/plans/" + f.plan["id"]
    response = f.o.a.post(path + "/compile", json=op(expected_version=1))
    assert response.status_code == 200, response.text
    original = response.json()
    before = f.o.a.get(path).json()
    frozen = f.service.preparations.get(f.o.owner, f.o.research["id"], before["preparation_job_id"])
    barrier = Barrier(2)

    def revise(sigma):
        command = UpdateWorkspacePlanDependence(
            **op(
                plan_id=before["id"],
                expected_version=before["version"],
                updates=[{"field": "phylogeny", "value": {"sigma": sigma, "probability": 0.05}}],
            )
        )
        barrier.wait(timeout=10)
        try:
            return f.service.update_plan_dependence(f.o.owner, f.o.research["id"], command)
        except StaleVersionError:
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(revise, (7, 9)))
    assert results.count(None) == 1
    receipt = next(result for result in results if result is not None)
    assert receipt["previous_frozen_binding"] == {
        "preparation_job_id": before["preparation_job_id"],
        "analysis_plan_id": before["analysis_plan_id"],
    }
    assert receipt["changes"] == [
        {
            "field": "phylogeny",
            "before": before["definition"]["parameters"]["phylogeny"],
            "after": receipt["changes"][0]["after"],
        }
    ]
    assert receipt["changes"][0]["after"]["sigma"] in (7, 9)
    current = f.o.a.get(path).json()
    assert current == {
        **before,
        "version": before["version"] + 1,
        "analysis_plan_id": None,
        "definition": {
            **before["definition"],
            "parameters": {
                **before["definition"]["parameters"],
                "phylogeny": receipt["changes"][0]["after"],
            },
        },
    }
    assert f.o.service.plan(f.o.owner, f.o.research["id"], original["id"]) == original
    assert (
        f.service.preparations.get(f.o.owner, f.o.research["id"], before["preparation_job_id"])
        == frozen
    )
    assert original["id"] in f.o.a.get(f.root).json()["analyses"][0]["relationship_plan_ids"]
    assert not f.o.service.executor.calls


def test_linear_plan_routes_share_original_result_with_assistant_and_report(editable, monkeypatch):
    """Transport/lifecycle only: preparation and fit producers reuse synthetic assets."""
    from grammosaic.app.reports import read_report
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from tests.fixtures.relationship_start import saved_workers

    f, o = editable, editable.o
    path = f.root + "/plans/" + f.plan["id"]
    prepared = f.service.preparations.get(o.owner, o.research["id"], "preparation-job")
    requests = []

    def prepare(session, owner, research_id, command, *, request_digest, origin=None):
        requests.append(command)
        assert owner == o.owner and research_id == o.research["id"]
        return prepared, False

    monkeypatch.setattr(f.service.preparations.assets, "ready", lambda: None)
    monkeypatch.setattr(f.service.preparations, "create_in_session", prepare)
    response = o.a.post(
        path + "/prepare",
        json=op(
            expected_version=1,
        ),
    )
    assert response.status_code == 200, response.text
    assert requests[0].workspace_plan_id == f.plan["id"]
    assert requests[0].response_variable_id == f.plan["definition"]["y_id"]
    assert requests[0].society_collection_id == f.plan["definition"]["society_collection_id"]
    assert requests[0].variables == [
        variable["measurement"]["id"] for variable in f.plan["variables"]
    ]
    compiled_response = o.a.post(path + "/compile", json=op(expected_version=1))
    assert compiled_response.status_code == 200, compiled_response.text
    compiled = compiled_response.json()
    assert o.a.get(path).json()["analysis_plan_id"] == compiled["id"]

    saved_workers(o, monkeypatch)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(o.service, "calculate_ess", lambda *args: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *args: None
    )
    started = o.a.post(
        o.root + "/plans/" + compiled["id"] + "/start",
        json=op(
            expected_revision=compiled["revision"],
        ),
    )
    assert started.status_code == 200, started.text
    input_job = started.json()["job"]
    o.service.work(input_job["id"], 1)
    input_job = o.a.get(o.root + "/jobs/" + input_job["id"]).json()
    assert input_job["status"] == "ready"
    read_input = o.a.get(
        o.root + "/inputs/" + input_job["id"], params={"input_id": input_job["input_id"]}
    )
    assert read_input.status_code == 200, read_input.text
    assert read_input.json()["plan"]["id"] == compiled["id"]
    o.service.work(input_job["run_job_id"], 1)
    run = o.a.get(o.root + "/jobs/" + input_job["run_job_id"]).json()
    assert run["status"] == "succeeded"
    binding = {"input_id": run["input_id"], "content_result_id": run["content_result_id"]}
    read_result = o.a.get(o.root + "/results/" + run["result_handle"], params=binding)
    assert read_result.status_code == 200, read_result.text
    owned_result = read_result.json()
    assert owned_result["value"]["input"] == read_input.json()["value"]
    tools = ResearchTools(f.service, o.config)
    try:
        context = tools.begin(o.owner, o.research["id"])
        assistant = tools.call(context, "analysis.result", {"result_id": run["result_handle"]})
        assert assistant.status == "ok", assistant
        assert assistant.data["value"] == owned_result["value"]
        assert assistant.data["binding"]["analysis_plan"] == compiled["id"]
        assert assistant.data["binding"]["analysis_input_id"] == run["input_id"]
        assert assistant.data["binding"]["analysis_content_result_id"] == run["content_result_id"]
    finally:
        tools.close()
    report = o.a.post(f.root + "/report", json={"plan_id": f.plan["id"]})
    assert report.status_code == 200, report.text
    html = report.json()["html"]
    saved_report = read_report(f.service, o.owner, o.research["id"], report.json()["id"])
    assert saved_report.html == html
    assert [item.model_dump(mode="json") for item in saved_report.materials.results] == [
        {
            "kind": "result",
            "result_handle": run["result_handle"],
            **binding,
            "contrast_index": None,
            "family_comparison": None,
            "category_difference_selection": None,
        }
    ]
    assert [item.model_dump(mode="json") for item in saved_report.materials.result_views] == [
        owned_result["value"]
    ]
    assert "1 份实际完成" in html
    sample = owned_result["value"]["input"]["sample"]
    assert (
        f"最终纳入 {sample['languages']} 种语言、{sample['contributions']} 条社会贡献记录" in html
    )
    assert o.b.post(f.root + "/report", json={"plan_id": f.plan["id"]}).status_code == 404
    assert len(o.service.executor.calls) == 2


def test_partial_definition_adopts_starting_priors_but_unresolved_meaning_blocks_execution(
    editable,
):
    f = editable
    path = f.root + "/plans/" + f.plan["id"]
    partial = {
        "y_id": f.plan["definition"]["y_id"],
        "terms": [
            {"kind": "nominal", "variable_id": f.plan["definition"]["terms"][0]["variable_id"]}
        ],
        "parameters": {"phylogeny": {"sigma": 2.0, "probability": 0.05}},
        "intercept_prior": {"center": 2.0},
    }
    response = f.o.a.patch(
        path, json=op(expected_version=1, variables=f.plan["variables"], definition=partial)
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert f.o.a.get(path).json() == saved
    assert saved["definition"]["parameters"]["phylogeny"]["sigma"] == 2.0
    assert saved["definition"]["parameters"]["spatial"] is None
    assert saved["definition"]["terms"][0]["prior"]["pairwise_log_odds_sd"] == 1
    assert saved["definition"]["intercept_prior"] == {
        "version": "independent-gaussian-v1",
        "center": 2.0,
        "sd": 1.5,
    }
    assert f.o.a.post(path + "/compile", json=op(expected_version=2)).status_code == 409
    assert not f.calls and not f.o.service.executor.calls
    partial["terms"] = [
        {
            "kind": "continuous",
            "variable_id": f.plan["definition"]["terms"][0]["variable_id"],
            "scale": {"kind": "natural_unit", "reference": 3.0},
        }
    ]
    response = f.o.a.patch(
        path,
        json=op(expected_version=2, variables=f.plan["variables"], definition=partial),
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["definition"]["terms"][0]["scale"] == {
        "kind": "natural_unit",
        "reference": 3.0,
        "amount": None,
        "unit": None,
    }
    assert f.o.a.get(path).json() == saved
    assert f.o.a.post(path + "/compile", json=op(expected_version=3)).status_code == 409


@pytest.mark.parametrize("change", ["scope", "parameters", "hash", "y", "collection"])
def test_saved_selection_changes_detach_only_affected_execution_bindings(editable, change):
    f = editable
    path = f.root + "/plans/" + f.plan["id"]
    response = f.o.a.post(path + "/compile", json=op(expected_version=1))
    assert response.status_code == 200, response.text
    definition = deepcopy(f.plan["definition"])
    variables = list(f.plan["variables"])
    if change == "scope":
        source = variables[0]
        variables[0] = register_material(
            f, source["measurement"], {**source["scope"], "family_roots": ["new-family"]}
        )
    elif change == "parameters":
        definition["parameters"]["phylogeny"]["sigma"] += 0.5
    elif change == "hash":
        source = variables[0]
        variables[0] = register_material(
            f, {**source["measurement"], "sha256": "changed-identity"}, source["scope"]
        )
    elif change == "y":
        variables.append(
            register_material(
                f, {"id": "grambank:another", "sha256": "synthetic"}, {"kind": "language"}
            )
        )
        definition["y_id"] = "grambank:another"
    else:
        definition["society_collection_id"] = "another-collection"
    response = f.o.a.patch(
        path, json=op(expected_version=1, variables=variables, definition=definition)
    )
    assert response.status_code == 200, response.text
    current = response.json()
    assert current["analysis_plan_id"] is None
    assert current["preparation_job_id"] == (
        f.plan["preparation_job_id"] if change == "parameters" else None
    )
    # Original compiled inputs remain readable with their actual original choices.
    original = f.o.service.plans(f.o.owner, f.o.research["id"])[-1]
    assert original["specification"] == f.o.plan["specification"]
    assert original["workspace_plan"] == f.plan


def test_variable_removal_prunes_saved_roles_codes_and_goal_focus(editable):
    f = editable
    path = f.root + "/plans/" + f.plan["id"]
    response = f.o.a.patch(
        path,
        json=op(
            expected_version=1,
            variables=[],
            definition=f.plan["definition"],
            objective={
                "kind": "association",
                "focus_variable_ids": [v["measurement"]["id"] for v in f.plan["variables"]],
                "detail": "Keep question",
            },
        ),
    )
    assert response.status_code == 200, response.text
    current = response.json()
    assert current["definition"]["y_id"] is None
    assert current["definition"]["y_codes"] == {}
    assert current["definition"]["terms"] == []
    assert current["objective"]["focus_variable_ids"] == []
    assert current["objective"]["detail"] == "Keep question"


def test_adopting_another_x_enables_it_and_scope_preserves_other_choices(editable):
    f = editable
    path = f.root + "/plans/" + f.plan["id"]
    compiled = f.o.a.post(path + "/compile", json=op(expected_version=1))
    assert compiled.status_code == 200, compiled.text
    reserve = register_material(
        f, {"id": "dplace:reserve", "sha256": "synthetic"}, {"kind": "society"}
    )
    variables = [*f.plan["variables"], reserve]
    response = f.o.a.patch(
        path,
        json=op(expected_version=1, variables=variables, definition=f.plan["definition"]),
    )
    assert response.status_code == 200, response.text
    candidate_plan = response.json()
    assert candidate_plan["preparation_job_id"] is None
    assert candidate_plan["analysis_plan_id"] is None
    definition = candidate_plan["definition"]
    assert [term["variable_id"] for term in definition["terms"]] == [
        variables[1]["measurement"]["id"],
        "dplace:reserve",
    ]
    source = variables[0]
    variables[0] = register_material(
        f, source["measurement"], {**source["scope"], "family_roots": ["chosen-family"]}
    )
    response = f.o.a.patch(
        path, json=op(expected_version=2, variables=variables, definition=definition)
    )
    assert response.status_code == 200, response.text
    current = response.json()
    assert current["preparation_job_id"] is None
    assert current["analysis_plan_id"] is None
    assert current["variables"] == variables
    assert current["definition"] == definition
    assert current["definition"]["y_codes"] == f.plan["definition"]["y_codes"]
    assert current["definition"]["parameters"] == f.plan["definition"]["parameters"]
    assert current["scope"]["family_roots"] == ["chosen-family"]
    assert current["scope"]["society_areas"] == f.plan["scope"]["society_areas"]
    original = f.o.service.plan(f.o.owner, f.o.research["id"], compiled.json()["id"])
    assert original["preparation"] == f.o.plan["preparation"]
    assert original["workspace_plan"] == f.plan


def test_derived_material_and_compiled_scope_reach_original_binding(editable, monkeypatch):
    f, o = editable, editable.o
    identifier = "dplace:derived_grouped"
    measurement = {"id": identifier, "sha256": "saved-product"}
    definition = deepcopy(f.plan["definition"])
    definition["terms"][0]["variable_id"] = identifier
    original_y = f.plan["variables"][0]["measurement"]
    response_material = register_material(
        f,
        original_y,
        {"kind": "language", "family_roots": ["family"], "excluded_family_roots": ["excluded"]},
    )
    derived = register_material(
        f, measurement, {"kind": "society", "excluded_society_areas": ["Area"]}
    )
    monkeypatch.setattr(
        "grammosaic.research.material_scope.classification_nodes",
        lambda assets: {
            "family": {"ancestors": []},
            "excluded": {"ancestors": ["family"]},
            "lang0001": {"ancestors": ["family"]},
        },
    )
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda assets: {"Area"})
    compiled_scope = {
        "family_roots": None,
        "excluded_family_roots": None,
        "glottocodes": ["family", "lang0001"],
        "society_areas": None,
        "excluded_society_areas": ["Area"],
    }
    with f.service.database.session() as session:
        record = f.service.owned(session, o.owner, o.research["id"])
        record.payload = {
            **record.payload,
            "products": [
                {
                    "measurement": measurement,
                    "name": "Grouped X",
                    "input_variable_ids": ["dplace:X"],
                    "method": {"kind": "category_merge", "mapping": []},
                    "fixed_parameters": {},
                    "counts": {},
                    "estimation_scope": None,
                }
            ],
        }
        session.commit()
    path = f.root + "/plans/" + f.plan["id"]
    changed = o.a.patch(
        path,
        json=op(
            expected_version=1,
            title=f.plan["title"],
            variables=[response_material, derived],
            definition=definition,
        ),
    )
    assert changed.status_code == 200, changed.text
    plan = changed.json()
    binding = {
        **o.plan["preparation"],
        "preparation_job_id": "derived-preparation",
        "preparation_id": "derived-source",
        "source_preparation_id": "derived-source",
    }
    with f.service.database.session() as session:
        record = f.service.owned(session, o.owner, o.research["id"])
        original = session.get(PreparationRow, f.plan["preparation_job_id"])
        payload = {
            **original.payload,
            "id": binding["preparation_job_id"],
            "preparation_id": binding["preparation_id"],
            "source_preparation_id": binding["source_preparation_id"],
            "frozen_binding": {
                **original.payload["frozen_binding"],
                "source_preparation_id": binding["source_preparation_id"],
            },
            "input": {
                **original.payload["input"],
                "variables": [definition["y_id"], identifier],
                "response_variable_id": definition["y_id"],
                "measurements": [original_y, measurement],
            },
        }
        session.add(
            PreparationRow(
                id=binding["preparation_job_id"],
                research_id=o.research["id"],
                owner_id=o.owner,
                status="ready",
                generation=original.generation,
                payload=payload,
                binding=original.binding,
            )
        )
        f.service.replace_plan(
            record, {**plan, "preparation_job_id": binding["preparation_job_id"]}
        )
        from grammosaic.research.preparation_adoptions import freeze_preparation

        session.flush()
        row = session.get(PreparationRow, binding["preparation_job_id"])
        execution, _, _ = freeze_preparation(
            session, record, row.id, [response_material, derived], {"scope": compiled_scope}
        )
        row.payload = {
            **row.payload,
            "input": {**row.payload["input"], "execution_input": execution.model_dump(mode="json")},
        }
        session.commit()

    def bind(owner, research_id, job_id, request):
        assert (owner, research_id, job_id) == (
            o.owner,
            o.research["id"],
            binding["preparation_job_id"],
        )
        assert request.source_preparation_id == binding["source_preparation_id"]
        assert request.design.model_dump(mode="json") == {**definition, "scope": compiled_scope}
        spec = deepcopy(o.plan["specification"])
        term = spec["terms"][0]
        term["variable_id"] = identifier
        for source in [term["source"], *(level["source"] for level in term["levels"])]:
            source["source_preparation_id"] = binding["source_preparation_id"]
        spec["y_id"] = definition["y_id"]
        spec["source_preparation_id"] = binding["source_preparation_id"]
        spec["scope"] = compiled_scope
        return SimpleNamespace(
            preparation=binding, specification=Specification.model_validate(spec)
        )

    monkeypatch.setattr(f.service.frozen_reviews, "bind_design", bind)
    compiled = o.a.post(path + "/compile", json=op(expected_version=plan["version"]))
    assert compiled.status_code == 200, compiled.text
    assert compiled.json()["specification"]["terms"][0]["variable_id"] == identifier
    assert compiled.json()["preparation"] == binding
    assert compiled.json()["specification"]["scope"] == compiled_scope
    assert compiled.json()["workspace_plan"]["variables"] == [response_material, derived]
    assert not o.service.executor.calls


def test_compile_keeps_linked_preparation_after_current_interpretation_changes(editable):
    from grammosaic.data.measurements.models import Interpretation
    from grammosaic.research.measurement_interpretations import store_for

    f = editable
    with f.service.database.session() as session:
        store = store_for(session)
        material = f.plan["variables"][1]
        adoption = store.adoption(f.o.research["id"], material["id"])
        changed = Interpretation(
            id="changed-scientific-reading",
            measurement=adoption.measurement,
            research_id=f.o.research["id"],
            author="Researcher",
            statement="New scientific interpretation for subsequent work",
            basis="Expert correction",
        )
        store.adopt(
            adoption.model_copy(update={"interpretations": [store.save_interpretation(changed)]})
        )
        session.commit()
    response = f.o.a.post(
        f.root + "/plans/" + f.plan["id"] + "/compile", json=op(expected_version=1)
    )
    assert response.status_code == 200, response.text
    assert response.json()["preparation"] == f.o.plan["preparation"]
    assert len(f.calls) == 1
    original = f.o.a.get(
        f.o.root + "/results/saved-result",
        params={"input_id": f.o.input_id, "content_result_id": f.o.result_id},
    )
    assert original.status_code == 200, original.text
    assert original.json()["value"]["input"]["input_id"] == f.o.input_id


def test_compile_uses_original_frozen_scope_without_current_classification(editable, monkeypatch):
    f = editable
    monkeypatch.setattr(
        "grammosaic.research.material_scope.execution_scope",
        lambda *a: pytest.fail("Frozen preparation must not reread current classification"),
    )
    response = f.o.a.post(
        f.root + "/plans/" + f.plan["id"] + "/compile", json=op(expected_version=1)
    )
    assert response.status_code == 200, response.text
    assert f.calls[0][-1].design.scope.model_dump(mode="json") == f.plan["scope"]


def test_removing_x_from_model_detaches_input_even_when_material_is_retained(editable):
    f = editable
    path = f.root + "/plans/" + f.plan["id"]
    compiled = f.o.a.post(path + "/compile", json=op(expected_version=1))
    compiled.raise_for_status()
    definition = deepcopy(f.plan["definition"])
    assert definition["terms"]
    definition["terms"] = []
    assert definition["parameters"]["spatial"] is not None
    response = f.o.a.patch(
        path, json=op(expected_version=1, variables=f.plan["variables"], definition=definition)
    )
    response.raise_for_status()
    saved = response.json()
    assert saved["variables"] == f.plan["variables"]
    assert saved["definition"]["terms"] == []
    assert saved["definition"]["society_collection_id"] == f.plan["definition"]["society_collection_id"]
    assert saved["preparation_job_id"] is None
    assert saved["analysis_plan_id"] is None
    assert compiled.json()["id"] in {
        plan["id"] for plan in f.o.service.plans(f.o.owner, f.o.research["id"])
    }


def test_refreshing_only_an_unused_material_preserves_execution_and_direction(editable):
    from grammosaic.research.delegations import same_direction
    from grammosaic.research.materials import refresh_materials

    f = editable
    original = deepcopy(f.plan)
    unused = register_material(
        f, {"id": "dplace:unused", "sha256": "synthetic"}, {"kind": "society"}
    )
    original["variables"].append(unused)
    original["analysis_plan_id"] = f.o.plan["id"]
    with f.service.database.session() as session:
        record = f.service.owned(session, f.o.owner, f.o.research["id"])
        f.service.replace_plan(record, original)
        revised = {**unused, "scope": {**unused["scope"], "society_areas": ["A"]}}
        refresh_materials(record, [revised])
        updated = f.service.plan_from_record(record, original["id"])
        assert updated["variables"][-1] == revised
        assert updated["version"] == original["version"] + 1
        for field in ("scope", "preparation_job_id", "analysis_plan_id"):
            assert updated[field] == original[field]
        assert same_direction(record, {"plan": original})
