"""Actual registered relationship tools against owned saved inputs; no numerical work."""

# ruff: noqa: F401,F811
import asyncio
import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.app.storage import RelationshipJobRow
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskResult, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.assistant.workflows.runner import Decision, Report, ResearchAgent, TaskRequirements
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.modeling.methods.additive_contracts import CONTRACT, ResultView
from tests.fixtures.assistant.native import response as native_response
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients, op


def focus(o):
    research = o.a.get(f"/api/researches/{o.research['id']}").json()
    view = dict(
        **research["view"],
    )
    view.update(
        center="analysis",
        analysis_contract=CONTRACT,
        analysis_plan=o.plan["id"],
        analysis_revision=1,
        analysis_result="saved-result",
        analysis_input_job="input-job",
        analysis_input_id=o.input_id,
        analysis_content_result_id=o.result_id,
    )
    response = o.a.put(
        f"/api/researches/{o.research['id']}/view",
        json=op(expected_version=research["view_version"], view=view),
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def current(owned):
    focus(owned)
    tools = ResearchTools(owned.service.research, owned.config)
    ctx = tools.begin(owned.owner, owned.research["id"])
    yield owned, tools, ctx
    tools.close()


def result_binding(o):
    return {"result_id": "saved-result"}


def checked(tools, ctx, name, **arguments):
    result = tools.call(ctx, name, arguments)
    assert result.status == "ok", result
    return result


def test_repeated_operation_state_does_not_replace_requested_result_and_predictive_reads(current):
    from grammosaic.assistant.tasks.session import SessionPrompt

    o, tools, ctx = current
    store = TaskStore(o.service.research, o.config)
    task = start(store, o.owner, o.a.get(f"/api/researches/{o.research['id']}").json())
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    actions = checked(tools, ctx, "research.actions")  # Automatic worker context read.
    driver = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(
            allowed_tools=["research.actions"],
            discoverable_tools=["analysis.result", "analysis.predictive"],
        ),
    )
    surface = SessionPrompt({}, [], driver.skills)
    catalogue = json.loads(surface.messages("guidance", [], [])[1]["content"])["skills"]
    result_skill = next(skill for skill in catalogue if skill["id"] == "analysis")
    assert {"binary-results", "diagnostics"} <= set(result_skill["parts"])
    driver.open_tools(["analysis.result", "analysis.predictive"])
    assert "analysis.start" not in json.dumps(catalogue)

    def call(name, **arguments):
        return driver.apply(
            Decision.model_validate(
                dict(
                    step=dict(
                        kind="tool",
                        name=name,
                        arguments=arguments,
                    )
                )
            )
        )

    feedback = call("research.actions", operation_id=None)
    assert feedback["error"]["code"] == "no_progress"
    assert feedback["repeated_invocation"]["tool"] == "research.actions"
    assert feedback["previous_observation"] == compact(actions.model_dump(), candidate_read=True)
    assert "other needed sources" in feedback["instruction"]
    assert not any(value["tool"] == "analysis.result" for value in ctx.results.values())
    driver.activate("analysis", "binary-results")
    driver.activate("analysis", "diagnostics")
    functions, _, _ = driver.native_surface()
    names = {function["name"] for function in functions}
    assert {"analysis__result", "analysis__predictive"} <= names
    assert call("analysis.result", **result_binding(o))["status"] == "ok"
    for kind in ("prior", "posterior"):
        response = call(
            "analysis.predictive",
            input_job_id="input-job",
            kind=kind,
            result_id="saved-result" if kind == "posterior" else None,
        )
        assert response["status"] == "ok", response
        assert response["data"]["status"] == "not_performed"


@pytest.mark.parametrize("wrong_result", ["saved-result", "", "null"])
def test_predictive_parameter_error_can_be_corrected_in_same_decision_loop(current, wrong_result):
    o, tools, ctx = current
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["analysis.predictive"]))
    arguments = dict(
        input_job_id="input-job",
        kind="prior",
        result_id=wrong_result,
    )
    bad = dict(step=dict(kind="tool", name="analysis.predictive", arguments=arguments))
    corrected = dict(
        step=dict(
            kind="tool",
            name="analysis.predictive",
            arguments={
                **arguments,
                "result_id": None,
            },
        )
    )
    result = asyncio.run(
        driver.run(
            None,
            {},
            saved=[
                native_response(value)
                for value in [
                    bad,
                    corrected,
                    dict(step=dict(kind="answer", text="已读取保存的先验检查状态。")),
                ]
            ],
        )
    )
    assert result["status"] == "answered"
    rejected, successful = [entry["result"] for entry in ctx.trace]
    assert rejected["error"]["code"] == "invalid_input"
    assert "必须为 null" in rejected["error"]["message"]
    import json

    repair = json.loads(rejected["error"]["message"].split("analysis.predictive：", 1)[1])
    assert repair == corrected["step"]["arguments"]
    assert successful["status"] == "ok"
    assert successful["data"]["value"]["kind"] == "prior"


