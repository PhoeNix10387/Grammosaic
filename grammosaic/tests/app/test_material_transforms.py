"""Direct processing publishes scoped materials and preserves actual inputs."""

from types import SimpleNamespace

from tests.fixtures.measurements import install_definitions
from tests.fixtures.transforms import product, source_definition
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def adopt_originals(client, root, values, monkeypatch):
    service = client.app.state.research
    names = {value["measurement"]["id"]: value["name"] for value in values}
    definitions = {
        value["measurement"]["id"]: source_definition(
            value["measurement"]["id"], value["name"], value["scope"]["kind"]
        )
        for value in values
    }
    install_definitions(service, monkeypatch, definitions)
    monkeypatch.setattr(
        service.evidence, "card", lambda identity: dict(parameter=dict(Name=names[identity]))
    )
    response = client.post(
        root + "/bag", json=dict(variables=[value["measurement"] for value in values])
    )
    assert response.status_code == 200, response.text
    return response.json()["materials"]


def draft(identity="draft:x", areas=None):
    return dict(
        id=identity,
        measurement=dict(id="dplace:X", sha256="fixture"),
        name="X",
        scope=dict(kind="society", society_areas=areas, excluded_society_areas=[]),
    )


def test_reduction_component_keeps_original_input_materials(clients, monkeypatch):
    from grammosaic.data.exploration.types import ReductionFit

    client, _, _ = clients
    service = client.app.state.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    monkeypatch.setattr(
        service,
        "exploration_assets",
        lambda: SimpleNamespace(
            connections=SimpleNamespace(areas=lambda: [{"Area": "A"}, {"Area": "B"}])
        ),
    )
    root = "/api/researches/" + create(client)["id"]
    first, second = draft(areas=["A"]), draft("draft:x2", areas=["A"])
    second["measurement"] = dict(id="dplace:X2", sha256="fixture2")
    initial = adopt_originals(client, root, [first, second], monkeypatch)
    response = client.post(
        root + "/materials/scope",
        json=op(material_ids=[item["id"] for item in initial], scope=first["scope"]),
    )
    assert response.status_code == 200, response.text
    inputs = response.json()["materials"]

    def fit(_, __, request, *, calculation_id, **kwargs):
        return ReductionFit(
            id=calculation_id,
            request=request,
            read_assets_id="synthetic",
            input_definitions=[
                kwargs["measurement_definitions"][identity]
                for identity in request.input_variable_ids
            ],
            source_variable_ids=request.input_variable_ids,
            fixed_parameters={},
            estimation_members=[],
            counts={},
            components=[
                dict(
                    index=1,
                    name="PC1",
                    eigenvalue=1,
                    explained_ratio=1,
                    cumulative_ratio=1,
                    coefficients=[],
                )
            ],
            scores=[],
            observations=[],
            operation_chain=[],
        )

    monkeypatch.setattr("grammosaic.data.exploration.reductions.fit_reduction", fit)
    response = client.post(
        root + "/materials/transform",
        json=op(
            input_variable_ids=[item["id"] for item in inputs],
            method=dict(kind="reduction", algorithm="pca"),
        ),
    )
    assert response.status_code == 200, response.text
    result = response.json()
    calculation = result["reduction"]
    draft_url = root + "/processing-drafts"
    page = {
        "id": "components",
        "mode": "transform",
        "title": "保留成分",
        "material_ids": [item["id"] for item in inputs],
        "draft": {
            "input_materials": inputs,
            "reductionId": calculation["id"],
            "transform": {"method": calculation["method"], "estimation_basis": "common_sample"},
            "selected_components": [1],
        },
    }
    response = client.put(draft_url, json=op(page=page))
    assert response.status_code == 200, response.text
    saved = response.json()["page"]
    assert client.get(root).json()["processing_drafts"] == [saved]
    for changes in (
        {"selected_components": [2]},
        {"selected_components": [1, 1]},
        {"reductionId": None},
        {"transform": {"method": {"kind": "numeric", "function": "ln"}}},
        {"input_materials": initial},
    ):
        invalid = {**saved, "draft": {**saved["draft"], **changes}}
        assert client.put(draft_url, json=op(page=invalid)).status_code == 400
    assert client.get(root).json()["processing_drafts"] == [saved]
    monkeypatch.setattr(
        "grammosaic.data.exploration.reductions.component_product",
        lambda calculation, index, variable_id: product(
            variable_id, research_id=root.rsplit("/", 1)[-1], inputs=calculation.input_definitions
        ).model_copy(
            update={
                "command": product(
                    variable_id,
                    research_id=root.rsplit("/", 1)[-1],
                    inputs=calculation.input_definitions,
                ).command.model_copy(update={"scope": calculation.request.scope})
            }
        ),
    )
    url = root + "/reductions/" + calculation["id"] + "/materials"
    command = op(components=[1])
    response = client.post(url, json=command)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["products"][0]["input_materials"] == calculation["input_materials"]
    assert result["materials"][0]["scope"] == first["scope"]
    assert client.post(url, json=command).json() == result
    assert client.post(url, json=op(components=[1])).json() == result


