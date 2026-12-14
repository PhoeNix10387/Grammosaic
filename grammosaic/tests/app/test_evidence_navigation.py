"""Each original artifact supplies its own object identity; task browsing is irrelevant."""

# ruff: noqa: F401,F811
from copy import deepcopy
from uuid import uuid4

import pytest

from grammosaic.app.evidence.navigation_contracts import NavigationRequest
from grammosaic.app.storage import ArtifactRow, PreparationRow, TaskRow
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import ConflictError
from tests.fixtures.assistant.frozen_reviews import frozen, sources
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients


def save_artifacts(app, owner, research_id, artifacts):
    identity = str(uuid4())
    with app.state.database.session() as session:
        session.add(
            TaskRow(
                id=identity,
                research_id=research_id,
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={"input": {"id": research_id, "view": {}}, "result": {}},
            )
        )
        session.flush()
        for artifact in artifacts:
            session.add(ArtifactRow(task_id=identity, ref=artifact["result_ref"], payload=artifact))
        session.commit()
    return identity


def resolve(app, owner, research_id, task, artifact):
    return app.state.navigation.resolve(
        owner,
        research_id,
        NavigationRequest(
            task_id=task,
            reference=artifact["result_ref"],
        ),
    )


def test_plan_input_and_result_in_one_task_keep_distinct_original_bindings(owned):
    o = owned
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, o.research["id"])
        reads = [
            tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 1}),
            tools.call(ctx, "analysis.input", {"input_job_id": "input-job"}),
            tools.call(ctx, "analysis.result", {"result_id": "saved-result"}),
        ]
        measurement = tools.call(
            ctx,
            "analysis.measurement",
            {
                "input_job_id": "input-job",
                "variable_id": "Y",
            },
        )
        assert measurement.status == "ok", measurement
        location = tools.call(
            ctx,
            "analysis.location",
            {
                "input_job_id": "input-job",
                "location": measurement.data["value"]["source"],
                "result_id": "saved-result",
            },
        )
        reads.extend([measurement, location])
        assert all(read.status == "ok" for read in reads), reads
        artifacts = [read.model_dump(mode="json") for read in reads]
        task = save_artifacts(o.a.app, o.owner, o.research["id"], artifacts)
        targets = [
            resolve(o.a.app, o.owner, o.research["id"], task, a)["target"] for a in artifacts
        ]
        assert [target["mode"] for target in targets] == [
            "plan",
            "input",
            "result",
            "measurement",
            "location",
        ]
        assert targets[0]["focus"]["analysis_input_id"] is None
        assert targets[1]["focus"]["analysis_input_id"] == o.input_id
        assert targets[1]["focus"]["analysis_result"] is None
        assert targets[2]["focus"]["analysis_content_result_id"] == o.result_id
        with o.service.database.session() as session:
            row = session.get(ArtifactRow, (task, artifacts[2]["result_ref"]))
            changed = deepcopy(row.payload)
            changed["data"]["binding"]["analysis_content_result_id"] = "other-content"
            row.payload = changed
            session.commit()
        with pytest.raises(ConflictError):
            resolve(o.a.app, o.owner, o.research["id"], task, artifacts[2])
    finally:
        tools.close()


def test_preparation_options_and_source_resolve_without_task_page(frozen):
    f = frozen
    options = f.a.post(f.base + "/options", json={**f.ref, "variable_ids": ["dplace:X"]})
    assert options.status_code == 200, options.text
    location = options.json()["measurements"][0]["source"]
    source = f.a.post(f.base + "/source-location", json={**f.ref, "location": location})
    assert source.status_code == 200, source.text
    artifacts = [
        {
            "research_id": f.research["id"],
            "result_ref": name,
            "status": "ok",
            "tool": tool,
            "input": {"preparation_job_id": f.payload["id"], **f.ref, **args},
            "data": {"value": output},
        }
        for name, tool, args, output in (
            ("options", "data.options", {"variable_ids": ["dplace:X"]}, options.json()),
            ("source", "data.source", {"location": location}, source.json()),
        )
    ]
    task = save_artifacts(f.a.app, f.owner, f.research["id"], artifacts)
    for artifact in artifacts:
        assert resolve(f.a.app, f.owner, f.research["id"], task, artifact)["status"] == "resolved"
    with f.a.app.state.database.session() as session:
        row = session.get(PreparationRow, f.payload["id"])
        row.generation += 1
        session.commit()
    with pytest.raises(ConflictError):
        resolve(f.a.app, f.owner, f.research["id"], task, artifacts[0])


