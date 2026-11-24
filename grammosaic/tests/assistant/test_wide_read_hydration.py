"""Production worker recovery rereads owned wide assets; saved fixtures never fit."""

# ruff: noqa: F401,F811
from copy import deepcopy
from uuid import uuid4

import pytest

from grammosaic.app.relationships.contracts import ReviseSpecification
from grammosaic.app.storage import RelationshipJobRow, ResearchRecord
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskResult
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.modeling.methods.additive_contracts import CONTRACT
from grammosaic.research.objects import WorkspacePlan
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients, op


@pytest.mark.parametrize("tool", ["data.wide_summary", "data.availability", "inclusion.result"])
def test_rejected_read_keeps_public_issues_in_model_feedback(tool):
    from grammosaic.assistant.workflows.tool_feedback import compact

    rejected = {
        "tool": tool,
        "status": "error",
        "result_ref": None,
        "error": {"code": "invalid_input", "message": "Owned frozen reading was rejected"},
        "data": {
            "public_error": "invalid_query",
            "public_issues": [{"message": "Requested family is absent from this preparation"}],
        },
    }
    # Error payloads are not successful owned readings with a nested value.
    assert compact(rejected) == rejected


def focus(o, *, revision=1, ready=True):
    research = o.service.research.get(o.owner, o.research["id"])
    view = {
        **research["view"],
        "center": "analysis",
        "analysis_contract": CONTRACT,
        "analysis_plan": o.plan["id"],
        "analysis_revision": revision,
        "analysis_input_job": "input-job" if ready else None,
        "analysis_input_id": o.input_id if ready else None,
        "analysis_result": None,
        "analysis_content_result_id": None,
    }
    response = o.a.put(
        f"/api/researches/{research['id']}/view",
        json=op(expected_version=research["view_version"], view=view),
    )
    assert response.status_code == 200, response.text
    return response.json()


def start(runtime, o, research):
    references = []
    view = research["view"]
    if view.get("analysis_plan"):
        plan = WorkspacePlan(
            id=str(uuid4()),
            title="Explicit original analysis",
            version=1,
            variables=[],
            scope=None,
            analysis_plan_id=view["analysis_plan"],
        ).model_dump(mode="json")
        with o.service.database.session() as session:
            record = session.get(ResearchRecord, research["id"])
            record.payload = {**record.payload, "plans": [*record.payload["plans"], plan]}
            session.commit()
        references.append({"kind": "plan", "plan_id": plan["id"]})
        if view.get("analysis_input_id"):
            references.append(
                {
                    "kind": "input",
                    "input_job_id": view["analysis_input_job"],
                    "input_id": view["analysis_input_id"],
                }
            )
    return runtime.store.command(
        o.owner,
        research["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=research["version"],
            question="Synthetic worker recovery check: read only original owned assets.",
            references=references,
        ),
    )


def seed_prior_reads(runtime, o):
    research = focus(o)
    prior = start(runtime, o, research)
    tools = ResearchTools(o.service.research, o.config)
    try:
        ctx = tools.begin(o.owner, research["id"])
        reads = [
            tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 1}),
            tools.call(ctx, "analysis.input", {"input_job_id": "input-job"}),
        ]
        for read in reads:
            assert read.status == "ok", read
            assert runtime.store.write(
                prior["id"], prior["generation"], "tool_completed", {}, artifact=read.model_dump()
            )
        assert runtime.store.write(
            prior["id"],
            prior["generation"],
            "result",
            TaskResult(
                text="Synthetic prior saved reads; no generated scientific review."
            ).model_dump(),
            status="succeeded",
        )
        return prior, {read.result_ref for read in reads}
    finally:
        tools.close()


def assert_not_hydrated(ctx, old_refs):
    assert not old_refs.intersection(ctx.results)
    assert not any(
        value["tool"] in {"analysis.plan", "analysis.input"} for value in ctx.results.values()
    )


def assert_succeeded(runtime, o, task):
    current = runtime.store.get(o.owner, o.research["id"], task["id"])
    assert current["status"] == "succeeded", runtime.store.events(
        o.owner, o.research["id"], task["id"]
    )
    assert current["result"]["fit_executed"] is False