@pytest.mark.parametrize(
    "field,value", [("generation", 2), ("content_result_id", "different-result")]
)
def test_predictive_binding_conflicts_remain_terminal(current, field, value):
    o, tools, ctx = current
    arguments = dict(input_job_id="input-job", kind="posterior", result_id="saved-result")
    with o.service.database.session() as session:
        row = session.get(RelationshipJobRow, "saved-run")
        if field == "generation":
            row.generation = value
        else:
            row.payload = {**row.payload, field: value}
        session.commit()
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["analysis.predictive"]))
    decision = Decision.model_validate(
        dict(
            step=dict(
                kind="tool",
                name="analysis.predictive",
                arguments=arguments,
            )
        )
    )
    with pytest.raises(ToolFailure) as failure:
        driver.apply(decision)
    assert failure.value.code == "stale_version"


@pytest.mark.parametrize(
    "kind,results",
    [
        ("prior", {"result_handle": "saved-result"}),
        ("posterior", {}),
        ("unrecognized", {}),
    ],
)
def test_predictive_read_parameter_errors_are_invalid_input_at_application_boundary(
    current, kind, results
):
    from grammosaic.errors import InvalidInputError

    o, _, _ = current
    with pytest.raises(InvalidInputError) as failure:
        o.service.predictive_review(
            o.owner, o.research["id"], "input-job", o.input_id, kind, **results
        )
    assert failure.value.status_code == 400
    assert failure.value.code == "invalid_input"
    if kind != "unrecognized":
        response = o.a.get(
            o.root + "/inputs/input-job/predictive/" + kind,
            params={"input_id": o.input_id, **results},
        )
        assert response.status_code == 400
        assert response.json()["code"] == "invalid_input"


def test_actual_tool_facts_definitions_contributions_locations_equal_http(current):
    o, tools, ctx = current
    response = checked(tools, ctx, "analysis.result", **result_binding(o))
    value = response.data["value"]
    ResultView.model_validate(value, strict=True)
    http = o.a.get(
        o.root + "/results/saved-result",
        params={
            "input_id": o.input_id,
            "content_result_id": o.result_id,
        },
    ).json()["value"]
    assert value == http
    assert "member_ids" not in value and "observed_units" not in value
    handles = EvidenceHandles()
    handles.register(response.model_dump())
    presentation = compact(response.model_dump())
    model = presentation["data"]
    facts_read = checked(tools, ctx, "evidence.result", result_ref=model["facts"]["evidence_ref"])
    expanded_facts = compact(facts_read.model_dump())["data"]["value"]
    assert facts_read.data["value"] == value["facts"]
    encoded_facts = handles.encode(expanded_facts)
    for index, fact in enumerate(value["facts"]):
        reference = response.result_ref + "#/data/value" + fact["pointer"]
        assert resolve(ctx.results, reference) == fact["value"]
        assert handles.decode(f"E1.fact{index + 1}") == reference
        assert expanded_facts[index]["id"] == reference
        assert expanded_facts[index]["value"] == fact["value"]
        assert encoded_facts[index]["id"] == f"E1.fact{index + 1}"
    assert model["input"]["design"]["fixed_part_prior_predictive"]["state"] == "not_expanded"
    assert model["input"]["planned_contrasts"]["state"] == "not_expanded"
    restored_input = deepcopy(model["input"])
    for pointer, detail in presentation["detail_reads"].items():
        if not pointer.startswith("/input/"):
            continue
        reference = response.result_ref + "#/data/value" + pointer
        assert detail == {"tool": "evidence.result", "arguments": {"result_ref": reference}}
        *parents, field = pointer.removeprefix("/input/").split("/")
        destination = restored_input
        for part in parents:
            key = int(part) if isinstance(destination, list) else part
            destination = destination[key]
        destination[field] = resolve(ctx.results, reference)
    assert restored_input == value["input"]
    assert model["contrast_names"] == [f"/contrasts/{i}" for i in range(len(value["contrasts"]))]
    bound = dict(input_job_id="input-job")
    for variable in [
        o.plan["specification"]["y_id"],
        *[term["variable_id"] for term in o.plan["specification"]["terms"]],
    ]:
        definition = checked(tools, ctx, "analysis.measurement", **bound, variable_id=variable)
        http = o.a.get(
            o.root + "/inputs/input-job/measurement",
            params={
                "input_id": o.input_id,
                "variable_id": variable,
            },
        ).json()
        assert definition.data["value"] == http
    page = checked(tools, ctx, "analysis.contributions", **bound, offset=0, limit=1)
    http = o.a.post(
        o.root + "/inputs/input-job/contributions",
        json={
            "input_id": o.input_id,
            "offset": 0,
            "limit": 1,
        },
    ).json()
    assert page.data["value"] == http
    assert http["offset"] == 0 and http["limit"] == 1 and len(http["rows"]) == 1
    assert http["total"] >= 1
    for location in (http["rows"][0]["source"], value["contrasts"][0]["source"]):
        read = checked(
            tools,
            ctx,
            "analysis.location",
            **bound,
            location=location,
            result_id="saved-result",
        )
        counterpart = o.a.post(
            o.root + "/inputs/input-job/location?result_handle=saved-result",
            json={"location": location},
        ).json()
        assert read.data["value"] == counterpart
    assert checked(tools, ctx, "analysis.result", **result_binding(o)).status == "ok"
    assert tools.call(ctx, "analysis.result", result_binding(o)).error.code == "no_progress"


