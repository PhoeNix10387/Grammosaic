"""Explicit preparation variables and plan snapshots do not replace the research bag."""

from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.research.objects import Material, WorkspacePlan
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.fixture
def preparation(clients, monkeypatch):
    a, b, _ = clients
    research = a.post("/api/researches", json=op()).json()
    service = a.app.state.preparations
    cards = {
        identifier: {"sha256": "original"}
        for identifier in ["grambank:Y", "grambank:Z", "dplace:X", "dplace:W"]
    }
    monkeypatch.setattr(service.research.evidence, "cards", cards)
    from tests.fixtures.measurements import preparation_foundation

    preparation_foundation(service, monkeypatch)
    monkeypatch.setattr(
        "grammosaic.research.material_scope.classification_nodes",
        lambda assets: {
            "F": {"ancestors": []},
            "branch": {"ancestors": ["F"]},
            "l1": {"ancestors": ["F", "branch"]},
        },
    )
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda assets: {"A"})
    queued = []
    monkeypatch.setattr(service, "dispatch", queued.append)
    return NS(
        a=a,
        b=b,
        research=research,
        service=service,
        queued=queued,
        root=f"/api/researches/{research['id']}",
    )


def materials(f, measurements, scopes=None):
    values = [
        Material(
            id="material-" + m["id"],
            name=m["id"],
            measurement=m,
            scope=(scopes or {}).get(
                m["id"], {"kind": "language" if m["id"].startswith("grambank:") else "society"}
            ),
        ).model_dump(mode="json")
        for m in measurements
    ]
    with f.service.database.session() as session:
        row = session.get(ResearchRecord, f.research["id"])
        row.payload = {**row.payload, "materials": values}
        from grammosaic.app.storage import TransformRow
        from grammosaic.data.exploration.types import TransformProduct
        from grammosaic.data.measurements.semantics import default_interpretation
        from grammosaic.data.measurements.store import content_reference
        from grammosaic.research.measurement_interpretations import (
            SourceMeasurementReading,
            adopt_materials,
            product_reading,
            register_product,
        )
        from tests.fixtures.transforms import source_definition

        readings = {}
        for material in values:
            identifier = material["measurement"]["id"]
            saved = session.get(TransformRow, identifier)
            if saved is not None:
                product = register_product(
                    session, row, TransformProduct.model_validate(saved.payload)
                )
                readings[identifier] = product_reading(product)
            else:
                definition = source_definition(identifier, object_kind=material["scope"]["kind"])
                interpretation = default_interpretation(definition)
                readings[identifier] = SourceMeasurementReading(
                    measurement=definition,
                    measurement_ref=content_reference(definition),
                    interpretations=[interpretation],
                    interpretation_refs=[content_reference(interpretation)],
                )
        adopt_materials(row, values, readings=readings)
        session.commit()
    return values


def request_body(x="dplace:X", **extra):
    return op(variables=["grambank:Y", x], response_variable_id="grambank:Y", **extra)


def test_explicit_adopted_materials_need_no_plan_and_freeze_actual_measurements(preparation):
    f = preparation
    materials(f, [{"id": v, "sha256": "original"} for v in ("grambank:Y", "dplace:X")])
    before = f.a.get(f.root).json()
    assert before["bag"] == []
    body = request_body()
    response = f.a.post(f.root + "/preparations/current", json=body)
    assert response.status_code == 200, response.text
    job = response.json()
    assert job["input"]["measurements"] == [
        {"id": identifier, "sha256": "original"} for identifier in body["variables"]
    ]
    assert "workspace_plan_id" not in job["input"]
    assert "workspace_plan_version" not in job["input"]
    assert f.a.get(f.root).json() == before
    assert f.a.post(f.root + "/preparations/current", json=body).json() == job
    assert len(f.queued) == 1


