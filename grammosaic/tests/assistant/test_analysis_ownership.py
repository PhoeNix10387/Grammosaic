"""Assistant work uses the same explicit analysis directory as the workbench."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.assistant.tasks.context import research_content, worker_context
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.fixture
def work(tools):
    tools.service.config = tools.config
    tools.service.relationships = SimpleNamespace(plans=lambda *args: [])
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        "alice",
        study["id"],
        "start",
        StartTask(operation_id=str(uuid4()), expected_version=study["version"], question="Explore"),
    )
    store.write(task["id"], task["generation"], "progress", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    return tools, ctx


def checked(tools, ctx, name, **arguments):
    result = tools.call(ctx, name, arguments)
    assert result.status == "ok", result.error
    return result


def save_method(tools, ctx, title, analysis_id=None):
    return checked(
        tools,
        ctx,
        "workspace.plan.save",
        operation_id=str(uuid4()),
        title=title,
        plan_id=None,
        expected_version=None,
        analysis_id=analysis_id,
    )


def test_methods_create_analysis_automatically_and_comparisons_continue_exact_one(work):
    tools, ctx = work
    first = save_method(tools, ctx, "Same label")
    second = save_method(tools, ctx, "Same label")
    analysis = first.data["analysis"]
    assert analysis["id"] != second.data["analysis"]["id"]
    comparison = save_method(tools, ctx, "Comparison", analysis["id"])
    assert comparison.data["analysis"]["workspace_plan_ids"] == [
        first.data["value"]["id"],
        comparison.data["value"]["id"],
    ]
    original = checked(tools, ctx, "workspace.plan.read", plan_id=first.data["value"]["id"])
    assert original.data["analysis"]["id"] == analysis["id"]
    assert compact(original.model_dump(mode="json"))["data"]["analysis"]["id"] == analysis["id"]
    directory = checked(tools, ctx, "workspace.read")
    assert len(directory.data["analyses"]) == 2
    assert directory.data["analyses"] == directory.data["value"]["analyses"]
    projected = compact(directory.model_dump(mode="json"))
    assert projected["data"]["analyses"] == directory.data["analyses"]
    state = tools.service.get(ctx.owner, ctx.research_id)
    assert research_content(state)["analyses"] == directory.data["analyses"]
    ctx.research = state
    frame = worker_context(ctx, {}, "Continue", None, {}, [])
    assert frame["research_state"]["analyses"] == directory.data["analyses"]


@pytest.mark.parametrize("legacy", [False, True], ids=["creation-links", "older-receipts"])
def test_edit_inherits_prefix_plan_and_analysis_but_not_a_revised_sibling_plan(work, legacy):
    from sqlalchemy import select
    from grammosaic.app.storage import ActivitySourceRow

    tools, prefix = work
    store = TaskStore(tools.service, tools.config)
    rid = prefix.research_id

    def turn(question, **location):
        task = store.command("alice", rid, "start", StartTask(
            operation_id=str(uuid4()), expected_version=tools.service.get("alice", rid)["version"],
            question=question, **location,
        ))
        store.write(task["id"], 1, "progress", {}, status="running")
        ctx = tools.begin("alice", rid)
        ctx.task_id, ctx.task_generation = task["id"], 1
        return ctx

    shared = save_method(tools, prefix, "Common method").data
    original = turn("Build a second method", parent_id=prefix.task_id)
    discarded = save_method(tools, original, "Old method").data
    later = turn("Revise it", parent_id=original.task_id)
    checked(tools, later, "workspace.plan.save", operation_id=str(uuid4()),
            plan_id=discarded["value"]["id"], expected_version=discarded["value"]["version"],
            title="Revised old method")
    if legacy:
        with tools.service.database.session() as session:
            for row in session.scalars(select(ActivitySourceRow).where(
                ActivitySourceRow.research_id == rid, ActivitySourceRow.kind.in_(("plan", "analysis")),
            )):
                if "creator_task_id" in row.payload:
                    row.payload = {k: v for k, v in row.payload.items() if k != "creator_task_id"}
            session.commit()
    edited = turn("Take another approach", edit_of_task_id=original.task_id)
    directory = checked(tools, edited, "workspace.read").data["value"]
    assert [p["id"] for p in directory["plans"]] == [shared["value"]["id"]]
    assert [a["id"] for a in directory["analyses"]] == [shared["analysis"]["id"]]
    retained = tools.service.get("alice", rid)["plans"]
    assert any(p["title"] == "Revised old method" for p in retained)


def test_code_receipts_and_original_reads_keep_exact_ownership_without_running_code(
    work, monkeypatch
):
    tools, ctx = work
    # Exercise persistence and registered dispatch; substitute only the external process.
    process = SimpleNamespace(returncode=0, poll=lambda: 0)
    monkeypatch.setattr(
        "grammosaic.research.code._sandbox", lambda *a: (["synthetic"], "synthetic")
    )
    monkeypatch.setattr("grammosaic.research.code.subprocess.Popen", lambda *a, **kw: process)
    monkeypatch.setattr("grammosaic.research.code._kill", lambda *a: None)
    first = checked(
        tools, ctx, "code.execute", title="Same label", language="python", code="# synthetic"
    )
    analysis = first.data["value"]["analysis"]
    assert first.data["value"]["status"] == "succeeded"
    unrelated = save_method(tools, ctx, "Same label")
    continued = checked(
        tools,
        ctx,
        "code.execute",
        title="Comparison",
        language="python",
        code="# synthetic",
        analysis_id=analysis["id"],
    )
    assert continued.data["value"]["analysis"]["code_run_ids"] == [
        first.data["value"]["id"],
        continued.data["value"]["id"],
    ]
    original = checked(tools, ctx, "code.read", run_id=first.data["value"]["id"])
    assert original.data["value"]["analysis"]["id"] == analysis["id"]
    assert original.data["value"]["analysis"]["id"] != unrelated.data["analysis"]["id"]


def test_independent_and_attached_views_preserve_user_trial_and_original_reference(
    work, monkeypatch
):
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.data.exploration.types import ExplorationResult
    from grammosaic.research.materials import material_for
    from grammosaic.research.objects import ResearchTrial

    tools, ctx = work
    material = material_for(
        {
            "measurement": {"id": "grambank:synthetic", "sha256": "synthetic"},
            "name": "Synthetic material",
            "scope": {"kind": "language"},
        }
    )
    trial = ResearchTrial(
        id="trial",
        version=2,
        variables=[{**material, "id": "user-draft"}],
        focus={"variable_ids": ["user-draft"], "sample_variables": ["user-draft"]},
    ).model_dump(mode="json")
    with tools.service.database.session() as session:
        record = session.get(ResearchRecord, ctx.research_id)
        record.payload = {**record.payload, "materials": [material], "trial": trial}
        session.commit()
    before = deepcopy(tools.service.get(ctx.owner, ctx.research_id))
    data = ExplorationResult(
        read_assets_id="synthetic",
        query={"variables": [material["id"]]},
        scope_basis="synthetic",
        variables=[],
        observations=[],
        total=0,
        offset=0,
        limit=1,
        has_more=False,
        conditions=[],
        topology={
            "read_assets_id": "synthetic",
            "glottolog_source": None,
            "glottolog_table_content_id": None,
            "language_count": 0,
            "unknown_language_count": 0,
            "nodes": [],
            "edges": [],
            "display_root_ids": [],
            "missing_node_ids": [],
            "languages": [],
        },
        descriptive={
            "variables": [],
            "sample_variables": [material["id"]],
            "basis": "language_equal",
            "candidate_unit": "original_language",
            "missing_pattern_unit": "original_language",
            "candidate_units": 0,
            "common_units": 0,
            "common_member_keys": [],
            "language_count": 0,
            "society_count": 0,
            "contribution_count": 0,
            "total_weight": 0,
            "missing_patterns": [],
        },
    )
    monkeypatch.setattr(tools.service, "read_exploration", lambda *a, **kw: data)
    independent = checked(
        tools,
        ctx,
        "workspace.visualize",
        operation_id=str(uuid4()),
        title="Independent",
        material_ids=[material["id"]],
    )
    assert independent.data["value"]["analysis"] is None
    assert tools.service.get(ctx.owner, ctx.research_id)["analyses"] == []
    method = save_method(tools, ctx, "Analysis")
    attached = checked(
        tools,
        ctx,
        "workspace.visualize",
        operation_id=str(uuid4()),
        title="Attached",
        material_ids=[material["id"]],
        analysis_id=method.data["analysis"]["id"],
    )
    assert attached.data["value"]["analysis"]["visualization_ids"] == [attached.data["value"]["id"]]
    original = checked(
        tools,
        ctx,
        "workspace.visualization.read",
        **{
            key: value
            for key, value in independent.data["value"]["reference"].items()
            if key != "kind"
        },
    )
    assert original.data["value"]["analysis"] is None
    assert original.data["value"]["request"]["visualization_id"] == independent.data["value"]["id"]
    after = tools.service.get(ctx.owner, ctx.research_id)
    assert after["trial"] == before["trial"]
    assert after["exploration"] == before["exploration"]
    assert after["view"] == before["view"]


def test_analysis_naming_updates_exact_saved_item_and_preserves_original_work(work, monkeypatch):
    tools, ctx = work
    process = SimpleNamespace(returncode=0, poll=lambda: 0)
    monkeypatch.setattr(
        "grammosaic.research.code._sandbox", lambda *a: (["synthetic"], "synthetic")
    )
    monkeypatch.setattr("grammosaic.research.code.subprocess.Popen", lambda *a, **kw: process)
    monkeypatch.setattr("grammosaic.research.code._kill", lambda *a: None)
    first = checked(
        tools,
        ctx,
        "code.execute",
        title="核对完整输入格式与单位",
        language="python",
        code="# synthetic",
    )
    original = first.data["value"]
    analysis_id = original["analysis"]["id"]
    method = save_method(tools, ctx, "Actual method", analysis_id)
    other = save_method(tools, ctx, "核对完整输入格式与单位")
    before = deepcopy(tools.service.get(ctx.owner, ctx.research_id))
    args = dict(
        operation_id=str(uuid4()),
        analysis_id=analysis_id,
        title="社会组织与语言事件",
        question="社会组织与语言事件之间有什么关系？",
    )
    saved = checked(tools, ctx, "workspace.analysis.save", **args)
    repeated = checked(tools, ctx, "workspace.analysis.save", **args)
    assert repeated.data == saved.data
    analysis = saved.data["value"]
    assert analysis["id"] == analysis_id
    assert analysis["title"] == args["title"] and analysis["question"] == args["question"]
    assert analysis["code_run_ids"] == [original["id"]]
    assert analysis["workspace_plan_ids"] == [method.data["value"]["id"]]
    after = tools.service.get(ctx.owner, ctx.research_id)
    assert next(a for a in after["analyses"] if a["id"] == other.data["analysis"]["id"]) == (
        next(a for a in before["analyses"] if a["id"] == other.data["analysis"]["id"])
    )
    assert {k: v for k, v in after.items() if k not in {"analyses", "updated_at"}} == {
        k: v for k, v in before.items() if k not in {"analyses", "updated_at"}
    }
    read = checked(tools, ctx, "code.read", run_id=original["id"])
    assert read.data["value"]["analysis"] == analysis
    assert read.data["value"]["title"] == original["title"]
    directory = checked(tools, ctx, "workspace.read")
    assert analysis in directory.data["analyses"]


def test_analysis_naming_requires_exact_target_and_respects_task_stop(work):
    from grammosaic.app.storage import TaskRow

    tools, ctx = work
    first = save_method(tools, ctx, "Original")
    analysis = first.data["analysis"]
    invalid = tools.call(
        ctx,
        "workspace.analysis.save",
        dict(operation_id=str(uuid4()), title="Missing target", question="Question"),
    )
    assert invalid.status == "error"
    unknown = tools.call(
        ctx,
        "workspace.analysis.save",
        dict(
            operation_id=str(uuid4()), analysis_id="analysis:unknown", title="Unknown", question="Q"
        ),
    )
    assert unknown.status == "error"
    with tools.service.database.session() as session:
        task = session.get(TaskRow, ctx.task_id)
        task.status = "stopped"
        task.generation += 1
        session.commit()
    stopped = tools.call(
        ctx,
        "workspace.analysis.save",
        dict(operation_id=str(uuid4()), analysis_id=analysis["id"], title="Late", question="Q"),
    )
    assert stopped.status == "error"
    state = tools.service.get(ctx.owner, ctx.research_id)
    assert next(a for a in state["analyses"] if a["id"] == analysis["id"]) == analysis
