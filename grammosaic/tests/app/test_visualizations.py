"""Saved domain views keep original populations without executing code or fitting."""

from copy import deepcopy

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.data.exploration import explore_data
from grammosaic.errors import ConflictError
from grammosaic.research.discussion_contracts import VisualizationReference
from grammosaic.research.materials import material_for
from grammosaic.research.visualizations import CreateVisualization
from grammosaic.research.visualizations import create as create_view
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.data.exploration import exploration as exploration  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def saved(clients, exploration, monkeypatch):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.research
    materials = [
        material_for(
            dict(
                measurement=dict(id=identity, sha256="fixture"),
                name=identity,
                scope=dict(kind="society" if identity.startswith("dplace:") else "language"),
            )
        )
        for identity in ["dplace:X1", "grambank:Y1"]
    ]
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        record.payload = {**record.payload, "materials": materials}
        session.commit()
    data = explore_data(
        *exploration,
        dict(variables=["dplace:X1", "grambank:Y1"], sample_variables=["dplace:X1", "grambank:Y1"]),
        full_population=True,
    )
    calls = []

    def read(owner, research_id, query, **kwargs):
        calls.append((query, kwargs))
        return data

    monkeypatch.setattr(service, "read_exploration", read)
    return client, service, research, materials, data, calls


def test_create_list_read_and_frozen_original_selection(saved, clients):
    client, service, research, materials, data, calls = saved
    root = f"/api/researches/{research['id']}"
    command = dict(
        operation_id="view-once",
        title="Coverage",
        material_ids=[m["id"] for m in materials],
        society_collection_id="sample",
    )
    original_research = client.get(root).json()
    response = client.post(root + "/visualizations", json=command)
    assert response.status_code == 200, response.text
    value = response.json()
    _, stranger, _ = clients
    for path in ["/visualizations", "/visualizations/" + value["id"]]:
        assert stranger.get(root + path).status_code == 404
    assert value["materials"] == materials
    assert value["data"] == data.model_dump(mode="json")
    assert calls[0][1] == {"full_population": True}
    assert calls[0][0].sample_variables == command["material_ids"]
    assert calls[0][0].society_collection_id == "sample"
    assert client.post(root + "/visualizations", json=command).json() == value
    assert len(calls) == 1
    summaries = client.get(root + "/visualizations").json()
    assert [v["id"] for v in summaries] == [value["id"]]
    assert "data" not in summaries[0]
    from grammosaic.research.visualizations import saved_reading

    opening = saved_reading(service, _owner(service, research), research["id"], value["id"])
    assert opening["material_ids"] == command["material_ids"]
    assert (
        opening["whole_view_sample"]["common_units"] == value["data"]["descriptive"]["common_units"]
    )
    assert "observations" not in opening
    keys = list(dict.fromkeys(row.object_key for row in data.observations))
    request = VisualizationReference(visualization_id=value["id"], object_keys=keys, reading="map")
    frozen = freeze_reference(service, _owner(service, research), research["id"], request)
    assert frozen["members"]["observations"] == value["data"]["observations"]
    assert frozen["sample"]["sample_variables"] == data.descriptive.sample_variables
    assert frozen["members"]["sample"] is None  # Summary already belongs to the saved view.
    assert frozen["members"]["sample_sites"] == [
        site.model_dump(mode="json") for site in data.descriptive.sample_sites
    ]
    linked_site = next(site for site in data.descriptive.sample_sites if site.society_key)
    selected_connection = freeze_reference(
        service,
        _owner(service, research),
        research["id"],
        request.model_copy(update={"object_keys": linked_site.object_keys}),
    )
    assert selected_connection["members"]["object_keys"] == linked_site.object_keys
    assert selected_connection["members"]["sample_sites"] == [linked_site.model_dump(mode="json")]
    assert selected_connection["members"]["observations"] == [
        row.model_dump(mode="json")
        for row in data.observations
        if row.object_key in linked_site.object_keys
    ]
    assert len({row["object_key"] for row in frozen["members"]["observations"]}) == len(keys)
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        changed = deepcopy(record.payload)
        changed["materials"][0]["name"] = "Later name"
        record.payload = changed
        session.commit()
    drawing = client.get(root + "/visualizations/" + value["id"]).json()
    from grammosaic.research.visualizations import Visualization
    from grammosaic.research.visualizations import drawing as plot

    assert drawing == plot(Visualization.model_validate(value)).model_dump(mode="json")
    assert len(drawing["data"]["observations"]) == len(data.observations)
    assert all("raw_record" not in row for row in drawing["data"]["observations"])
    detail_url = root + "/visualizations/" + value["id"] + "/observations"
    object_key = linked_site.language_key or linked_site.society_key
    rows = client.get(detail_url, params={"object_key": object_key}).json()
    related_keys = {object_key}
    for site in data.descriptive.sample_sites:
        if site.language_key == object_key:
            related_keys.update(site.object_keys)
    assert rows == [
        r.model_dump(mode="json") for r in data.observations if r.object_key in related_keys
    ]
    assert (
        stranger.get(detail_url, params={"object_key": linked_site.language_key}).status_code == 404
    )
    assert client.get(detail_url, params={"object_key": "absent"}).status_code == 404
    current = client.get(root).json()
    for field in ["analyses", "bag"]:
        assert current[field] == original_research[field]
    assert len(calls) == 1
    other = create(client)
    assert (
        client.get(f"/api/researches/{other['id']}/visualizations/{value['id']}").status_code == 404
    )
    with pytest.raises(ConflictError):
        freeze_reference(
            service,
            _owner(service, research),
            research["id"],
            request.model_copy(update={"object_keys": ["unknown"]}),
        )