def test_support_review_targets_its_explicit_plan_and_preparation(frozen):
    from tests.fixtures.assistant.frozen_reviews import save_plan, specification

    f = frozen
    plan = save_plan(f, specification(f.source.id))
    tools = ResearchTools(f.a.app.state.relationships.research, f.config)
    try:
        ctx = tools.begin(f.owner, f.research["id"])
        read = tools.call(
            ctx,
            "analysis.support",
            {
                "plan_id": plan["id"],
                "revision": plan["revision"],
                "preparation_job_id": f.payload["id"],
                **f.ref,
            },
        )
        assert read.status == "ok", read
        artifact = read.model_dump(mode="json")
        task = save_artifacts(f.a.app, f.owner, f.research["id"], [artifact])
        assert resolve(f.a.app, f.owner, f.research["id"], task, artifact)["status"] == "resolved"
        with f.a.app.state.database.session() as session:
            row = session.get(ArtifactRow, (task, artifact["result_ref"]))
            changed = deepcopy(row.payload)
            changed["input"]["preparation_job_id"] = "other-preparation"
            row.payload = changed
            session.commit()
        with pytest.raises(ConflictError):
            resolve(f.a.app, f.owner, f.research["id"], task, artifact)
    finally:
        tools.close()


def test_predictive_artifact_uses_original_input_and_result_request(owned):
    o = owned
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, o.research["id"])
        read = tools.call(
            ctx,
            "analysis.predictive",
            {
                "input_job_id": "input-job",
                "kind": "posterior",
                "result_id": "saved-result",
            },
        )
        assert read.status == "ok", read
        artifact = read.model_dump(mode="json")
        task = save_artifacts(o.a.app, o.owner, o.research["id"], [artifact])
        assert resolve(o.a.app, o.owner, o.research["id"], task, artifact)["status"] == "resolved"
        with o.service.database.session() as session:
            row = session.get(ArtifactRow, (task, artifact["result_ref"]))
            changed = deepcopy(row.payload)
            changed["data"]["value"]["content_result_id"] = "other-result"
            row.payload = changed
            session.commit()
        with pytest.raises(ConflictError):
            resolve(o.a.app, o.owner, o.research["id"], task, artifact)
    finally:
        tools.close()


@pytest.mark.parametrize("mutation", ["input_id", "contract", "result_id", "specification"])
def test_shared_result_binding_check_rejects_tampered_values_before_memory_correction(
    owned, mutation
):
    from grammosaic.app.evidence.frozen_reviews import original_relationship_focus

    o = owned
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, o.research["id"])
        read = tools.call(ctx, "analysis.result", {"result_id": "saved-result"})
        assert read.status == "ok", read
        artifact = read.model_dump(mode="json")
        with o.service.database.session() as session:
            assert (
                original_relationship_focus(
                    session, o.research["id"], artifact
                ).analysis_content_result_id
                == o.result_id
            )
            changed = deepcopy(artifact)
            value = changed["data"]["value"]
            if mutation == "result_id":
                value["result_id"] = "different-result"
            elif mutation == "specification":
                value["input"]["specification"]["scope"]["family_roots"] = ["changed-family"]
            else:
                value["input"][mutation] = "different-original-value"
            with pytest.raises(ConflictError):
                original_relationship_focus(session, o.research["id"], changed)
    finally:
        tools.close()