def test_other_preparations_queue_without_stopping_existing_generation(preparation):
    f = preparation
    materials(f, [{"id": v, "sha256": "original"} for v in ("grambank:Y", "dplace:X", "dplace:W")])
    first = f.a.post(f.root + "/preparations/current", json=request_body()).json()
    assert f.service._phase(first["id"], 1, "Preparing")
    response = f.a.post(f.root + "/preparations/current", json=request_body("dplace:W"))
    assert response.status_code == 200, response.text
    previous = f.a.get(f.root + "/preparations/" + first["id"]).json()
    assert previous["status"] == "running" and previous["generation"] == 1
    assert response.json()["id"] != first["id"] and len(f.queued) == 2


def test_plan_binding_freezes_version_question_and_actual_variables(preparation):
    f = preparation
    plan = WorkspacePlan(
        id="workspace-plan",
        title="Alternative",
        question="Plan question",
        version=3,
        variables=materials(
            f, [{"id": v, "sha256": "original"} for v in ["grambank:Y", "dplace:X"]]
        ),
        scope=None,
        definition={
            "y_id": "grambank:Y",
            "terms": [{"variable_id": "dplace:X", "kind": "nominal"}],
        },
    ).model_dump(mode="json")
    with f.service.database.session() as session:
        row = session.get(ResearchRecord, f.research["id"])
        row.payload = {
            **row.payload,
            "plans": [plan],
            "bag": [],
        }
        session.commit()
    response = f.a.post(
        f.root + "/preparations/current", json=request_body(workspace_plan_id=plan["id"])
    )
    assert response.status_code == 200, response.text
    job = response.json()
    original = deepcopy(job["input"])
    assert original["workspace_plan_id"] == plan["id"]
    assert original["workspace_plan_version"] == 3 and original["question"] == "Plan question"
    assert [m["id"] for m in original["measurements"]] == ["grambank:Y", "dplace:X"]
    with f.service.database.session() as session:
        row = session.get(ResearchRecord, f.research["id"])
        changed = {**plan, "version": 4, "question": "Changed later", "variables": []}
        row.payload = {**row.payload, "plans": [changed]}
        session.commit()
    assert f.a.get(f.root + "/preparations/" + job["id"]).json()["input"] == original
    assert f.service._phase(job["id"], 1, "Ready", status="ready")


def test_owner_operation_and_stop_generation_still_bound(preparation):
    f = preparation
    materials(f, [{"id": v, "sha256": "original"} for v in ("grambank:Y", "dplace:X")])
    body = request_body()
    assert f.b.post(f.root + "/preparations/current", json=body).status_code == 404
    assert not f.queued
    job = f.a.post(f.root + "/preparations/current", json=body).json()
    changed = {**body, "variables": ["grambank:Y", "dplace:W"]}
    assert f.a.post(f.root + "/preparations/current", json=changed).status_code == 409
    response = f.a.post(
        f.root + "/preparations/" + job["id"] + "/stop", json=op(expected_generation=1)
    )
    assert response.status_code == 200, response.text
    assert not f.service._phase(job["id"], 1, "Late result", status="ready")
    with f.service.database.session() as session:
        assert session.get(PreparationRow, job["id"]).generation == 2


@pytest.mark.parametrize(
    "patch",
    [
        {"variables": ["grambank:Y", "grambank:Y"]},
        {"variables": ["grambank:Y", "dplace:absent"]},
        {"variables": ["grambank:Y", "grambank:Z"]},
        {"society_collection_id": "WRONG"},
        {"workspace_plan_id": "absent"},
    ],
)
def test_invalid_preparation_does_not_mutate_research_or_queue(preparation, patch):
    f = preparation
    before = f.a.get(f.root).json()
    response = f.a.post(f.root + "/preparations/current", json={**request_body(), **patch})
    assert response.status_code in {400, 404, 409, 422}, response.text
    assert f.a.get(f.root).json() == before and not f.queued