def _owner(service, research):
    with service.database.session() as session:
        return session.get(ResearchRecord, research["id"]).owner_id


def test_coverage_cell_http_discussion_and_return_use_the_saved_population(saved):
    client, service, research, materials, data, calls = saved
    root = f"/api/researches/{research['id']}"
    view = client.post(
        root + "/visualizations",
        json={
            "operation_id": "grouped-coverage",
            "title": "群体覆盖",
            "material_ids": [m["id"] for m in materials],
            "view": "missing",
        },
    ).json()
    dimension = next(d for d in data.descriptive.grouped_coverage if d.dimension == "family")
    group = dimension.rows[0]
    cell = next(c for c in group.cells if c.variable_id is None)
    coverage = dict(
        dimension="family", group_key=group.key, column_id=None, variable_id=None, status="usable"
    )
    request = dict(
        kind="visualization", visualization_id=view["id"], reading="missing", coverage=coverage
    )
    response = client.post(root + "/references/read", json=request)
    assert response.status_code == 200, response.text
    snapshot = response.json()
    members = snapshot["members"]
    assert members["coverage"] == dict(
        selection={**coverage, "column_id": None},
        group_label=group.label,
        unit="language",
        count=cell.usable_count,
    )
    assert members["sample_sites"] == [
        data.descriptive.sample_sites[i].model_dump(mode="json") for i in cell.usable_site_indices
    ]
    assert snapshot["sample"]["candidate_units"] == data.descriptive.candidate_units
    current = client.get(root).json()
    position = {
        **request,
        "scroll": 0,
        "object_keys": members["object_keys"] or None,
        "observation_material_id": None,
        "selection_label": None,
    }
    returned = client.put(
        root + "/continuity",
        json={
            "operation_id": "return-coverage",
            "expected_view_version": current["view_version"],
            "continuity": {"reading": position, "return_to": None},
        },
    )
    assert returned.status_code == 200, returned.text
    assert client.get(root + "/continuity").json()["value"]["reading"] == position
    assert len(calls) == 1  # Grouping and returning only read saved facts.


def test_unknown_material_and_late_task_cannot_write(saved, monkeypatch):
    client, service, research, materials, data, calls = saved
    command = CreateVisualization(
        operation_id="late", title="Coverage", material_ids=[m["id"] for m in materials]
    )
    owner = _owner(service, research)
    root = f"/api/researches/{research['id']}"
    assert (
        client.post(
            root + "/visualizations",
            json={**command.model_dump(), "material_ids": ["draft:unknown"]},
        ).status_code
        == 409
    )
    original = service.read_exploration
    stopped = False

    def check(*args):
        if stopped:
            raise ConflictError("stopped")

    def read(*args, **kwargs):
        nonlocal stopped
        result = original(*args, **kwargs)
        stopped = True
        return result

    monkeypatch.setattr(service, "check_task", check)
    monkeypatch.setattr(service, "read_exploration", read)
    with pytest.raises(ConflictError, match="stopped"):
        create_view(service, owner, research["id"], command, task_context=object())
    assert client.get(root + "/visualizations").json() == []


