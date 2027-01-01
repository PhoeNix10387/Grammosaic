"""A message's interpretation is bound once and checked against actual operations."""

import pytest

from grammosaic.assistant.tools.types import ToolFailure, available_under, operation_effects
from grammosaic.assistant.workflows.runner import ResearchAgent
from grammosaic.errors import InvalidAuthorizationError
from grammosaic.platform.request_scope import SCOPE_SCHEMA, RequestScope
from grammosaic.research import mandates
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
from tests.fixtures.assistant.actions import start, tools


def scope(mode, products=(), forbid=()):
    return dict(mode=mode, target="原表", products=list(products), forbid=list(forbid))


def running(lab, text, **kwargs):
    row = start(lab, text, **kwargs)
    assert lab.runtime.store.write(row["id"], 1, "progress", {}, status="running")
    return tools(lab, row)


@pytest.mark.parametrize("initial", [
    scope("read"), None, {"mode": "research"}, {**scope("delegate"), "grant": True},
])
def test_lookup_never_starts_new_analysis_even_through_mixed_read_tools(action_lab, initial):
    lab = action_lab
    tool, ctx = running(lab, "不要自主研究，也不必重算。解释原表就行。")
    try:
        current = tool.bind_scope(ctx, initial)
        assert current["mode"] == "read"
        assert current == tool.bind_scope(ctx, scope("delegate", ["report"]))
        agent = ResearchAgent(tool, ctx)
        agent.restrict_operations({}, current)
        for name, args in [
            ("code.execute", {}),
            ("code.workspace", {"action": "fork"}),
            ("code.edit", {}),
            ("project.edit", {"action": "replace"}),
            ("workspace.delegation.start", {"authorization_excerpt": "自主研究"}),
            ("exploration.sensitivity", {}),
            ("exploration.form", {"mode": "create"}),
            ("exploration.imputation", {"mode": "estimate"}),
            ("exploration.sample", {"view": "table"}),
            ("exploration.sample", {"estimate": {}}),
            ("exploration.sample", {"weighting": {}}),
            ("workspace.report.generate", {}),
            ("materials.transform", {}),
            ("workspace.judgment.save", {}),
            ("code.artifact.replace", {}),
        ]:
            assert name in tool.tools
            with pytest.raises(ToolFailure) as exc:
                tool.call(ctx, name, args)
            assert exc.value.code == "invalid_authorization", name
        for name, args in [
            ("code.workspace", {"action": "read"}),
            ("project.inspect", {"action": "search"}),
            ("exploration.form", {"mode": "read"}),
            ("exploration.imputation", {"mode": "coverage"}),
            ("exploration.sample", {}),
        ]:
            item = tool.tools[name]
            assert available_under(item, tool.limits)
            assert not operation_effects(item, args)
            schema = agent.tool_schema(name)
            fields = schema["properties"]
            assert set(schema.get("required", [])) <= fields.keys()
            if name == "exploration.sample":
                assert not {"estimate", "weighting"} & fields.keys()
                assert "table" not in fields["view"]["enum"]
            elif name == "code.workspace":
                assert not {"create", "fork"} & set(fields["action"]["enum"])
            elif name != "project.inspect":
                assert fields["mode"]["const"] == args["mode"]
    finally:
        tool.close()


def test_scope_intersects_host_action_and_holds_at_commit(action_lab):
    lab = action_lab
    tool, ctx = running(lab, "只把已有结果写成报告。", requested_output="report")
    try:
        # Even an incorrectly broad model interpretation cannot exceed the report action.
        tool.bind_scope(ctx, scope("delegate", ["report"], ["external"]))
        assert tool.limits == mandates.REPORT_ONLY | {"external"}
        with pytest.raises(ToolFailure) as exc:
            tool.call(ctx, "code.execute", {})
        assert exc.value.code == "invalid_authorization"
        with lab.service.database.session() as session:
            task = session.get(TaskRow, ctx.task_id)
            assert mandates.review_limits(session, task) == mandates.READ_ONLY | {"external"}
            mandates.check_operation(session, task, {"report"})
            for effect in ("report", "compute"):
                with pytest.raises(InvalidAuthorizationError):
                    mandates.check_operation(session, task, {effect}, review=True)
            with (
                mandates.performing(task.id, task.generation, {"compute"}),
                pytest.raises(InvalidAuthorizationError),
            ):
                lab.service.check_task(session, ctx.research_id, {
                    "task_id": task.id, "generation": task.generation,
                })
            with pytest.raises(InvalidAuthorizationError):
                mandates.check_operation(session, task, {"external"})
    finally:
        tool.close()


