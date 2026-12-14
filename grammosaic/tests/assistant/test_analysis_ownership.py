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
    tools.service.relationships = SimpleNamespace(plans=lambda *args, **kwargs: [])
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


def test_assistant_and_workbench_share_question_versions_and_actual_origin(work):
    tools, ctx = work
    analysis = save_method(tools, ctx, "Explore").data["analysis"]
    path = checked(tools, ctx, "workspace.read", part="inquiry").data["inquiry"]
    assert path["analyses"] == [{"id": analysis["id"], "title": "Explore", "tables": []}]
    body = dict(operation_id=str(uuid4()), content={
        "kind": "question", "text": "What changed?",
        "uses": [{"analysis_id": analysis["id"], "purpose": "Measure the difference"}],
    })
    result = checked(tools, ctx, "workspace.inquiry.save", **body)
    item = result.data["value"]
    assert item["origin"]["actor"] == "assistant"
    assert item["origin"]["task_id"] == ctx.task_id
    assert item["origin"]["message_event_id"]
    assert checked(tools, ctx, "workspace.inquiry.save", **body).data == result.data
    view = checked(tools, ctx, "workspace.read", part="inquiry")
    assert compact(view.model_dump(mode="json"))["data"]["inquiry"]["items"] == [item]
    from grammosaic.research.inquiry import versions

    saved, = versions(tools.service, ctx.owner, ctx.research_id, item["id"])
    assert saved.model_dump(mode="json") == item


def test_scoped_findings_tool_reads_and_revises_without_overriding_the_researcher(work):
    from grammosaic.research.judgment_decisions import save as decide
    from grammosaic.research.judgment_state import DecideJudgment
    from grammosaic.research.records import SaveResearchRecord, save

    tools, ctx = work
    args = tools.service, ctx.owner, ctx.research_id
    question = checked(
        tools,
        ctx,
        "workspace.inquiry.save",
        operation_id=str(uuid4()),
        content=dict(kind="question", text="Which interpretation holds?"),
    ).data["value"]
    qid = question["id"]
    claim = save(
        *args,
        SaveResearchRecord(
            operation_id=str(uuid4()),
            record_type="finding",
            judgment_kind="hypothesis",
            basis="inference",
            title="Contact",
            summary="Contact may contribute.",
            content="Contact may contribute.",
        ),
    )
    action = "workspace.judgment.save"
    base = dict(question_id=qid, record_id=claim.id)
    applied = checked(
        tools,
        ctx,
        action,
        operation_id=str(uuid4()),
        reason="Check later.",
        decision=dict(kind="apply", **base),
    ).data["value"]
    assert applied["origin"]["task_id"] == ctx.task_id
    assert applied["origin"]["message_event_id"]
    adopted = decide(
        *args,
        DecideJudgment(
            operation_id=str(uuid4()),
            reason="Still plausible.",
            decision=dict(kind="retain", previous_id=applied["id"], **base),
        ),
    )
    challenge = checked(
        tools,
        ctx,
        action,
        operation_id=str(uuid4()),
        reason="Contrary evidence.",
        decision=dict(kind="challenge", previous_id=adopted.id, **base),
    ).data["value"]
    denied = tools.call(
        ctx,
        action,
        dict(
            operation_id=str(uuid4()),
            reason="Remove.",
            decision=dict(kind="withdraw", previous_id=challenge["id"], **base),
        ),
    )
    assert denied.status == "error"
    result = checked(tools, ctx, "workspace.read", part="judgments", question_id=qid)
    value = compact(result.model_dump(mode="json"))["data"]["judgments"]
    (answer,) = value["answers"]
    assert answer["status"] == "pending"
    assert answer["causes"][0]["id"] == challenge["id"]
    assert answer["statement"] == claim.summary
    assert "changes" not in value
    history = checked(
        tools, ctx, "workspace.read", part="judgments", question_id=qid, mode="history"
    )
    assert [c["origin"]["actor"] for c in history.data["judgments"]["changes"]] == [
        "assistant",
        "user",
        "assistant",
    ]