def test_material_changed_during_read_is_not_saved(saved, monkeypatch):
    client, service, research, materials, data, calls = saved
    root = f"/api/researches/{research['id']}"
    command = CreateVisualization(
        operation_id="changed", title="Coverage", material_ids=[m["id"] for m in materials]
    )

    def read(*args, **kwargs):
        with service.database.session() as session:
            record = session.get(ResearchRecord, research["id"])
            changed = deepcopy(record.payload)
            changed["materials"][0]["measurement"]["sha256"] = "different"
            record.payload = changed
            session.commit()
        return data

    monkeypatch.setattr(service, "read_exploration", read)
    with pytest.raises(ConflictError, match="原材料已改变"):
        create_view(service, _owner(service, research), research["id"], command)
    assert client.get(root + "/visualizations").json() == []


def test_agent_create_read_and_attached_objects_share_original_data(saved, clients):
    from grammosaic.app.evidence.navigation_contracts import NavigationRequest
    from grammosaic.assistant.tasks.actions import read_discussion
    from grammosaic.assistant.tasks.autoresearch import permitted
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
    from grammosaic.assistant.workflows.tool_feedback import compact

    client, service, research, materials, data, calls = saved
    owner = _owner(service, research)
    store = client.app.state.assistant.store
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id="show-domain-view",
            expected_version=research["version"],
            question="显示所选材料的共同样本、地图和语系分布",
        ),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    key = data.observations[0].object_key
    other_key = next(row.object_key for row in data.observations if row.object_key != key)

    def persist(result):
        assert store.write(
            task["id"], task["generation"], "tool_completed", {"tool": result.tool},
            artifact=result.model_dump(mode="json"),
        )

    def products():
        return store.get(owner, research["id"], task["id"], include_products=True)["products"]

    tools = ResearchTools(service, clients[2])
    try:
        ctx = tools.begin(owner, research["id"])
        ctx.task_id, ctx.task_generation = task["id"], task["generation"]
        agent = ResearchAgent(
            tools,
            ctx,
            TaskRequirements(
                allowed_tools=[],
                discoverable_tools=sorted(permitted(tools.tools, None)),
            ),
        )
        agent.activate("workbench")
        agent.activate("workbench", "visualization")
        agent.open_tools(["workspace.visualize", "workspace.visualization.read"])
        functions, _, dispatch = agent.native_surface()
        assert {"workspace__visualize", "workspace__visualization__read"} <= dispatch.keys()
        native = next(f for f in functions if f["name"] == "workspace__visualize")
        assert "operation_id" not in native["parameters"]["properties"]
        assert "initial_object_keys" in native["parameters"]["properties"]
        result = tools.call(
            ctx,
            "workspace.visualize",
            {
                "operation_id": "tool-view",
                "title": "共同覆盖",
                "material_ids": [item["id"] for item in materials],
                "view": "linked",
                "initial_object_keys": [key],
            },
        )
        assert result.status == "ok", result
        view = result.data["value"]
        assert view["initial_object_keys"] == view["reference"]["object_keys"] == [key]
        persist(result)
        assert [p["target"]["visualization_reading"]["object_keys"] for p in products()] == [[key]]
        assert view["sample"]["common_units"] == data.descriptive.common_units
        assert "observations" not in view and "data" not in view
        whole = tools.call(
            ctx,
            "workspace.visualization.read",
            {
                "visualization_id": view["id"],
            },
        )
        assert whole.status == "ok", whole
        original = whole.data["value"]
        assert original["materials"] == materials
        assert original["sample"] == view["sample"]
        assert original["members"] is None
        persist(whole)
        assert len(products()) == 1
        delivered = tools.call(ctx, "workspace.visualization.read", {
            "visualization_id": view["id"], "reading": "phylogeny",
            "object_keys": [other_key], "deliver": True,
        })
        assert delivered.status == "ok", delivered
        persist(delivered)
        persist(delivered)
        assert {tuple(p["target"]["visualization_reading"]["object_keys"]) for p in products()} == {
            (key,), (other_key,),
        }
        listed = next(item for item in store.list(owner, research["id"]) if item["id"] == task["id"])
        assert listed["products"] == products()
        assert len(listed["products"]) == 2
        navigation = client.app.state.navigation.resolve(
            owner, research["id"], NavigationRequest(task_id=task["id"], reference=delivered.result_ref),
        )
        assert navigation["target"]["reading"] == "phylogeny"
        assert navigation["target"]["object_keys"] == [other_key]
        for mode, keys in (
            ("map", [key, other_key]), ("map", [other_key, key]),
            ("phylogeny", [key, other_key]),
        ):
            result = tools.call(ctx, "workspace.visualization.read", {
                "visualization_id": view["id"], "reading": mode,
                "object_keys": keys, "deliver": True,
            })
            assert result.status == "ok", result
            persist(result)
        paired = [item for item in products()
                  if len(item["target"]["visualization_reading"]["object_keys"]) == 2]
        assert len(paired) == 2
        assert {item["label"].split("｜")[0] for item in paired} == {"地图", "谱系"}
        assert all(item["target"]["visualization_reading"]["object_keys"] == [key, other_key]
                   for item in paired)
        group = data.descriptive.grouped_coverage[0].rows[0]
        coverage = dict(
            dimension="family", group_key=group.key, variable_id=None, status="candidate"
        )
        selected = tools.call(
            ctx,
            "workspace.visualization.read",
            {"visualization_id": view["id"], "coverage": coverage},
        )
        assert selected.status == "ok", selected
        assert selected.data["value"]["members"]["coverage"] == dict(
            selection={**coverage, "column_id": None},
            group_label=group.label,
            unit="language",
            count=group.candidate_count,
        )
        assert selected.data["value"]["members"]["sample_sites"] == [
            data.descriptive.sample_sites[index].model_dump(mode="json")
            for index in group.candidate_site_indices
        ]
        request = VisualizationReference(
            visualization_id=view["id"],
            object_keys=[key],
            reading="phylogeny",
        )
        discussion = store.command(
            owner,
            research["id"],
            "start",
            StartTask(
                operation_id="discuss-original",
                expected_version=research["version"],
                question="这条语言的归类需要核查",
                references=[request],
            ),
        )
        ctx.references = discussion["references"]
        receipt, = read_discussion(tools, ctx)
        observed = compact(receipt)["data"]
        assert observed["object_key"] == key and observed["selected_objects"] == 1
        expected = [row.model_dump(mode="json") for row in data.observations if row.object_key == key]
        assert [row.get("value") for row in observed["observations"]] == [row.get("value") for row in expected]
        assert "raw_record" not in str(observed) and "materials" not in observed
        args = observed["members_read"]["arguments"]
        members = tools.call(ctx, "evidence.result", args)
        assert members.data["value"]["observations"] == expected
        assert receipt["data"]["value"]["materials"] == materials
        assert observed["query_counts"]["common_units"] == view["sample"]["common_units"]
        from grammosaic.assistant.tasks.object_readings import object_readings

        screen_ctx = tools.begin(owner, research["id"])
        pattern, = object_readings(service, screen_ctx, {
            "kind": "visualization", "visualization_id": view["id"], "missing_pattern": {},
        })
        assert pattern["read"]["arguments"]["missing_pattern"] == []
        pattern_receipt = tools.call(screen_ctx, "workspace.visualization.read", pattern["read"]["arguments"])
        assert pattern_receipt.status == "ok", pattern_receipt
        assert compact(pattern_receipt.model_dump(mode="json"))["data"]["selected_missing_pattern"] == pattern["selected_missing_pattern"]
        directory = tools.call(ctx, "workspace.read", {})
        assert directory.status == "ok", directory
        listed = compact(directory.model_dump(mode="json"))["data"]["visualizations"]
        assert listed[0]["id"] == view["id"]
        assert len(calls) == 1
        from grammosaic.storage.workspace import TaskRow

        with service.database.session() as session:
            row = session.get(TaskRow, task["id"])
            row.generation += 1
            session.commit()
        assert not store.write(
            task["id"], task["generation"], "tool_completed", {"tool": delivered.tool},
            artifact=delivered.model_dump(mode="json"),
        )
        assert products() == []
        assert not next(item for item in store.list(owner, research["id"]) if item["id"] == task["id"])["products"]
    finally:
        tools.close()


