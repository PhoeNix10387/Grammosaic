"""Real owned readers and production worker with synthetic saved responses; no fitting."""

# ruff: noqa: F401,F811
import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.app.relationships.contracts import ReviseSpecification
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskResult, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers.analysis import plan_evidence
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.assistant.workflows.runner import Report, ResearchAgent, TaskRequirements
from grammosaic.modeling.methods.additive_contracts import CONTRACT
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients, op


def focus(o, mode):
    research = o.a.get(f"/api/researches/{o.research['id']}").json()
    view = {
        **research["view"],
        "center": "analysis",
        "analysis_contract": CONTRACT,
        "analysis_plan": o.plan["id"],
        "analysis_revision": 1,
        "analysis_input_job": "input-job" if mode == "input" else None,
        "analysis_input_id": o.input_id if mode == "input" else None,
        "analysis_result": None,
        "analysis_content_result_id": None,
    }
    response = o.a.put(
        f"/api/researches/{o.research['id']}/view",
        json=op(expected_version=research["view_version"], view=view),
    )
    assert response.status_code == 200, response.text
    return response.json()


def read(tools, ctx, name, **arguments):
    value = tools.call(ctx, name, arguments)
    assert value.status == "ok", value
    return value


def start(store, o, research):
    return store.command(
        o.owner,
        research["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=research["version"],
            question="Review the frozen specification and its available input without fitting.",
        ),
    )


@pytest.mark.parametrize("mode", ["plan", "input"])
def test_real_plan_reader_preserves_frozen_revision_without_result(owned, mode):
    o = owned
    research = focus(o, mode)
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, research["id"])
        result = read(tools, ctx, "analysis.plan", plan_id=o.plan["id"], revision=1)
        value = result.data["value"]
        assert value["plan"] == o.service.plan(o.owner, research["id"], o.plan["id"], 1)
        assert compact(result.model_dump())["data"] == value
        assert value["support_check"] == "not_checked" and not value["execution_authorized"]
        assert (
            value["input_binding"] is None
        )  # A saved plan does not infer an input from the browser.
        assert not o.service.executor.calls
        revision = o.service.save(
            o.owner,
            research["id"],
            ReviseSpecification(
                operation_id=str(uuid4()),
                expected_revision=1,
                preparation=o.plan["preparation"],
                specification=o.plan["specification"],
                reason="Independent saved specification revision; do not redirect old reads.",
            ),
            plan_id=o.plan["id"],
        )
        assert revision["revision"] == 2
        args = tools.tools["analysis.plan"].input(plan_id=o.plan["id"], revision=1)
        assert plan_evidence(o.service.research, o.config, ctx, args) == result.data
        again = tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 1})
        assert again.error.code == "no_progress"
        assert resolve(ctx.results, result.result_ref + "#/data/value/plan/revision") == 1
    finally:
        tools.close()


def test_ready_tool_reuses_complete_owned_input_and_original_sources(owned):
    o = owned
    r = focus(o, "input")
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, r["id"])
        args = dict(input_job_id="input-job")
        evidence = read(tools, ctx, "analysis.input", **args)
        http = o.a.get(o.root + "/inputs/input-job", params={"input_id": o.input_id})
        assert http.status_code == 200, http.text
        assert evidence.data["value"] == http.json()
        projected = compact(evidence.model_dump())
        assert projected["data"]["value"]["sample"] == http.json()["value"]["sample"]
        for pointer, detail in projected["detail_reads"].items():
            expected = resolve(
                {"http": {"status": "ok", "data": http.json()["value"]}},
                "http#/data" + pointer,
            )
            expanded = read(tools, ctx, "evidence.result", **detail["arguments"])
            assert expanded.data["value"] == expected
        definition = read(tools, ctx, "analysis.measurement", **args, variable_id="Y")
        location = read(
            tools, ctx, "analysis.location", **args, location=definition.data["value"]["source"]
        )
        assert location.data["value"]["input_id"] == o.input_id
        page = read(tools, ctx, "analysis.contributions", **args, limit=1)
        assert len(page.data["value"]["rows"]) == 1
        assert page.data["value"]["total"] > 1
        assert not o.service.executor.calls
        assert tools.call(ctx, "analysis.input", args).status == "ok"
        assert tools.call(ctx, "analysis.input", args).error.code == "no_progress"
    finally:
        tools.close()