@pytest.mark.parametrize(
    "change",
    [
        {"input_id": "input-current"},
        {"input_job_id": "other"},
        {"source_path": "/tmp/anywhere"},
        {"variable_id": "missing"},
    ],
)
def test_definition_identity_and_paths_are_not_permissions(current, change):
    o, tools, ctx = current
    result = tools.call(
        ctx,
        "analysis.measurement",
        {
            "input_job_id": "input-job",
            "variable_id": "Y",
            **change,
        },
    )
    assert result.status == "error" and not ctx.results
    assert result.error.code in {"stale_version", "invalid_input", "invalid_reference", "not_found"}


def test_stolen_wrong_result_and_stopped_generation_are_rejected(current):
    o, tools, ctx = current
    with pytest.raises(NotFoundError):
        tools.begin("user_b", o.research["id"])
    assert (
        tools.call(
            replace(ctx, owner="user_b"),
            "analysis.result",
            {
                **result_binding(o),
            },
        ).error.code
        == "not_found"
    )
    assert (
        tools.call(ctx, "analysis.result", {**result_binding(o), "result_id": "foreign"}).error.code
        == "not_found"
    )
    with o.service.database.session() as session:
        run = session.get(RelationshipJobRow, "saved-run")
        run.generation += 1
        session.commit()
    assert tools.call(ctx, "analysis.result", result_binding(o)).error.code == "stale_version"


@pytest.mark.parametrize(
    "change",
    [
        {"input_id": "input-current"},
        {"result_id": "another-result"},
        {"pointer": "/authorization"},
        {"source_path": "/tmp/arbitrary"},
    ],
)
def test_location_cannot_escape_original_saved_scientific_source(current, change):
    o, tools, ctx = current
    result = checked(tools, ctx, "analysis.result", **result_binding(o))
    location = {**result.data["value"]["contrasts"][0]["source"], **change}
    rejected = tools.call(
        ctx,
        "analysis.location",
        {
            "input_job_id": "input-job",
            "location": location,
        },
    )
    assert rejected.status == "error"
    assert len(ctx.results) == 1