def test_empty_initial_highlight_opens_the_whole_view(saved):
    client, _, research, materials, _, _ = saved
    response = client.post(f"/api/researches/{research['id']}/visualizations", json={
        "operation_id": "unselected", "title": "Whole view",
        "material_ids": [m["id"] for m in materials], "initial_object_keys": [],
    })
    response.raise_for_status()
    assert response.json()["initial_object_keys"] is None


def test_initial_highlight_must_belong_to_saved_view(saved):
    client, _, research, materials, _, _ = saved
    root = f"/api/researches/{research['id']}/visualizations"
    response = client.post(root, json={
        "operation_id": "invalid-initial-highlight", "title": "Invalid highlight",
        "material_ids": [m["id"] for m in materials],
        "initial_object_keys": ["another-population"],
    })
    assert response.status_code == 409, response.text
    assert client.get(root).json() == []


@pytest.mark.parametrize(
    "tool", ["workspace.visualize", "workspace.visualization.read", "workspace.reference"]
)
def test_visualization_evidence_navigates_and_preserves_continuity(saved, tool):
    from uuid import uuid4

    from grammosaic.research.visualizations import summary
    from grammosaic.storage.workspace import ArtifactRow, TaskRow

    client, service, research, materials, data, calls = saved
    root = f"/api/researches/{research['id']}"
    owner = _owner(service, research)
    view = create_view(
        service,
        owner,
        research["id"],
        CreateVisualization(
            operation_id="navigation",
            title="Coverage",
            view="missing",
            material_ids=[item["id"] for item in materials],
        ),
    )
    key = data.observations[0].object_key
    request = VisualizationReference(visualization_id=view.id, object_keys=[key], reading="map")
    if tool == "workspace.visualize":
        value = {
            **summary(view).model_dump(mode="json"),
            "reference": request.model_dump(mode="json"),
            "sample": {},
        }
    else:
        value = freeze_reference(service, owner, research["id"], request)
    task_id = str(uuid4())
    artifact = dict(
        tool=tool,
        research_id=research["id"],
        status="ok",
        result_ref="original-view",
        data={"value": value},
    )
    with service.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=research["id"],
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={"input": {"id": research["id"], "view": {}}, "result": {}},
            )
        )
        session.flush()
        session.add(ArtifactRow(task_id=task_id, ref="original-view", payload=artifact))
        session.commit()
    from grammosaic.app.evidence.navigation_contracts import NavigationRequest

    result = client.app.state.navigation.resolve(
        owner, research["id"], NavigationRequest(task_id=task_id, reference="original-view")
    )
    target = result["target"]
    assert target == dict(
        kind="visualization",
        visualization_id=view.id,
        reading="map",
        object_keys=[key],
        coverage=None,
        observation_material_id=None,
        selection_label=None,
        scroll=0,
    )
    current = client.get(root).json()
    command = dict(
        operation_id=str(uuid4()),
        expected_view_version=current["view_version"],
        continuity={"reading": target, "return_to": None},
    )
    response = client.put(root + "/continuity", json=command)
    assert response.status_code == 200, response.text
    assert client.get(root + "/continuity").json()["value"]["reading"] == target
    command.update(operation_id=str(uuid4()), expected_view_version=response.json()["view_version"])
    command["continuity"]["reading"] = {**target, "object_keys": ["unavailable"]}
    assert client.put(root + "/continuity", json=command).status_code == 409
    other = create(client)
    command.update(operation_id=str(uuid4()), expected_view_version=other["view_version"])
    command["continuity"]["reading"] = target
    assert client.put(f"/api/researches/{other['id']}/continuity", json=command).status_code == 404
    assert len(calls) == 1