def test_production_worker_rereads_revised_frozen_plan_instead_of_hydrating_old_wide_reads(
    owned, monkeypatch
):
    o = owned
    runtime = AssistantRuntime(o.service.research, o.config)
    try:
        prior, old_refs = seed_prior_reads(runtime, o)
        prior_artifacts = deepcopy(runtime.store.artifacts(o.owner, o.research["id"], prior["id"]))
        revised = o.service.save(
            o.owner,
            o.research["id"],
            ReviseSpecification(
                **op(
                    expected_revision=1,
                    preparation=o.plan["preparation"],
                    specification={
                        **o.plan["specification"],
                        "scope": {"family_roots": [], "society_areas": None},
                    },
                    reason="Synthetic recovery regression: new immutable specification revision.",
                )
            ),
            o.plan["id"],
        )
        assert revised["revision"] == 2
        task = start(runtime, o, focus(o, revision=2, ready=False))
        calls, inspected = [], []
        original_plan = o.service.plan

        def counted_plan(owner, research_id, identity, revision=None):
            calls.append((identity, revision))
            return original_plan(owner, research_id, identity, revision)

        async def inspect(tools, ctx, row, emit):
            assert_not_hydrated(ctx, old_refs)
            fresh = tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 2})
            assert fresh.status == "ok", fresh
            assert fresh.data["value"]["plan"]["revision"] == 2
            assert fresh.data["value"]["plan"]["specification"]["scope"]["family_roots"] == []
            assert fresh.result_ref not in old_refs
            inspected.append(fresh.result_ref)
            return TaskResult(text="Synthetic worker read of frozen revision 2.").model_dump()

        monkeypatch.setattr(o.service, "plan", counted_plan)
        monkeypatch.setattr(runtime, "_assist", inspect)
        runtime._work(o.owner, o.research["id"], task)
        assert_succeeded(runtime, o, task)
        assert calls == [(o.plan["id"], 2)] and len(inspected) == 1
        current_artifacts = runtime.store.artifacts(o.owner, o.research["id"], task["id"])
        assert not old_refs.intersection(current_artifacts)
        assert set(current_artifacts) == set(inspected)
        assert runtime.store.artifacts(o.owner, o.research["id"], prior["id"]) == prior_artifacts
        assert not o.service.executor.calls
    finally:
        runtime.close()


def test_production_worker_rechecks_changed_ready_status_instead_of_hydrating_saved_input(
    owned, monkeypatch
):
    o = owned
    runtime = AssistantRuntime(o.service.research, o.config)
    try:
        _, old_refs = seed_prior_reads(runtime, o)
        task = start(runtime, o, focus(o))
        # The focus was valid on submission. Simulate a subsequent owned-state change.
        with o.service.database.session() as session:
            job = session.get(RelationshipJobRow, "input-job")
            job.status = "stopped"
            job.payload = {**job.payload, "status": "stopped"}
            session.commit()
        calls, inspected = [], []
        original_input = o.service.input

        def counted_input(owner, research_id, identity, input_id):
            calls.append((identity, input_id))
            return original_input(owner, research_id, identity, input_id)

        async def inspect(tools, ctx, row, emit):
            assert_not_hydrated(ctx, old_refs)
            plan = tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 1})
            assert plan.status == "ok", plan
            rejected = tools.call(ctx, "analysis.input", {"input_job_id": "input-job"})
            assert rejected.status == "error" and rejected.error.code == "stale_version"
            assert not any(value["tool"] == "analysis.input" for value in ctx.results.values())
            inspected.append(plan.result_ref)
            return TaskResult(
                text="Synthetic recovery check retained the plan and rejected the changed input.",
                gaps=["Original input is no longer ready; no input review was completed."],
            ).model_dump()

        monkeypatch.setattr(o.service, "input", counted_input)
        monkeypatch.setattr(runtime, "_assist", inspect)
        runtime._work(o.owner, o.research["id"], task)
        assert_succeeded(runtime, o, task)
        assert calls == [("input-job", o.input_id)] and len(inspected) == 1
        artifacts = runtime.store.artifacts(o.owner, o.research["id"], task["id"])
        assert set(artifacts) == set(inspected)
        assert not any(value["tool"] == "analysis.input" for value in artifacts.values())
        assert not o.service.executor.calls
    finally:
        runtime.close()