def test_workspace_prepare_attaches_before_dispatch_and_retry_keeps_original(preparation):
    f = preparation
    variables = materials(f, [{"id": v, "sha256": "original"} for v in ("grambank:Y", "dplace:X")])
    plan = f.a.post(
        f.root + "/plans",
        json=op(
            title="Plan A",
            variables=variables,
            definition={"y_id": "grambank:Y", "society_collection_id": "EA"},
        ),
    ).json()
    base = f.root + "/plans/" + plan["id"]
    request = op(expected_version=1)
    response = f.a.post(base + "/prepare", json=request)
    assert response.status_code == 200, response.text
    job = response.json()
    assert f.a.get(base).json()["preparation_job_id"] == job["id"]
    assert f.queued == [job]
    assert job["input"]["workspace_plan_id"] == plan["id"]
    changed = f.a.patch(
        base, json=op(title="New variables", expected_version=1, variables=variables[:1])
    ).json()
    assert changed["preparation_job_id"] is None
    assert f.a.post(base + "/prepare", json=request).json() == job
    assert f.a.get(base).json() == changed
    assert len(f.queued) == 1
    assert (
        f.a.post(base + "/prepare", json={**request, "society_collection_id": "EA"}).status_code
        == 422
    )
    assert (
        f.a.post(
            base + "/prepare", json={**request, "operation_id": op()["operation_id"]}
        ).status_code
        == 409
    )
    assert f.service._phase(job["id"], 1, "Ready", status="ready")
    assert f.a.get(base).json() == changed


def test_derived_plan_preparation_freezes_saved_product_and_collection(preparation):
    from grammosaic.app.storage import TransformRow
    from tests.fixtures.transforms import product

    f = preparation
    value = product(research_id=f.research["id"])
    measurement = {"id": value.variable_id, "sha256": "saved-product"}
    with f.service.database.session() as session:
        row = session.get(ResearchRecord, f.research["id"])
        row.payload = {
            **row.payload,
            "products": [
                {
                    "measurement": measurement,
                    "name": "Saved log X",
                    "input_variable_ids": ["dplace:X"],
                    "method": {"kind": "numeric", "function": "ln"},
                    "fixed_parameters": value.fixed_parameters,
                    "counts": value.counts,
                    "estimation_scope": None,
                }
            ],
        }
        session.add(
            TransformRow(
                variable_id=value.variable_id,
                research_id=row.id,
                payload=value.model_dump(mode="json"),
            )
        )
        session.commit()
    selected = materials(
        f,
        [{"id": "grambank:Y", "sha256": "original"}, measurement],
        {
            "grambank:Y": {
                "kind": "language",
                "excluded_family_roots": ["F"],
            },
            value.variable_id: {"kind": "society", "excluded_society_areas": ["A"]},
        },
    )
    plan_response = f.a.post(
        f.root + "/plans",
        json=op(title="Derived plan", variables=selected, definition={"y_id": "grambank:Y"}),
    )
    assert plan_response.status_code == 200, plan_response.text
    plan = plan_response.json()
    url = f.root + "/plans/" + plan["id"] + "/prepare"
    command = op(expected_version=plan["version"])
    response = f.a.post(url, json=command)
    assert response.status_code == 200, response.text
    job = response.json()
    assert job["input"]["variables"] == ["grambank:Y", value.variable_id]
    assert job["input"]["measurements"][1] == measurement
    assert job["input"]["society_collection_id"] == "EA"
    with f.service.database.session() as session:
        queued = session.get(PreparationRow, job["id"])
        assert queued.binding["products"][value.variable_id] == value.model_dump(mode="json")
    assert f.a.post(url, json=command).json() == job
    assert len(f.queued) == 1
    assert f.b.post(url, json=command).status_code == 404