def test_explicit_analysis_keeps_independent_exploration_separate(saved):
    client, service, research, materials, data, calls = saved
    root = f"/api/researches/{research['id']}"
    independent = client.post(
        root + "/visualizations",
        json={
            "operation_id": "independent-analysis-check",
            "title": "Independent exploration",
            "material_ids": [m["id"] for m in materials],
        },
    ).json()
    assert client.get(root).json()["analyses"] == []
    analysis = client.post(
        root + "/analyses",
        json=op(
            title="Actual exploration",
            visualization_ids=[independent["id"]],
        ),
    ).json()
    attached = client.post(
        root + "/visualizations",
        json={
            "operation_id": "attached-analysis-check",
            "title": "Within analysis",
            "material_ids": [m["id"] for m in materials],
            "analysis_id": analysis["id"],
        },
    ).json()
    assert client.get(root + "/analyses/" + analysis["id"]).json()["visualization_ids"] == [
        independent["id"],
        attached["id"],
    ]


def test_visualization_catalogue_projects_summaries_only(saved):
    from sqlalchemy import event

    from grammosaic.research.visualizations import list_visualizations, summary

    _, service, research, materials, _, _ = saved
    owner = _owner(service, research)
    value = create_view(
        service,
        owner,
        research["id"],
        CreateVisualization(
            operation_id="catalogue",
            title="Saved view",
            material_ids=[m["id"] for m in materials],
        ),
    )
    statements = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("SELECT") and "FROM workspace_visualizations" in statement:
            statements.append(statement)

    event.listen(service.database.engine, "before_cursor_execute", capture)
    try:
        assert list_visualizations(service, owner, research["id"]) == [summary(value)]
    finally:
        event.remove(service.database.engine, "before_cursor_execute", capture)
    assert len(statements) == 1
    assert "json_extract(" in statements[0].lower()
    assert "workspace_visualizations.payload AS" not in statements[0]