def test_saved_result_scope_revision_retains_original_input_and_view(current, monkeypatch):
    from tests.fixtures.assistant.relationships import install_synthetic_measurements
    from tests.fixtures.requested_analysis import design_from_specification

    o, _, _ = current
    base = f"/api/researches/{o.research['id']}"
    original = o.a.get(
        o.root + "/results/saved-result",
        params={"input_id": o.input_id, "content_result_id": o.result_id},
    ).json()["value"]
    references = install_synthetic_measurements(o.service.research.evidence, o.reader, monkeypatch)
    definitions = {
        (variable.source_reference.database + ":" + variable.description.id):
        variable.description.model_copy(update={
            "id": variable.source_reference.database + ":" + variable.description.id
        })
        for variable in o.reader.source.variables
    }
    monkeypatch.setattr(
        o.service.research.evidence.foundation, "definition", definitions.__getitem__
    )
    added = o.a.post(base + "/bag", json={"variables": list(references.values())})
    assert added.status_code == 200, added.text
    materials = [m for m in added.json()["materials"] if m["id"] in added.json()["bag"]]
    definition = design_from_specification(o.plan["specification"])
    definition.pop("scope")
    source_ids = {
        variable.description.id: variable.source_reference.database + ":" + variable.description.id
        for variable in o.reader.source.variables
    }
    definition["y_id"] = source_ids[definition["y_id"]]
    for term in definition["terms"]:
        term["variable_id"] = source_ids[term["variable_id"]]
    created = o.a.post(
        base + "/plans",
        json=op(title="Editable scope", variables=materials, definition=definition),
    )
    assert created.status_code == 200, created.text
    plan = created.json()
    monkeypatch.setattr(o.service.research.preparations.assets, "ready", lambda: None)
    published = o.a.post(
        base + "/materials/scope",
        json=op(
            material_ids=[m["id"] for m in materials if m["scope"]["kind"] == "language"],
            scope={"kind": "language", "family_roots": []},
        ),
    )
    assert published.status_code == 200, published.text
    plan = o.a.get(base + "/plans/" + plan["id"]).json()
    revised_materials = [
        *published.json()["materials"],
        *[m for m in materials if m["scope"]["kind"] == "society"],
    ]
    before_view = o.a.get(base).json()["view"]
    revised = o.a.patch(
        base + "/plans/" + plan["id"],
        json=op(
            expected_version=plan["version"],
            title=plan["title"],
            variables=revised_materials,
            definition=definition,
        ),
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["scope"]["family_roots"] == []
    assert revised.json()["version"] == plan["version"] + 1
    assert revised.json()["analysis_plan_id"] is None
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, o.research["id"])
        saved = checked(tools, ctx, "analysis.result", **result_binding(o))
        assert saved.data["value"] == original
        assert saved.input == {"result_id": "saved-result"}
        assert saved.data["binding"]["analysis_input_id"] == o.input_id
        assert saved.data["binding"]["analysis_content_result_id"] == o.result_id
        assert o.a.get(base).json()["view"] == before_view
        assert ctx.research["view"]["analysis_revision"] is None
        assert not o.service.executor.calls
    finally:
        tools.close()


def start(store, owner, research):
    return store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=research["version"],
            question="解释保存结果及其限制。",
            references=[
                {
                    "kind": "result",
                    "result_handle": research["view"]["analysis_result"],
                    "input_id": research["view"]["analysis_input_id"],
                    "content_result_id": research["view"]["analysis_content_result_id"],
                }
            ],
        ),
    )


def test_task_freezes_focus_browsing_does_not_redirect_and_late_write_is_rejected(current):
    o, _, _ = current
    store = TaskStore(o.service.research, o.config)
    research = o.a.get(f"/api/researches/{o.research['id']}").json()
    task = start(store, o.owner, research)
    o.a.put(
        f"/api/researches/{o.research['id']}/view",
        json=op(
            expected_version=research["view_version"],
            view={**research["view"], "center": "exploration"},
        ),
    )
    emitted = []
    runtime = SimpleNamespace(store=store, config=o.config, retrieval=None)
    tools = DurableTools(runtime, task, task["generation"], lambda *a: emitted.append(a))
    ctx = Invocation(
        o.owner,
        o.research["id"],
        task["input"],
        task_id=task["id"],
        task_generation=task["generation"],
    )
    result = checked(tools, ctx, "analysis.result", **result_binding(o))
    assert result.data["value"]["input"]["input_id"] == o.input_id
    stopped = store.command(
        o.owner,
        o.research["id"],
        "stop",
        TaskCommand(
            operation_id=str(uuid4()),
            expected_version=store.get(o.owner, o.research["id"], task["id"])["version"],
        ),
        task["id"],
    )
    assert not store.write(
        task["id"],
        task["generation"],
        "result",
        {},
        status="succeeded",
        artifact=result.model_dump(),
    )
    continued = store.command(
        o.owner,
        o.research["id"],
        "continue",
        TaskCommand(
            operation_id=str(uuid4()),
            expected_version=stopped["version"],
        ),
        task["id"],
    )
    assert continued["generation"] > task["generation"]
    with pytest.raises(ToolFailure, match="stopped"):
        tools.call(ctx, "analysis.result", result_binding(o))
    tools.close()