def test_production_worker_stop_during_fresh_read_discards_output_and_old_generation(
    owned, monkeypatch
):
    o = owned
    runtime = AssistantRuntime(o.service.research, o.config)
    try:
        prior, old_refs = seed_prior_reads(runtime, o)
        prior_artifacts = deepcopy(runtime.store.artifacts(o.owner, o.research["id"], prior["id"]))
        task = start(runtime, o, focus(o))
        calls, inspected = [], []
        original_plan = o.service.plan

        def read_then_stop(owner, research_id, identity, revision=None):
            calls.append((identity, revision))
            value = original_plan(owner, research_id, identity, revision)
            current = runtime.store.get(o.owner, research_id, task["id"])
            runtime.store.command(
                o.owner,
                research_id,
                "stop",
                TaskCommand(operation_id=str(uuid4()), expected_version=current["version"]),
                task["id"],
            )
            return value

        async def inspect(tools, ctx, row, emit):
            assert_not_hydrated(ctx, old_refs)
            discarded = tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 1})
            assert discarded.status == "error" and discarded.error.code == "cancelled"
            assert not ctx.results
            with pytest.raises(ToolFailure, match="stopped"):
                tools.call(ctx, "analysis.input", {"input_job_id": "input-job"})
            inspected.append(row["generation"])
            return TaskResult(text="Synthetic late output must not be committed.").model_dump()

        monkeypatch.setattr(o.service, "plan", read_then_stop)
        monkeypatch.setattr(runtime, "_assist", inspect)
        runtime._work(o.owner, o.research["id"], task)
        stopped = runtime.store.get(o.owner, o.research["id"], task["id"])
        assert stopped["status"] == "stopped" and stopped["result"] is None
        assert stopped["generation"] > task["generation"]
        assert not runtime.store.artifacts(o.owner, o.research["id"], task["id"])
        runtime._work(o.owner, o.research["id"], task)
        assert calls == [(o.plan["id"], 1)] and inspected == [task["generation"]]
        assert not runtime.store.write(
            task["id"], task["generation"], "result", {}, status="succeeded"
        )
        assert runtime.store.artifacts(o.owner, o.research["id"], prior["id"]) == prior_artifacts
        assert not o.service.executor.calls
    finally:
        runtime.close()


def test_unattached_task_reads_explicit_owned_input_without_hydrating_prior_artifacts(
    owned, monkeypatch
):
    o = owned
    runtime = AssistantRuntime(o.service.research, o.config)
    try:
        prior, old_refs = seed_prior_reads(runtime, o)
        prior_artifacts = deepcopy(runtime.store.artifacts(o.owner, o.research["id"], prior["id"]))
        research = o.service.research.get(o.owner, o.research["id"])
        response = o.a.put(
            f"/api/researches/{research['id']}/view",
            json=op(
                expected_version=research["view_version"],
                view={
                    **research["view"],
                    "center": "exploration",
                    "analysis_contract": None,
                    "analysis_plan": None,
                    "analysis_revision": None,
                    "analysis_input_job": None,
                    "analysis_input_id": None,
                    "analysis_result": None,
                    "analysis_content_result_id": None,
                },
            ),
        )
        assert response.status_code == 200, response.text
        task = start(runtime, o, response.json())
        inspected = []

        async def inspect(tools, ctx, row, emit):
            assert_not_hydrated(ctx, old_refs)
            rejected = tools.call(ctx, "analysis.input", {"input_job_id": "input-job"})
            assert rejected.status == "ok", rejected
            assert rejected.data["value"]["value"]["input_id"] == o.input_id
            assert set(ctx.results) == {rejected.result_ref}
            inspected.append(row["id"])
            return TaskResult(
                text="Synthetic explicit owned input read without a browser target."
            ).model_dump()

        monkeypatch.setattr(runtime, "_assist", inspect)
        runtime._work(o.owner, o.research["id"], task)
        assert_succeeded(runtime, o, task)
        assert inspected == [task["id"]]
        artifacts = runtime.store.artifacts(o.owner, o.research["id"], task["id"])
        assert len(artifacts) == 1
        assert next(iter(artifacts.values()))["tool"] == "analysis.input"
        assert next(iter(artifacts.values()))["input"] == {"input_job_id": "input-job"}
        assert runtime.store.artifacts(o.owner, o.research["id"], prior["id"]) == prior_artifacts
        assert not o.service.executor.calls
    finally:
        runtime.close()