def test_separate_trial_allows_computation_but_cannot_replace_the_original(action_lab):
    lab = action_lab
    tool, ctx = running(lab, "另做试算，先别替换原表。")
    try:
        tool.bind_scope(ctx, scope("trial", ["table"]))
        assert available_under(tool.tools["code.execute"], tool.limits)
        assert available_under(tool.tools["code.workspace"], tool.limits)
        assert not available_under(tool.tools["code.edit"], tool.limits)
        assert not available_under(tool.tools["project.edit"], tool.limits)
        with lab.service.database.session() as session:
            task = session.get(TaskRow, ctx.task_id)
            mandates.check_operation(session, task, {"compute"})
            for name in ("code.artifact.replace", "workspace.judgment.save",
                         "workspace.delegation.start", "workspace.report.generate"):
                item = tool.tools[name]
                assert not available_under(item, tool.limits)
                with pytest.raises(InvalidAuthorizationError):
                    mandates.check_operation(session, task, operation_effects(item, {}))
    finally:
        tool.close()


def test_exact_saved_materials_can_be_paged_without_reopening_sample_selection():
    from types import SimpleNamespace

    from grammosaic.assistant.tools.types import captured_selections

    tool = SimpleNamespace(name="exploration.read")
    query = {"input_materials": [{"id": "A", "included_codes": ["A-1"]}], "variables": ["A"]}
    args = {"query": query}
    ctx = SimpleNamespace(captured_selections=captured_selections(
        [], None, {"readers": [{"tool": tool.name, "arguments": args}]},
    ))
    assert not available_under(tool, mandates.READ_ONLY)
    assert available_under(tool, mandates.READ_ONLY, ctx)
    assert not operation_effects(tool, {"query": {**query, "offset": 50, "limit": 10}}, ctx)
    for update in (dict(input_materials=[{"id": "A", "included_codes": ["A-0"]}]),
                   dict(family_roots=["family"]), dict(variables=["B"])):
        assert operation_effects(tool, {"query": {**query, **update}}, ctx) == {"compute"}


@pytest.mark.parametrize("initial,allowed", [
    (scope("research"), set()),
    (scope("delegate", ["table"]), set()),
    (scope("trial", ["report_suggestion"]), set()),
    (scope("read", ["report", "report_suggestion"]), set()),
    (scope("report", ["report_suggestion"], ["report"]), set()),
    (scope("research", ["report", "report_suggestion"], ["report"]), set()),
    (scope("research", ["report_suggestion"], ["adopt"]), {"report_suggestion"}),
    (scope("report", ["report_suggestion"]), {"report_suggestion"}),
    (scope("delegate", ["report_suggestion"]), {"report_suggestion"}),
    (scope("report"), {"report", "report_suggestion"}),
    (scope("research", ["report"]), {"report", "report_suggestion"}),
    (scope("research", ["report", "report_suggestion"]), {"report", "report_suggestion"}),
])
def test_suggestion_cannot_expand_a_report_grant(initial, allowed):
    from types import SimpleNamespace

    assert "report_suggestion" in SCOPE_SCHEMA["properties"]["products"]["items"]["enum"]
    assert RequestScope.model_validate(initial, strict=True).model_dump() == initial
    limits = mandates.limits_for(initial)
    assert {"report", "report_suggestion"} - limits == allowed
    tool = SimpleNamespace(name="workspace.report.generate")
    assert available_under(tool, limits) == bool(allowed)


def _maintained_report(lab):
    from tests.fixtures.assistant.report_author import draft, publish_report

    tool, ctx = running(lab, "请交付报告。", requested_output="report")
    try:
        current = tool.bind_scope(ctx, scope("report", ["report", "report_suggestion"]))
        assert current["products"] == ["report", "report_suggestion"]
        doc = draft(tool.call(ctx, "workspace.read", {}).result_ref)
        result = tool.call(ctx, "workspace.report.generate", {"report": doc})
        paper = result.data["value"]["report_id"]
        publish_report(lab.a, tool, ctx, lab.runtime.store, paper)
        lab.a.put(lab.root + "/reports/primary", json={
            "report_id": paper, "expected": None, "maintain": True,
        }).raise_for_status()
        assert lab.runtime.store.write(
            ctx.task_id, 1, "result", {"text": "已交付。"}, status="succeeded",
        )
        return paper, doc
    finally:
        tool.close()