def test_direct_transform_and_scope_preserve_draft_and_saved_inputs(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    monkeypatch.setattr(
        service,
        "exploration_assets",
        lambda: SimpleNamespace(
            connections=SimpleNamespace(areas=lambda: [{"Area": "A"}, {"Area": "B"}])
        ),
    )
    root = "/api/researches/" + create(client)["id"]
    original = adopt_originals(client, root, [draft()], monkeypatch)[0]
    page = {
        "id": "unfinished", "title": "Other edit", "mode": "transform",
        "material_ids": [original["id"]], "draft": {"editor": "unfinished"},
    }
    saved_page = client.put(root + "/processing-drafts", json=op(page=page)).json()["page"]
    scoped_request = op(
        material_ids=[original["id"]],
        scope=dict(kind="society", society_areas=["A"], excluded_society_areas=[]),
    )
    response = client.post(root + "/materials/scope", json=scoped_request)
    assert response.status_code == 200, response.text
    scoped = response.json()["materials"][0]
    assert scoped["id"] == original["id"]
    assert scoped["adoption"] != original["adoption"]
    assert client.post(root + "/materials/scope", json=scoped_request).json() == response.json()
    calls = []

    def process(_, __, command, **kwargs):
        calls.append(command)
        return product(
            command.output_variable_id,
            research_id=kwargs["research_id"],
            inputs=[
                kwargs["measurement_definitions"][identity]
                for identity in command.input_variable_ids
            ],
        ).model_copy(
            update={
                "command": command,
                "input_variable_ids": command.input_variable_ids,
                "counts": {"estimation": 7},
                "fixed_parameters": {"synthetic": 3},
            }
        )

    monkeypatch.setattr("grammosaic.data.exploration.transforms.execute_transform", process)
    command = op(input_variable_ids=[scoped["id"]], method=dict(kind="numeric", function="ln"))
    response = client.post(root + "/materials/transform", json=command)
    assert response.status_code == 200, response.text
    result = response.json()
    assert calls[0].scope.society_areas == ["A"]
    assert calls[0].input_variable_ids == ["dplace:X"]
    assert result["material"]["scope"] == scoped["scope"]
    assert result["product"]["fixed_parameters"] == {"synthetic": 3}
    assert result["product"]["counts"] == {"estimation": 7}
    assert client.post(root + "/materials/transform", json=command).json() == result
    assert len(calls) == 1
    saved = client.get(root).json()
    assert saved["processing_drafts"] == [saved_page]
    assert {original["id"], scoped["id"], result["material"]["id"]} <= {
        item["id"] for item in saved["materials"]
    }
    page = {
        "id": "log", "title": "Log", "material_ids": [scoped["id"]],
        "mode": "transform", "draft": {"output_material_id": result["material"]["id"]},
    }
    client.put(root + "/processing-drafts", json=op(page=page)).raise_for_status()
    view = {
        **saved["view"],
        "center": "processing",
        "open_processing_ids": ["log"],
        "active_processing_id": "log",
    }
    command = op(expected_version=saved["view_version"], view=view)
    client.put(root + "/view", json=command).raise_for_status()
    restored = client.get(root).json()
    output = restored["processing_drafts"][0]["draft"]["output_material_id"]
    assert output == result["material"]["id"]
    assert saved_page in restored["processing_drafts"]
    assert len(calls) == 1
    from grammosaic.storage.workspace import ResearchRecord

    with service.database.session() as session:
        owner = session.get(ResearchRecord, restored["id"]).owner_id
    _, inputs, products = service.exploration_parameters(
        owner, restored["id"], {"variables": [output]}
    )
    (material, reading), = inputs
    assert reading.measurement.id == result["product"]["measurement"]["id"]
    assert reading.measurement.id in products
    assert material["adoption"] == result["material"]["adoption"]
    assert material["scope"]["society_areas"] == ["A"]


def test_processing_drafts_live_outside_the_view(clients, monkeypatch):
    client, other, _ = clients
    service = client.app.state.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    study = create(client)
    root = "/api/researches/" + study["id"]
    material = adopt_originals(client, root, [draft()], monkeypatch)[0]
    pages = [
        {
            "id": "transform",
            "title": "Log",
            "material_ids": [material["id"]],
            "mode": "transform",
            "draft": {
                "transform": {"method": {"kind": "numeric", "function": "ln"}},
                "editor": "unfinished",
            },
        },
        {
            "id": "scope",
            "title": "Area",
            "material_ids": [material["id"]],
            "mode": "scope",
            "draft": {"scopes": {"society": draft(areas=["A"])["scope"]}},
        },
    ]
    for page in pages:
        client.put(root + "/processing-drafts", json=op(page=page)).raise_for_status()
    view = {
        **study["view"],
        "center": "processing",
        "open_processing_ids": ["transform"],
        "active_processing_id": "transform",
    }
    command = op(expected_version=study["view_version"], view=view)
    assert client.put(root + "/view", json=command).status_code == 200
    assert (
        other.put(
            root + "/view", json=op(**{k: command[k] for k in ("view", "expected_version")})
        ).status_code
        == 404
    )
    current = client.get(root).json()
    saved = {page["id"]: page["draft"] for page in current["processing_drafts"]}
    assert saved["transform"]["editor"] == "unfinished"
    assert saved["scope"]["scopes"]["society"]["society_areas"] == ["A"]
    assert current["view"]["open_processing_ids"] == ["transform"]
    assert "processing_pages" not in current["view"]
    assert (
        client.put(
            root + "/view", json=op(expected_version=study["view_version"], view=view)
        ).status_code
        == 409
    )
    invalid = {**pages[0], "id": "unavailable", "material_ids": ["unknown"]}
    assert (
        client.put(root + "/processing-drafts", json=op(page=invalid)).status_code
        == 409
    )