@pytest.mark.parametrize("stale_active", [False, True])
def test_preparation_validates_only_active_saved_measurements_once(
    preparation, monkeypatch, stale_active
):
    from grammosaic.errors import ConflictError

    f = preparation
    chosen = materials(
        f,
        [
            {"id": "grambank:Y", "sha256": "stale" if stale_active else "original"},
            {"id": "dplace:X", "sha256": "original"},
            {"id": "dplace:W", "sha256": "retired-inactive"},
        ],
    )
    plan = WorkspacePlan(
        id="selected-plan",
        title="Active subset",
        version=1,
        scope=None,
        variables=chosen,
        definition={
            "y_id": "grambank:Y",
            "terms": [{"variable_id": "dplace:X", "kind": "nominal"}],
        },
    ).model_dump(mode="json")
    with f.service.database.session() as session:
        row = session.get(ResearchRecord, f.research["id"])
        row.payload = {**row.payload, "plans": [plan]}
        session.commit()
    checks = []

    def validate(values):
        checks.append(values)
        if any(m["sha256"] != "original" for m in values):
            raise ConflictError("Changed measurement")

    monkeypatch.setattr(f.service.research.evidence, "measurements", validate)
    response = f.a.post(
        f.root + "/preparations/current", json=request_body(workspace_plan_id=plan["id"])
    )
    assert response.status_code == (409 if stale_active else 200), response.text
    assert checks == [[m["measurement"] for m in chosen[:2]]]
    assert len(f.queued) == (0 if stale_active else 1)


def test_preparation_requires_actual_adoption_and_never_chooses_between_scopes(preparation):
    f = preparation
    assert f.a.post(f.root + "/preparations/current", json=request_body()).status_code == 400
    selected = materials(f, [{"id": v, "sha256": "original"} for v in ("grambank:Y", "dplace:X")])
    from grammosaic.research.measurement_interpretations import adopt_materials

    with f.service.database.session() as session:
        row = session.get(ResearchRecord, f.research["id"])
        alternative = {
            **selected[1],
            "id": "other-x",
            "scope": {**selected[1]["scope"], "excluded_society_areas": ["A"]},
        }
        adopt_materials(row, [alternative], origins={alternative["id"]: selected[1]})
        row.payload = {**row.payload, "materials": [*selected, alternative]}
        session.commit()
    assert f.a.post(f.root + "/preparations/current", json=request_body()).status_code == 400
    response = f.a.post(
        f.root + "/preparations/current",
        json=request_body(material_ids=[m["id"] for m in selected]),
    )
    assert response.status_code == 200, response.text
    assert [a["material_id"] for a in response.json()["input"]["execution_input"]["materials"]] == [
        m["id"] for m in selected
    ]


def test_queued_preparation_keeps_meaning_and_scope_after_current_material_changes(preparation):
    f = preparation
    selected = materials(f, [{"id": v, "sha256": "original"} for v in ("grambank:Y", "dplace:X")])
    old = f.a.post(f.root + "/preparations/current", json=request_body()).json()
    with f.service.database.session() as session:
        queued = session.get(PreparationRow, old["id"])
        frozen_binding = deepcopy(queued.binding)
    url = f.root + "/materials/" + selected[1]["id"] + "/interpretation"
    current = f.a.get(url)
    current.raise_for_status()
    correction = f.a.put(url, json={
        "measurement": current.json()["measurement_ref"],
        "expected_interpretations": current.json()["interpretation_refs"],
        "statement": "Changed research meaning",
        "basis": "Expert correction",
    })
    correction.raise_for_status()
    prepared = f.a.post(f.root + "/preparations/current", json=request_body())
    prepared.raise_for_status()
    fresh = prepared.json()
    assert (
        fresh["input"]["execution_input"]["materials"]
        != old["input"]["execution_input"]["materials"]
    )
    with f.service.database.session() as session:
        queued = session.get(PreparationRow, old["id"])
        assert queued.binding == frozen_binding
        assert queued.payload["input"] == old["input"]
    assert f.a.get(f.root + "/preparations/" + old["id"]).json()["input"] == old["input"]


def test_preparation_freezes_classification_branch_as_exact_language_scope(preparation):
    f = preparation
    materials(
        f,
        [{"id": v, "sha256": "original"} for v in ("grambank:Y", "dplace:X")],
        {"grambank:Y": {"kind": "language", "family_roots": ["branch"]}},
    )
    response = f.a.post(f.root + "/preparations/current", json=request_body())
    assert response.status_code == 200, response.text
    execution = response.json()["input"]["execution_input"]
    assert execution["materials"][0]["scope"]["family_roots"] == ["branch"]
    assert execution["parameters"]["scope"]["family_roots"] is None
    assert execution["parameters"]["scope"]["glottocodes"] == ["branch", "l1"]