def test_suggestion_discovery_cannot_offer_a_draft_or_publication(action_lab):
    from grammosaic.assistant.tools.discovery import open_routes

    name = "workspace.report.generate"
    tool, ctx = running(action_lab, "只在主报告上提出修改建议。", requested_output="report")
    try:
        current = tool.bind_scope(ctx, scope("report", ["report_suggestion"]))
        assert current["products"] == ["report_suggestion"]
        agent = ResearchAgent(tool, ctx)
        agent.requirements.discoverable_tools = list(tool.tools)
        agent.requirements.allowed_tools = ["workspace.report.read"]
        agent.requirements.requested_output = "report"
        agent.draft_delivery = "earlier"
        frame = {"saved_report_draft": "earlier", "requested_output": "report"}
        agent.restrict_operations(frame, current)
        assert agent.draft_delivery is agent.requirements.requested_output is None
        assert frame == {"operation_scope": current}
        assert "workspace.report.progress" not in agent.permitted_routes()
        assert name in open_routes(agent, ["discover:suggestion"])["opened_tools"]
        for route in ("report", "revise or publish report", name):
            open_routes(agent, [route])
            for hosted in (True, False):
                functions, _, _ = agent.native_surface(hosted=hosted)
                menu = {f["name"]: f for f in functions}
                schema = menu["workspace__report__generate"]["parameters"]
                fields = schema["properties"]
                assert set(fields) == {
                    "report_id", "suggestion", "complete", "text_edits", "citation_edits",
                }
                assert fields["complete"]["enum"] == [False]
                assert {"report_id", "suggestion"} <= set(schema["required"])
                assert "Publish standalone" not in menu["finish"]["description"]
    finally:
        tool.close()


def test_suggestion_authorization_on_a_maintained_report(action_lab):
    from grammosaic.research.report_delivery import saved_draft_id

    lab = action_lab
    name = "workspace.report.generate"
    paper, doc = _maintained_report(lab)
    tool, ctx = running(lab, "根据核对结果给主报告提修改建议，先别定稿。")
    try:
        current = tool.bind_scope(ctx, scope("research", ["report_suggestion"], ["adopt"]))
        assert current["products"] == ["report_suggestion"]
        assert current == tool.bind_scope(ctx, scope("report", ["report"]))
        args = dict(
            report_id=paper, suggestion="Clarify scope.", complete=False,
            text_edits=[dict(claim_path="title", before="Evidence brief", after="Scope")],
        )
        for update in (
            {"complete": True}, {"suggestion": None}, {"suggestion": " "}, {"report_id": None},
            {"text_edits": []}, {"report": doc}, {"revision_of": paper},
            {"closure_record_id": "review"}, {"delegation_id": "mandate"},
        ):
            with pytest.raises(ToolFailure) as exc:
                tool.call(ctx, name, {**args, **update})
            assert exc.value.code == "invalid_authorization"
        with pytest.raises(ToolFailure) as exc:
            tool.call(ctx, "workspace.delegation.start", {"requested_outputs": ["report"]})
        assert exc.value.code == "invalid_authorization"
        result = tool.call(ctx, name, args)
        assert result.status == "ok", result.error
        assert result.data["value"]["awaiting_researcher"]
        with lab.service.database.session() as session:
            task = session.get(TaskRow, ctx.task_id)
            assert saved_draft_id(session, task) is None
            effects = operation_effects(tool.tools[name], args)
            assert effects == {"report_suggestion"}
            with pytest.raises(InvalidAuthorizationError):
                mandates.check_operation(session, task, effects, review=True)
            original = task.payload
            for update in (
                {"withdrawn": True}, {"work_resolution": {"disposition": "stopped"}},
                {"work_resolution": {"disposition": "superseded"}}, {"background_delivery": True},
            ):
                task.payload = {**original, **update}
                with pytest.raises(InvalidAuthorizationError):
                    mandates.check_operation(session, task, effects)
    finally:
        tool.close()