def test_same_ready_task_continue_preserves_frozen_context_and_rereads_owned_assets(
    owned, monkeypatch
):
    o = owned
    runtime = AssistantRuntime(o.service.research, o.config)
    try:
        task = start(runtime, o, focus(o))
        frozen_input = deepcopy(task["input"])
        frozen_references = deepcopy(task["references"])
        assert frozen_references[1]["request"]["input_id"] == o.input_id
        assert frozen_input["view"]["analysis_input_id"] is None
        assert frozen_input["view"]["analysis_result"] is None
        assert frozen_input["view"]["analysis_content_result_id"] is None
        calls, inspected, saved_plan = [], [], []
        original_plan, original_input = o.service.plan, o.service.input

        def counted_plan(owner, research_id, identity, revision=None):
            calls.append(("plan", identity, revision))
            return original_plan(owner, research_id, identity, revision)

        def counted_input(owner, research_id, identity, input_id):
            calls.append(("input", identity, input_id))
            return original_input(owner, research_id, identity, input_id)

        async def read_then_stop(tools, ctx, row, emit):
            assert ctx.research == frozen_input
            assert ctx.references == frozen_references
            plan = tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 1})
            assert plan.status == "ok", plan
            committed = runtime.store.artifacts(o.owner, o.research["id"], task["id"])
            assert committed[plan.result_ref] == plan.model_dump()
            saved_plan.append(deepcopy(plan.model_dump()))
            current = runtime.store.get(o.owner, o.research["id"], task["id"])
            stopped = runtime.store.command(
                o.owner,
                o.research["id"],
                "stop",
                TaskCommand(operation_id=str(uuid4()), expected_version=current["version"]),
                task["id"],
            )
            assert stopped["input"] == frozen_input
            inspected.append(row["generation"])
            return TaskResult(text="Synthetic stopped output must be discarded.").model_dump()

        monkeypatch.setattr(o.service, "plan", counted_plan)
        monkeypatch.setattr(o.service, "input", counted_input)
        monkeypatch.setattr(runtime, "_assist", read_then_stop)
        runtime._work(o.owner, o.research["id"], task)
        stopped = runtime.store.get(o.owner, o.research["id"], task["id"])
        assert stopped["status"] == "stopped" and stopped["result"] is None
        assert inspected == [task["generation"]] and len(saved_plan) == 1
        original_ref = saved_plan[0]["result_ref"]

        research = o.service.research.get(o.owner, o.research["id"])
        response = o.a.put(
            f"/api/researches/{research['id']}/view",
            json=op(
                expected_version=research["view_version"],
                view={
                    **research["view"],
                    "center": "exploration",
                    **{key: None for key in research["view"] if key.startswith("analysis_")},
                },
            ),
        )
        assert response.status_code == 200, response.text
        continued = runtime.store.command(
            o.owner,
            o.research["id"],
            "continue",
            TaskCommand(operation_id=str(uuid4()), expected_version=stopped["version"]),
            task["id"],
        )
        assert continued["id"] == task["id"]
        assert continued["generation"] > stopped["generation"] > task["generation"]
        assert continued["input"] == frozen_input
        assert not runtime.store.write(
            task["id"], task["generation"], "result", {}, status="succeeded"
        )
        runtime._work(o.owner, o.research["id"], task)
        assert inspected == [task["generation"]]

        async def inspect_continue(tools, ctx, row, emit):
            assert row["id"] == task["id"] and row["generation"] == continued["generation"]
            assert ctx.research == frozen_input
            assert ctx.references == frozen_references
            assert_not_hydrated(ctx, {original_ref})
            artifacts = runtime.store.artifacts(o.owner, o.research["id"], row["id"])
            assert artifacts[original_ref] == saved_plan[0]
            assert artifacts[original_ref]["data"]["value"]["plan"]["id"] == o.plan["id"]
            plan = tools.call(ctx, "analysis.plan", {"plan_id": o.plan["id"], "revision": 1})
            assert plan.status == "ok", plan
            ready = tools.call(ctx, "analysis.input", {"input_job_id": "input-job"})
            assert ready.status == "ok", ready
            inspected.append(row["generation"])
            return TaskResult(
                text="Synthetic resumed task reread its frozen ready input."
            ).model_dump()

        monkeypatch.setattr(runtime, "_assist", inspect_continue)
        runtime._work(o.owner, o.research["id"], continued)
        assert_succeeded(runtime, o, continued)
        assert inspected == [task["generation"], continued["generation"]]
        assert calls == [
            ("plan", o.plan["id"], 1),
            ("plan", o.plan["id"], 1),
            ("input", "input-job", o.input_id),
        ]
        finished = runtime.store.get(o.owner, o.research["id"], task["id"])
        assert finished["input"] == frozen_input
        assert (
            runtime.store.artifacts(o.owner, o.research["id"], task["id"])[original_ref]
            == saved_plan[0]
        )
        assert not o.service.executor.calls
    finally:
        runtime.close()