@pytest.mark.parametrize(
    "tool, value, pointer, selected",
    [
        (
            "workspace.report.read",
            {"id": "report-original", "html": "<p>Original conclusion</p>", "materials": {}},
            "/html",
            "<p>Original conclusion</p>",
        ),
        # The progress write receipt is ReportSummary, without HTML or materials.
        (
            "workspace.report.progress",
            {
                "id": "report-original",
                "research_id": "original",
                "plan_id": None,
                "title": "Original report",
                "created_at": "then",
            },
            "/title",
            "Original report",
        ),
        (
            "workspace.reduction.read",
            {"id": "reduction-original", "fixed_parameters": {"a/b~c": [12]}},
            "/fixed_parameters/a~1b~0c/0",
            12,
        ),
        (
            "analysis.model_comparison",
            {
                "left": {"result_id": "left-original"},
                "right": {"result_id": "right-original"},
                "value": {"limitations": ["Original limit"]},
            },
            "/value/limitations/0",
            "Original limit",
        ),
        (
            "workspace.reference",
            {
                "kind": "report",
                "request": {"report_id": "report-original"},
                "value": {"html": "Original saved prose"},
            },
            "/value/html",
            "Original saved prose",
        ),
        (
            "workspace.reference",
            {
                "kind": "comparison",
                "request": {
                    "left": {"result_id": "left-original"},
                    "right": {"result_id": "right-original"},
                },
            },
            "/request/left/result_id",
            "left-original",
        ),
        (
            "workspace.reference",
            {
                "kind": "reduction",
                "request": {"calculation_id": "reduction-original", "component_index": 2},
            },
            "/request/component_index",
            2,
        ),
    ],
)
def test_saved_object_evidence_opens_original_pointer_with_owned_return(
    clients, monkeypatch, tool, value, pointer, selected
):
    from grammosaic.app.research.contracts.continuity import ReferencePosition
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.errors import NotFoundError
    from tests.fixtures.workspace import create

    a, b, _ = clients
    research, other_research, foreign_research = create(a), create(a), create(b)
    with a.app.state.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
        foreign_owner = session.get(ResearchRecord, foreign_research["id"]).owner_id
    artifact = dict(
        tool=tool,
        status="ok",
        result_ref="result:original-saved-object",
        research_id=research["id"],
        data={"value": value},
        input={},
    )
    task = save_artifacts(a.app, owner, research["id"], [artifact])
    other_task = save_artifacts(a.app, owner, research["id"], [])
    canonical = artifact["result_ref"] + "#/data/value" + pointer
    origin = ReferencePosition(task_id=task, reference=artifact["result_ref"])
    command = NavigationRequest(task_id=task, reference=canonical, return_to=origin)

    # Opening the captured evidence must not rerun any scientific or report reader.
    def unexpected(*args, **kwargs):
        pytest.fail("Original evidence navigation called a live reader")

    monkeypatch.setattr(a.app.state.navigation.relationships, "result", unexpected)
    monkeypatch.setattr(a.app.state.navigation.relationships, "comparison", unexpected)
    monkeypatch.setattr(a.app.state.navigation.research, "reduction", unexpected)
    monkeypatch.setattr("grammosaic.app.reports.read_report", unexpected)
    navigation = a.app.state.navigation
    result = navigation.resolve(owner, research["id"], command)
    assert result["status"] == "resolved"
    assert result["target"] == ReferencePosition(task_id=task, reference=canonical).model_dump(
        mode="json"
    )
    assert result["value"] == selected
    assert result["return_to"] == origin.model_dump(mode="json")
    for denied_owner, denied_research, denied_task in (
        (foreign_owner, research["id"], task),
        (owner, other_research["id"], task),
        (owner, research["id"], other_task),
    ):
        with pytest.raises(NotFoundError):
            navigation.resolve(
                denied_owner,
                denied_research,
                command.model_copy(update={"task_id": denied_task, "return_to": None}),
            )
    with pytest.raises(ConflictError):
        navigation.resolve(
            owner,
            research["id"],
            command.model_copy(
                update={"reference": artifact["result_ref"] + "#/data/value/missing"}
            ),
        )
    with a.app.state.database.session() as session:
        row = session.get(ArtifactRow, (task, artifact["result_ref"]))
        assert row.payload == artifact
        row.payload = {**row.payload, "research_id": other_research["id"]}
        session.commit()
    with pytest.raises(ConflictError):
        navigation.resolve(owner, research["id"], command)