def test_controlled_explanation_uses_original_contrasts_and_located_fact_ids(current):
    o, tools, ctx = current
    response = checked(tools, ctx, "analysis.result", **result_binding(o))
    model = compact(response.model_dump())["data"]
    facts_read = checked(tools, ctx, "evidence.result", result_ref=model["facts"]["evidence_ref"])
    ref = compact(facts_read.model_dump())["data"]["value"][0]["id"]
    report = Report(
        result_interpretations=[
            dict(
                result_ref=response.result_ref,
                contrast_names=model["contrast_names"],
                fact_refs=[ref],
                claims=[
                    dict(
                        text="解释限于保存的条件关联，区间校准仍待核查。",
                        basis="inference",
                        qualification="仅限原冻结输入。",
                        evidence_refs=[ref],
                        analysis_fact_refs=[ref],
                    )
                ],
                limitations=["未执行预测和敏感性检查。"],
            )
        ]
    )
    driver = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(
            result_ids=["saved-result"],
            controlled_analysis_facts=True,
        ),
    )
    driver.complete(report)
    assert report.result_interpretations[0].claims[0].citation_status == "resolved"
    bad = report.model_copy(deep=True)
    bad.result_interpretations[0].contrast_names = ["invented"]
    with pytest.raises(ValueError, match="contrast"):
        driver.complete(bad)
    bad = report.model_copy(deep=True)
    bad.result_interpretations[0].fact_refs = ["sample"]
    with pytest.raises(ValueError, match="fact"):
        driver.complete(bad)


def test_stop_during_actual_result_read_rejects_late_artifact(current, monkeypatch):
    o, _, _ = current
    store = TaskStore(o.service.research, o.config)
    research = o.a.get(f"/api/researches/{o.research['id']}").json()
    task = start(store, o.owner, research)
    runtime = SimpleNamespace(store=store, config=o.config, retrieval=None)
    tools = DurableTools(runtime, task, task["generation"], lambda *args: True)
    ctx = Invocation(
        o.owner,
        o.research["id"],
        task["input"],
        task_id=task["id"],
        task_generation=task["generation"],
    )
    original = o.service.result

    def read_then_stop(*args):
        value = original(*args)
        store.command(
            o.owner,
            o.research["id"],
            "stop",
            TaskCommand(
                operation_id=str(uuid4()),
                expected_version=store.get(o.owner, o.research["id"], task["id"])["version"],
            ),
            task["id"],
        )
        return value

    monkeypatch.setattr(o.service, "result", read_then_stop)
    try:
        result = tools.call(ctx, "analysis.result", result_binding(o))
        assert result.error.code == "cancelled"
        assert not ctx.results and not store.artifacts(o.owner, o.research["id"], task["id"])
        assert store.get(o.owner, o.research["id"], task["id"])["status"] == "stopped"
    finally:
        tools.close()


def test_fact_alias_rejects_mismatched_saved_value():
    result = {
        "tool": "analysis.result",
        "status": "ok",
        "result_ref": "result:owned",
        "data": {
            "value": {
                "version": "relationship-result-view-v1",
                "input": {"sample": {"languages": 507}},
                "facts": [{"pointer": "/input/sample", "value": {"languages": 611}}],
            }
        },
    }
    with pytest.raises(ValueError, match="saved location"):
        EvidenceHandles().register(result)


def test_result_context_does_not_open_current_preparation(current):
    o, _, ctx = current
    tools = ResearchTools(
        o.service.research,
        o.config,
        preparations=SimpleNamespace(
            get=lambda *args: pytest.fail(
                "Saved result context cannot read the current preparation"
            ),
        ),
    )
    ctx.research["view"]["preparation"] = {"id": "current-unfitted-preparation"}
    try:
        context = checked(tools, ctx, "research.context")
        assert "preparation" not in context.data["value"]
        assert "review_preparation" not in context.data["value"]
        assert "discussion_target" not in context.data["value"]["research"]
        assert context.data["value"]["research"]["references"] == []
    finally:
        tools.close()