def test_saved_coverage_selects_exact_material_column_of_shared_measurement(saved):
    client, service, research, materials, data, calls = saved
    first, second = [m["id"] for m in materials]
    measurement = "grambank:Y1"
    metadata = next(v for v in data.variables if v.variable_id == measurement)
    data.variables = [
        metadata.model_copy(update={"column_id": column}) for column in (first, second)
    ]
    originals = [o for o in data.observations if o.variable_id == measurement]
    data.observations = [
        o.model_copy(update={"column_id": column}) for column in (first, second) for o in originals
    ]
    summary = data.descriptive
    summary.sample_variables = [measurement, measurement]
    summary.sample_column_ids = [first, second]
    original_keys = {o.object_key for o in originals}
    usable_index = next(
        i
        for i, site in enumerate(summary.sample_sites)
        if original_keys.intersection(site.object_keys)
    )
    for index, site in enumerate(summary.sample_sites):
        site.reasons = {} if index == usable_index else {second: "missing"}
        site.common_usable = index == usable_index
    root = f"/api/researches/{research['id']}"
    response = client.post(
        root + "/visualizations",
        json=dict(
            operation_id="two-columns",
            title="Two readings",
            material_ids=[first, second],
            view="missing",
        ),
    )
    assert response.status_code == 200, response.text
    view = response.json()
    drawing = client.get(root + "/visualizations/" + view["id"]).json()
    dimension = next(
        d for d in drawing["data"]["descriptive"]["grouped_coverage"] if d["dimension"] == "family"
    )
    group = next(
        r
        for r in dimension["rows"]
        if any(c["column_id"] == second and c["usable_count"] for c in r["cells"])
    )
    cells = {c["column_id"]: c for c in group["cells"]}
    selection = dict(
        dimension="family",
        group_key=group["key"],
        column_id=second,
        variable_id=measurement,
        status="usable",
    )
    request = dict(
        kind="visualization", visualization_id=view["id"], reading="missing", coverage=selection
    )
    response = client.post(root + "/references/read", json=request)
    assert response.status_code == 200, response.text
    members = response.json()["members"]
    assert members["coverage"]["selection"] == selection
    assert members["coverage"]["count"] == cells[second]["usable_count"]
    assert members["sample_sites"] == [
        site.model_dump(mode="json")
        for i, site in enumerate(summary.sample_sites)
        if i in cells[second]["usable_site_indices"]
    ]
    response = client.post(
        root + "/references/read",
        json={**request, "coverage": {k: v for k, v in selection.items() if k != "column_id"}},
    )
    assert response.status_code == 409