def test_other_workspace_reference_kinds_keep_existing_navigation_behavior(clients):
    from grammosaic.app.storage import ResearchRecord
    from tests.fixtures.workspace import create

    a, _, _ = clients
    research = create(a)
    with a.app.state.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
    artifact = dict(
        tool="workspace.reference",
        status="ok",
        result_ref="result:other-reference",
        research_id=research["id"],
        data={"value": {"kind": "variable"}},
    )
    task = save_artifacts(a.app, owner, research["id"], [artifact])
    result = resolve(a.app, owner, research["id"], task, artifact)
    assert result["status"] == "unknown"
    assert result["reason"] == "unsupported_original_target"


def test_evidence_trace_uses_owned_frozen_result_value_and_bound_input(owned):
    from grammosaic.research.cited_objects import cited_objects

    o = owned
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, o.research["id"])
        saved = tools.call(ctx, "analysis.result", {"result_id": "saved-result"})
        pointer = "/data/value/parameters/0/posterior/mean"
        target, = cited_objects(saved.model_dump(mode="json"), pointer)
        assert target.pointer == pointer
        url = f"/api/researches/{o.research['id']}/evidence/trace"
        trace = o.a.post(url, json=target.model_dump(mode="json"))
        trace.raise_for_status()
        value = trace.json()
        assert value["original"]["value"] == saved.data["value"]["parameters"][0]["posterior"]["mean"]
        assert value["original"]["input_id"] == o.input_id
        assert value["original"]["content_result_id"] == o.result_id
        input_link, = [item for item in value["inputs"] if item["role"] == "bound"]
        assert input_link["target"]["id"] == "input-job"
        backward = o.a.post(url, json=input_link["target"])
        backward.raise_for_status()
        assert any(link["target"]["id"] == "saved-result" for link in backward.json()["uses"])
        assert o.a.post(url, json={**target.model_dump(), "pointer": "/data/value/missing"}).status_code == 404
    finally:
        tools.close()


def test_passage_opens_the_cited_original_unit_only_and_respects_ownership(clients):
    from grammosaic.research.cited_objects import cited_objects
    from tests.fixtures.workspace import create

    client, _, _ = clients
    rid = create(client)["id"]
    ref = "result:" + "a" * 64
    source = {"id": "publication", "title": "Example", "release": "v7"}
    original = {
        "tool": "literature.contents", "research_id": rid, "result_ref": ref, "status": "ok",
        "data": {"value": {"source": source, "units": [
            {"id": "a", "page": 17, "text": "The first sample."},
            {"id": "b", "page": 19, "text": "The second sample."},
        ]}},
    }
    save_artifacts(client.app, client.get("/api/auth/me").json()["id"], rid, [original])
    address, = cited_objects(original, "/data/value/units/1/text")
    other, = cited_objects(original, "/data/value/units/0/text")
    assert not address.overlaps(other)
    result = client.post(f"/api/researches/{rid}/evidence/trace", json=address.model_dump())
    result.raise_for_status()
    assert result.json()["original"]["source"] == source
    assert result.json()["original"]["reading"]["location"] == {"id": "b", "page": 19}
    assert result.json()["original"]["content"]["text"] == "The second sample."
    assert "The first sample." not in result.text
    foreign = create(client)["id"]
    assert client.post(f"/api/researches/{foreign}/evidence/trace", json=address.model_dump()).status_code == 404