@pytest.mark.parametrize("mode", ["plan", "input"])
def test_ready_read_cannot_escape_identity_or_ownership(owned, mode, monkeypatch):
    o = owned
    r = focus(o, mode)
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, r["id"])
        args = dict(input_job_id="input-job")
        assert (
            tools.call(replace(ctx, owner="user_b"), "analysis.input", args).error.code
            == "not_found"
        )
        assert (
            tools.call(ctx, "analysis.input", {"input_job_id": "other"}).error.code == "not_found"
        )
        current = o.service.resolve_input(o.owner, r["id"], "input-job")
        current["job"]["input_id"] = "different-original-input"
        with monkeypatch.context() as patch:
            patch.setattr(o.service, "resolve_input", lambda *arguments: current)
            assert tools.call(ctx, "analysis.input", args).error.code == "stale_version"
        assert (
            tools.call(ctx, "analysis.input", {**args, "authorized": True}).error.code
            == "invalid_input"
        )
    finally:
        tools.close()


def test_stop_during_ready_read_discards_late_artifact_and_old_generation(owned, monkeypatch):
    o = owned
    r = focus(o, "input")
    store = TaskStore(o.service.research, o.config)
    task = start(store, o, r)
    tools = DurableTools(
        SimpleNamespace(store=store, config=o.config, retrieval=None),
        task,
        task["generation"],
        lambda *_: None,
    )
    ctx = Invocation(
        o.owner, r["id"], task["input"], task_id=task["id"], task_generation=task["generation"]
    )
    original = o.service.input

    def read_then_stop(*args):
        value = original(*args)
        store.command(
            o.owner,
            r["id"],
            "stop",
            TaskCommand(operation_id=str(uuid4()), expected_version=task["version"]),
            task["id"],
        )
        return value

    monkeypatch.setattr(o.service, "input", read_then_stop)
    try:
        result = tools.call(ctx, "analysis.input", dict(input_job_id="input-job"))
        assert result.error.code == "cancelled"
        assert not ctx.results and not store.artifacts(o.owner, r["id"], task["id"])
        assert not store.write(task["id"], task["generation"], "result", {}, status="succeeded")
        with pytest.raises(ToolFailure, match="stopped"):
            tools.call(ctx, "analysis.plan", dict(plan_id=o.plan["id"]))
    finally:
        tools.close()


def claim(refs):
    return dict(
        text="Review is limited to the saved specification and original input.",
        basis="inference",
        qualification="Method support has not been assessed.",
        evidence_refs=refs,
        analysis_fact_refs=[],
    )


def test_ready_delivery_requires_successful_read_and_cited_original(owned):
    o = owned
    r = focus(o, "input")
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, r["id"])
        plan = read(tools, ctx, "analysis.plan", plan_id=o.plan["id"], revision=1)
        driver = ResearchAgent(
            tools,
            ctx,
            TaskRequirements(
                plan_ids=[o.plan["id"]],
                input_bindings=[dict(input_job_id="input-job", input_id=o.input_id)],
            ),
        )
        report = Report(
            plan_reviews=[
                dict(
                    plan_ref=plan.result_ref,
                    claims=[claim([plan.result_ref])],
                    unresolved=["Support review pending"],
                )
            ]
        )
        driver.complete(report)
        assert any(
            i.state == "missing" and i.id.startswith("input:") for i in driver.delivery.items
        )
        inp = read(tools, ctx, "analysis.input", input_job_id="input-job")
        invalid = report.model_copy(deep=True)
        invalid.plan_reviews[0].claims[0].analysis_fact_refs = [inp.result_ref + "#/nonexistent"]
        with pytest.raises((ValueError, KeyError)):
            driver.complete(invalid)
        invalid.plan_reviews[0].claims[0].analysis_fact_refs = [
            inp.result_ref + "#/data/value/job/revision/child"
        ]
        with pytest.raises(ValueError, match="Invalid located"):
            driver.complete(invalid)
        invalid = report.model_copy(deep=True)
        invalid.plan_reviews[0].claims[0].evidence_refs.append(inp.result_ref + "#/nonexistent")
        driver.complete(invalid)
        assert any(
            i.state == "missing" and i.id.startswith("input:") for i in driver.delivery.items
        )
        driver.complete(report)
        assert any(
            i.state == "missing" and i.id.startswith("input:") for i in driver.delivery.items
        )
        report.plan_reviews[0].claims[0].analysis_fact_refs.append(
            inp.result_ref + "#/data/value/value/input_id"
        )
        driver.complete(report)
        assert any(
            i.state == "fulfilled" and i.id.startswith("input:") for i in driver.delivery.items
        )
        assert driver.delivery.status == "partial"
        assert any(
            i.state == "missing" and i.id.startswith("support:") for i in driver.delivery.items
        )
    finally:
        tools.close()
