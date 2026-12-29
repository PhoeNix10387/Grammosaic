"""Assistant script editing and execution use pinned, scoped source revisions."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.assistant.tools.native_schema import function_parameters
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.code import CodeRun
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_workspace_tool_lists_edits_reads_and_forks_owned_revisions(tools):
    ctx = begin(tools)

    def workspace(**arguments):
        result = tools.call(ctx, "code.workspace", arguments)
        assert result.status == "ok", result
        return result.model_dump()

    assert workspace(action="list")["data"]["value"]["files"] == []
    created = workspace(action="create", name="calc.py", text="x = 1\nprint(x)\n")
    assert "text" not in compact(created)["data"]["value"]
    assert "input" not in compact(created)
    first = created["data"]["value"]["revision"]
    reading = workspace(action="read", name="calc.py", revision=first, line_count=1)
    read = compact(reading)["data"]["value"]
    assert read["text"] == "x = 1\n"
    next_reading = workspace(**read["next_read"]["arguments"])
    assert compact(next_reading)["data"]["value"]["text"] == "print(x)\n"
    updated = _script_call(
        tools, ctx, "code.edit", name="calc.py",
        edits=[{"old_text": "x = 1", "new_text": "x = 2"}],
    ).data["value"]
    assert updated["revision"] != first
    assert workspace(action="list")["data"]["value"]["files"][0]["revision"] == updated["revision"]
    fork = workspace(
        action="fork", name="original.py",
        from_name="calc.py", from_revision=first,
    )["data"]["value"]
    assert fork["start_line"] == 1
    assert (
        fork["text"]
        == workspace(**fork["read"]["arguments"])["data"]["value"]["text"]
        == "x = 1\nprint(x)\n"
    )
    assert fork["execute"]["arguments"]["workspace_snapshot"]["files"] == [
        {"name": "original.py", "revision": fork["revision"]},
    ]
    long_text = "x = 1  #" + "n" * 9000
    workspace(action="create", name="large.py", text=long_text)
    large = workspace(action="fork", name="copy.py", from_name="large.py")["data"]["value"]
    assert "text" not in large
    assert workspace(**large["read"]["arguments"])["data"]["value"]["text"] == long_text
    other_study = begin(tools)
    assert tools.call(other_study, "code.workspace", {
        "action": "read", "name": "calc.py", "revision": first,
    }).status == "error"


def test_readers_for_success_dont_auto_open_the_script_editor_or_every_optional_binding():
    allowed = {"code.artifact", "code.read", "code.workspace", "workspace.read"}
    value = {
        "status": "succeeded",
        "workspace_import": {"tool": "code.workspace", "arguments": {"action": "fork"}},
        "saved_tables": [{"basis_read": {"tool": "workspace.read", "arguments": {}}}],
    }
    result = {
        "tool": "code.execute", "projection": "code_execution_receipt", "data": {"value": value},
        "run_read": {"tool": "code.read", "arguments": {"run_id": "saved"}},
        "read": {"tool": "code.artifact", "arguments": {"name": "out.csv"}},
    }
    assert direct_readers(allowed, result) == ["code.artifact","code.read"]
    assert direct_readers(allowed, value) == ["code.workspace","workspace.read"]
    value["status"] = "failed"
    assert set(direct_readers(allowed, result)) == allowed


def _script_call(tools, ctx, tool, **arguments):
    result = tools.call(ctx, tool, arguments)
    assert result.status == "ok", result
    return result


def test_code_edit_uses_own_source_receipt_and_saves_an_atomic_revision(tools):
    ctx = begin(tools)
    agent = ResearchAgent(tools, ctx, TaskRequirements(
        allowed_tools=[], discoverable_tools=["code.workspace", "code.edit"],
    ))
    assert "code.edit" in agent.open_tools(["code.workspace"])["available_tools"]
    assert set(agent.tool_schema("code.edit")["properties"]) == {"name", "base_revision", "edits"}
    assert "edit" not in agent.tool_schema("code.workspace")["properties"]["action"]["enum"]
    created = _script_call(
        tools, ctx, "code.workspace", action="create", name="calc.py",
        text="x = 1\nprint(x)\n",
    ).data["value"]
    assert created["execute"]["arguments"] == {
        "title": "calc.py", "language": "python",
        "workspace_snapshot": {"entry": "calc.py", "files": [
            {"name": "calc.py", "revision": created["revision"]},
        ]},
    }
    first = {"old_text": "x = 1", "new_text": "x = 2"}
    edit = {"name": "calc.py", "edits": [
        first, {"old_text": "x = 2\nprint(x)", "new_text": "x = 3\nprint(x + 1)"},
    ]}
    other = tools.begin(ctx.owner, ctx.research_id)
    other.results.update(ctx.results)
    _script_call(tools, other, "code.workspace", action="list")
    _script_call(tools, other, "code.workspace", action="search", name="calc.py", query="x = 1")
    rejected = tools.call(other, "code.edit", edit)
    assert rejected.status == "error"
    assert "Read calc.py before editing" in rejected.error.message

    failed = tools.call(ctx, "code.edit", {**edit, "edits": [
        first, {"old_text": "unmatched", "new_text": "print(0)"},
    ]})
    assert "Edit 2 in calc.py was not found. No edits were saved." in failed.error.message
    assert "input" not in compact(failed.model_dump())
    changed = _script_call(tools, ctx, "code.edit", **edit).data["value"]
    assert changed["parent_revision"] == created["revision"]
    assert changed["generation"] == 2
    next_edit = _script_call(tools, ctx, "code.edit", name="calc.py", edits=[
        {"old_text": "x + 1", "new_text": "x + 2"},
    ]).data["value"]
    assert next_edit["parent_revision"] == changed["revision"]
    assert _script_call(tools, ctx, "code.workspace", **next_edit["read"]["arguments"]).data[
        "value"
    ]["text"] == "x = 3\nprint(x + 2)\n"


def test_code_edit_rejects_stale_source_until_the_current_source_is_read(tools):
    ctx = begin(tools)
    initial = _script_call(
        tools, ctx, "code.workspace", action="create", name="calc.py",
        text="x = 1\nprint(x)\n",
    ).data["value"]
    other = tools.begin(ctx.owner, ctx.research_id)
    _script_call(tools, other, "code.workspace", action="read", name="calc.py")
    changed = _script_call(tools, other, "code.edit", name="calc.py", edits=[
        {"old_text": "print(x)", "new_text": "print(x + 1)"},
    ]).data["value"]
    args = {"name": "calc.py", "edits": [{"old_text": "x = 1", "new_text": "x = 3"}]}
    for revision in (None, initial["revision"]):
        if revision is not None:
            _script_call(
                tools, ctx, "code.workspace", action="read", name="calc.py", revision=revision,
            )
        stale = tools.call(ctx, "code.edit", args)
        assert stale.error.code == "stale_version"
        assert "without a revision" in stale.error.message
        assert "targeted line 1" in stale.error.message
        assert "start_line=1 and line_count=20" in stale.error.message
    _script_call(tools, ctx, "code.workspace", action="read", name="calc.py")
    updated = _script_call(tools, ctx, "code.edit", **args).data["value"]
    assert updated["parent_revision"] == changed["revision"]
    assert _script_call(tools, ctx, "code.workspace", **updated["read"]["arguments"]).data[
        "value"
    ]["text"] == "x = 3\nprint(x + 1)\n"


def test_explicit_prior_revision_survives_new_turn_and_checks_active_branch(tools):
    from sqlalchemy import update

    from grammosaic.storage.workspace import CodeFileRevisionRow

    first_turn = begin(tools)
    initial = _script_call(
        tools, first_turn, "code.workspace", action="create", name="calc.py",
        text="x = 1\nprint(x)\n",
    ).data["value"]
    next_turn = tools.begin(first_turn.owner, first_turn.research_id)
    args = {"name": "calc.py", "base_revision": initial["revision"], "edits": [
        {"old_text": "print(x)", "new_text": "print(x + 1)"},
    ]}
    changed = _script_call(tools, next_turn, "code.edit", **args).data["value"]
    assert changed["parent_revision"] == initial["revision"]
    # An explicit prior revision must never fall back to this turn's newer revision.
    assert tools.call(next_turn, "code.edit", args).error.code == "stale_version"

    with tools.service.database.session() as session:
        session.execute(update(CodeFileRevisionRow).where(
            CodeFileRevisionRow.id == changed["revision"],
        ).values(withdrawn=True))
        session.commit()
    branch = tools.begin(first_turn.owner, first_turn.research_id)
    assert tools.call(branch, "code.edit", {
        **args, "base_revision": changed["revision"],
    }).error.code == "stale_version"
    replacement = _script_call(tools, branch, "code.edit", **args).data["value"]
    assert replacement["parent_revision"] == initial["revision"]
    assert _script_call(tools, branch, "code.workspace", **initial["read"]["arguments"]).data[
        "value"
    ]["text"] == "x = 1\nprint(x)\n"


def test_workspace_snapshot_schema_binding_and_receipt(tools, monkeypatch):
    ctx = begin(tools)
    snapshot = {"entry": "calc.py", "files": [{"name": "calc.py", "revision": "revision-a"}]}
    schema = function_parameters(tools.tools["code.execute"].input.model_json_schema())
    file_schema = schema["$defs"]["CodeWorkspaceFileVersion"]
    assert file_schema["additionalProperties"] is False
    assert set(file_schema["required"]) == {"name", "revision"}

    def execute(service, owner, research_id, command, *, task_context):
        assert (owner, research_id, task_context) == (ctx.owner, ctx.research_id, None)
        assert command.code is None
        assert command.workspace_snapshot.files == {"calc.py": "revision-a"}
        assert command.inherit_inputs_from_run_id == "saved-inputs"
        return SimpleNamespace(
            id="saved-run", science_choices=None, status="succeeded", artifacts=[],
            model_dump=lambda **_: {
                "id": "saved-run", "status": "succeeded",
                "workspace_snapshot": command.workspace_snapshot.model_dump(),
                "inherit_inputs_from_run_id": command.inherit_inputs_from_run_id,
            },
        )

    monkeypatch.setattr("grammosaic.research.code.execute", execute)
    monkeypatch.setattr(tools, "_code_analysis", lambda *_: None)
    result = call(
        tools, ctx, "code.execute", title="Check", language="python",
        workspace_snapshot=snapshot, inherit_inputs_from_run_id="saved-inputs",
    ).model_dump()
    receipt = compact(result)
    value = receipt["data"]["value"]
    assert value["workspace_snapshot"] == snapshot
    assert value["inherit_inputs_from_run_id"] == "saved-inputs"
    assert "code" not in value
    assert value["workspace_source_reads"] == [
        {"tool": "code.workspace", "arguments": {"action": "read", **snapshot["files"][0]}},
    ]
    assert direct_readers({"code.workspace"}, receipt) == ["code.workspace"]
    old_run = compact({
        "tool": "code.read", "status": "ok", "result_ref": "result:old-run",
        "data": {"value": {"id": "old-run", "status": "succeeded", "code": "print(1)"}},
    })
    assert old_run["data"]["value"]["workspace_import"] == {
        "tool": "code.workspace", "arguments": {"action": "fork", "from_run_id": "old-run"},
        "required": "name",
    }
    assert "code" not in old_run["data"]["value"]


def test_frozen_run_has_bounded_source_and_log_reads_and_record_navigation(tools):
    ctx = begin(tools)
    run_id, operation_id = uuid4().hex, uuid4().hex
    saved = CodeRun(
        id=run_id, operation_id=operation_id, research_id=ctx.research_id,
        title="Frozen calculation", language="python", code="x = 1\nprint(x)\n",
        status="succeeded", stdout="1\n", created_at="2026-12-09T00:00:00Z",
    )
    with tools.service.database.session() as session:
        session.add(CodeRunRow(
            id=run_id, operation_id=operation_id, research_id=ctx.research_id,
            payload=saved.model_dump(mode="json"),
        ))
        session.commit()

    record = compact({
        "tool": "research.record.read", "status": "ok", "result_ref": "result:record",
        "data": {"value": {
            "id": "record",
            "evidence_objects": [
                {"kind": "code", "id": run_id, "artifact_name": "output.csv", "row_indices": [1]},
            ],
            "targets": [{"kind": "code", "id": run_id}],
        }},
    })
    artifact, run = record["code_reads"]
    assert artifact["arguments"] == {"run_id": run_id, "name": "output.csv", "row_indices": [1]}
    assert direct_readers({"code.read", "code.artifact"}, record) == ["code.artifact", "code.read"]
    path = compact({
        "tool": "workspace.path.read", "status": "ok", "result_ref": "result:path",
        "data": {"value": {"nodes": [{"target": {"kind": "code", "id": run_id}}]}},
    })
    assert path["code_reads"] == [run]
    assert direct_readers({"code.read"}, path) == ["code.read"]
    overview = compact(_script_call(tools, ctx, run["tool"], **run["arguments"]).model_dump())
    reads = overview["data"]["value"]["text_reads"]
    first_args = reads["code"]["arguments"]
    first_args["text"]["line_count"] = 1
    first = compact(_script_call(tools, ctx, "code.read", **first_args).model_dump())["data"]["value"]
    assert first["text"] == "x = 1\n"
    second = _script_call(tools, ctx, "code.read", **first["next_read"]["arguments"]).data["value"]
    assert second["text"] == "print(x)\n"
    assert "next_read" not in second
    assert _script_call(tools, ctx, "code.read", **reads["stdout"]["arguments"]).data["value"]["text"] == "1\n"
    assert _script_call(tools, ctx, "code.workspace", action="list").data["value"]["files"] == []
    outside = begin(tools)
    assert tools.call(outside, "code.read", first_args).status == "error"


def test_read_only_delivery_searches_pinned_script_from_attached_run(tools):
    from grammosaic.assistant.tools.native_bindings import opening_tools

    ctx = begin(tools)
    created = tools.call(ctx, "code.workspace", {
        "action": "create", "name": "calc.py", "text": "def calc():\n    pass\ncalc()\n",
    })
    revision = created.data["value"]["revision"]
    run_id, operation_id = uuid4().hex, uuid4().hex
    saved_run = CodeRun(
        id=run_id, operation_id=operation_id, research_id=ctx.research_id,
        title="Past calculation", language="python", code="def calc():\n    pass\ncalc()\n",
        status="succeeded", created_at="2026-12-09T00:00:00Z",
        workspace_snapshot={"entry": "calc.py", "files": {"calc.py": revision}},
    )
    with tools.service.database.session() as session:
        session.add(CodeRunRow(
            id=run_id, operation_id=operation_id, research_id=ctx.research_id,
            payload=saved_run.model_dump(mode="json"),
        ))
        session.commit()
    assert tools.call(ctx, "code.edit", {
        "name": "calc.py", "edits": [{"old_text": "def calc", "new_text": "def renamed"}],
    }).status == "ok"
    events = []
    runtime = SimpleNamespace(
        config=tools.config, retrieval=None,
        store=SimpleNamespace(
            service=tools.service, live=lambda *_: True,
            write=lambda *_args, **_kwargs: events.append(_args[3]) or True,
        ),
    )
    delivery = DurableTools(
        runtime, {"id": "delivery", "background_delivery": True}, 1, lambda *_: True,
    )
    try:
        opened = opening_tools(
            {"code.workspace", "code.read"}, [{"kind": "code", "request": {"run_id": run_id}}],
        )
        assert "code.workspace" in opened
        agent = ResearchAgent(
            delivery, ctx, TaskRequirements(allowed_tools=opened, background_delivery=True),
        )
        assert "code.edit" not in agent.open_tools(["code.workspace"])["available_tools"]
        schema = agent.tool_schema("code.workspace")
        assert schema["properties"]["action"]["enum"] == ["list", "read", "search", "diff"]
        original = delivery.call(ctx, "code.read", {"run_id": run_id}).model_dump()
        past = agent.compact_tool_result(original)
        assert "workspace_import" not in past["data"]["value"]
        address = past["data"]["value"]["workspace_source_reads"][0]["arguments"]
        assert address == {"action": "read", "name": "calc.py", "revision": revision}
        assert delivery.call(ctx, "code.workspace", address).data["value"]["text"] == saved_run.code
        assert delivery.call(ctx, "code.workspace", {"action": "list"}).status == "ok"
        first = delivery.call(ctx, "code.workspace", {
            "action": "search", "name": "calc.py", "revision": revision,
            "query": "calc", "limit": 1,
        }).data["value"]
        assert first["line_numbers"] == [1]
        assert "text" not in first
        second = delivery.call(ctx, "code.workspace", first["next_search"]["arguments"])
        assert second.data["value"]["line_numbers"] == [3]
        assert "next_search" not in second.data["value"]
        source = delivery.call(ctx, "code.workspace", first["read_match"]["arguments"])
        script = agent.compact_tool_result(source.model_dump())["data"]["value"]
        assert script["text"].startswith("def calc():")
        assert "execute" not in script
        assert source.object_ref
        difference = delivery.call(ctx, "code.workspace", {
            "action": "diff", "name": "calc.py", "from_name": "calc.py", "from_revision": revision,
        }).data["value"]
        assert difference["changed"] and "def renamed" in difference["diff"]
        assert len(events) == 7
        assert all("workspace_changed" not in event for event in events)
        ordinary = ResearchAgent(tools, ctx)
        action = ordinary.compact_tool_result(original)["data"]["value"]["workspace_import"]
        fork = {**action["arguments"], "name": "copy.py"}
        with pytest.raises(ToolFailure) as rejection:
            delivery.call(ctx, action["tool"], fork)
        assert rejection.value.code == "invalid_authorization"
        with pytest.raises(ToolFailure) as rejection:
            delivery.call(ctx, "code.workspace", {
                "action": "create", "name": "unwanted.py", "text": "pass",
            })
        assert rejection.value.code == "invalid_authorization"
        with pytest.raises(ToolFailure) as rejection:
            delivery.call(ctx, "code.edit", {
                "name": "calc.py", "edits": [{"old_text": "pass", "new_text": "return"}],
            })
        assert rejection.value.code == "invalid_authorization"
    finally:
        delivery.close()
    copy = _script_call(tools, ctx, action["tool"], **fork).data["value"]
    assert copy["text"] == saved_run.code
    updated = _script_call(
        tools, ctx, "code.edit", name=copy["name"], base_revision=copy["revision"],
        edits=[{"old_text": "pass", "new_text": "return 1"}],
    ).data["value"]
    assert updated["parent_revision"] == copy["revision"]
    assert updated["execute"]["arguments"]["inherit_inputs_from_run_id"] == run_id


def test_read_only_evidence_reopens_a_failed_run_without_repair_actions():
    from copy import deepcopy

    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.background_delivery = True
    agent.requirements.allowed_tools = ["code.workspace", "code.read", "evidence.result"]
    run = {
        "id": "failed-run", "status": "failed",
        "workspace_snapshot": {"entry": "calc.py", "files": {"calc.py": "revision"}},
        "stderr": '  File "/work/scripts/calc.py", line 2\nValueError: missing column',
        "case_results": [{"key": "one", "status": "failed"}],
        "environment": {"runtime_sha256": "frozen"},
        "recovery_files": [{"name": "incomplete.csv", "size": 10}],
    }
    original = {
        "tool": "code.read", "status": "ok", "result_ref": "saved", "data": {"value": run},
    }
    before = deepcopy(original)
    agent.tools.saved_result = lambda ctx, root: original
    for pointer, body in (("", original), ("#/data", original["data"]), ("#/data/value", run)):
        receipt = agent.compact_tool_result({
            "tool": "evidence.result", "status": "ok", "result_ref": "new",
            "object_ref": "saved" + pointer, "data": {"value": body},
        })
        reopened = receipt["data"]["value"]
        if not pointer:
            reopened = reopened["data"]
        if pointer != "#/data/value":
            reopened = reopened["value"]
        assert "workspace_import" not in reopened
        assert "repeat_incomplete_cases" not in reopened
        assert "code.execute" not in reopened["recovery"]["use"]
        failure = reopened["failure"]
        assert failure["locations"][0]["context_read"]["arguments"]["revision"] == "revision"
        assert "retry" not in failure and "code.edit" not in failure["instruction"]
    assert original == before


def test_pending_execution_confirmation_still_permits_copying_and_editing_source():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.allowed_tools = ["code.workspace", "code.read", "code.edit"]
    surface = {f["name"]: f["description"] for f in agent.native_surface(hosted=True)[0]}
    assert "workspace_import" in surface["code__read"]
    assert "code.edit" in surface["code__workspace"]
    assert "code.execute" not in surface["code__workspace"] + surface["code__edit"]
    receipt = agent.compact_tool_result({
        "tool": "code.read", "status": "ok", "result_ref": "file",
        "data": {"value": {
            "id": "saved", "status": "succeeded", "artifacts": [{"name": "counts.csv"}],
        }},
    })
    assert receipt["data"]["value"]["workspace_import"]["arguments"]["action"] == "fork"
    assert receipt["artifact_reads"][0]["arguments"] == {"run_id": "saved", "name": "counts.csv"}


@pytest.mark.parametrize("background", [True, False])
def test_table_attachment_screen_and_evidence_share_workspace_actions(background):
    from grammosaic.assistant.tasks.context import worker_context
    from grammosaic.assistant.tasks.object_readings import object_readings
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.background_delivery = background
    agent.requirements.allowed_tools = ["code.workspace", "code.read", "code.artifact"]
    request = {"kind": "code", "run_id": "past", "artifact_name": "data.csv", "row_indices": [3]}
    captured = {
        "kind": "code", "request": request,
        "value": {"id": "past", "artifacts": [{"name": "data.csv"}]},
    }
    original = {
        "tool": "workspace.reference", "result_ref": "attachment", "status": "ok",
        "data": {"value": captured},
    }
    frame = worker_context(
        agent.ctx, {"references": [captured]}, "Inspect", None, {}, [original],
        code_writes=agent.code_writes,
    )
    screen, = object_readings(None, agent.ctx, request, code_writes=agent.code_writes)
    trace = agent.compact_tool_result({
        "tool": "workspace.read", "result_ref": "trace", "status": "ok",
        "data": {"evidence": {"target": {
            "kind": "code", "id": "past", "artifact_name": "data.csv", "row_indices": [3],
        }, "original": {}}},
    })
    for reading in (
        frame["requested_reads"][0]["data"]["value"], screen, trace["data"]["evidence"]["original"],
    ):
        assert ("workspace_import" in reading) == (not background)
        assert reading["run_read"]["arguments"] == {"run_id": "past"}
        assert reading["read"]["arguments"]["row_indices"] == [3]
        assert reading["selected_file"]["row_indices"] == [3]


def test_computing_worker_can_run_existing_scripts_without_editing_them(archived_multi_agent):
    from grammosaic.assistant.tools.native_bindings import computation_inputs
    from tests.fixtures.assistant.advice import context, tools

    ctx = context()
    names = ["code.workspace", "code.execute", "code.read", "code.artifact"]
    ctx.worker_scope = {"allow_computation": True, "allowed_tools": names}
    agent = ResearchAgent(tools(), ctx, TaskRequirements(allowed_tools=names))
    assert agent.code_writes == {"code.execute"}
    surface = {f["name"]: f["description"] for f in agent.native_surface(hosted=True)[0]}
    assert "code.execute" in surface["code__workspace"]
    assert "code.edit" not in surface["code__workspace"]
    receipt = agent.compact_tool_result({
        "tool": "workspace.reference", "result_ref": "file", "status": "ok",
        "data": {"value": {
            "kind": "code", "request": {"run_id": "past", "artifact_name": "input.csv"},
            "value": {"id": "past", "artifacts": [{"name": "input.csv"}]},
        }},
    })
    reading = receipt["data"]["value"]
    assert "workspace_import" not in reading
    assert computation_inputs(reading) == {"artifact", "script"}
    execute = {"tool": "code.execute", "arguments": {"workspace_entry": "calc.py"}}
    script = agent.compact_tool_result({
        "tool": "code.workspace", "result_ref": "script", "status": "ok",
        "data": {"value": {"name": "calc.py", "execute": execute}},
    })
    assert script["data"]["value"]["execute"] == execute


def test_large_arrays_round_trip_in_another_run_using_only_the_index_receipt(tools):
    ctx = begin(tools)
    code = """import numpy as np
from research_methods.array_files import save_arrays
x = np.arange(4*1600*430, dtype=np.float64).reshape(4,1600,430)
save_arrays("outputs/fit", {"joint": x, "ids": ["甲", "乙"]})
"""
    producer = _script_call(tools, ctx, "code.execute", title="Fit", language="python", code=code)
    run = compact(producer.model_dump())["data"]["value"]
    assert run["status"] == "succeeded", run.get("stderr")
    assert len(run["artifacts"]) == 3
    assert all(item["size"] <= 16 * 1024**2 for item in run["artifacts"])
    args = {"run_id": run["id"], "name": "fit.arrays.json"}
    source = _script_call(tools, ctx, "code.artifact", **args).model_dump()
    receipt = compact(source)["data"]["value"]
    assert "content" in source["data"]["value"] and "content" not in receipt
    bundle = receipt["array_bundle"]
    assert bundle["arrays"][0]["shape"] == [4, 1600, 430]
    assert {m["name"] for m in bundle["files"]} == {i["name"] for i in run["artifacts"]}
    check = bundle["python"] + """
import numpy as np
np.testing.assert_array_equal(arrays["joint"], np.arange(4*1600*430).reshape(4,1600,430))
assert arrays["ids"].tolist() == ["甲", "乙"]
print("intact")
"""
    reader = _script_call(
        tools, ctx, "code.execute", title="Reuse", language="python",
        code=check, files=bundle["files"],
    ).data["value"]
    assert reader["status"] == "succeeded", reader.get("stderr")
    assert reader["stdout"].strip() == "intact"
    part = _script_call(
        tools, ctx, "code.artifact", run_id=run["id"], name="fit.0001.npz",
    ).data["value"]
    assert "image" not in part["message"]
    assert part["complete_file"]["artifact_name"] == "fit.0001.npz"
    missing = tools.call(ctx, "code.artifact", {"run_id": run["id"], "name": "absent.npz"})
    assert missing.status == "error"
    assert "succeeded" in missing.error.message and "code.read" in missing.error.message


def test_execute_small_table_receipt_reads_the_saved_csv_not_stdout(tools):
    ctx = begin(tools)
    code = r"""from pathlib import Path
out = Path('/work/outputs')
(out / 'rows.csv').write_bytes(b'\xef\xbb\xbfname,value\r\n"A,B",0\r\nMissing,\r\n')
(out / 'many.csv').write_text('name\n' + 'a\n' * 25)
(out / 'long.csv').write_text('name\n' + 'x' * 9000)
print('unrelated stdout')
"""
    result = _script_call(tools, ctx, "code.execute", title="Table", language="python", code=code)
    receipt = compact(result.model_dump())
    value = receipt["data"]["value"]
    small, = value["saved_tables"]
    assert small["name"] == "rows.csv" and small["row_indices"] == [0, 1]
    assert small["columns"] == ["name", "value"] and small["rows"] == [["A,B", "0"], ["Missing", ""]]
    assert small["sha256"] == next(a["sha256"] for a in value["artifacts"] if a["name"] == "rows.csv")
    assert {r["arguments"]["name"] for r in receipt["artifact_reads"]} == {"rows.csv", "many.csv", "long.csv"}
    saved = next(m for m in receipt["table_mounts"] if m["artifact_name"] == "rows.csv")
    reuse = _script_call(
        tools, ctx, "code.execute", title="Reuse table", language="python", files=[saved],
        code="""import csv, json
from pathlib import Path
mount, = json.loads(Path('/work/files.json').read_text())
with open(mount['path'], encoding='utf-8-sig') as stream:
    first, second = list(csv.reader(stream))[1:]
assert first == ['A,B', '0'] and second == ['Missing', '']
""",
    )
    run = reuse.data["value"]
    assert run["status"] == "succeeded", run.get("stderr")


def test_small_results_keep_scalar_values_and_link_their_embedded_detail_cells(tools):
    import json

    ctx = begin(tools)
    code = r"""import csv, json
from pathlib import Path
for i in range(2):
    with (Path('/work/outputs') / f'{i}.csv').open('w') as f:
        writer = csv.writer(f)
        writer.writerow(['group', 'total', 'interval', 'details'])
        writer.writerow(['G', 950, '[1, 2]', json.dumps(list(range(i, 950+i)))])
"""
    result = _script_call(tools, ctx, "code.execute", title="Groups", language="python", code=code)
    rendered = compact(result.model_dump())["data"]["value"]["saved_tables"]
    assert {t["name"] for t in rendered} == {"0.csv", "1.csv"}
    for table in rendered:
        idx = int(table["name"][0])
        row, = table["rows"]
        assert row[:3] == ["G", "950", "[1, 2]"]
        assert row[3]["json_array_items"] == 950
        reader = row[3]["original_read"]
        original = json.dumps(list(range(idx, 950 + idx)))
        assert original not in str(rendered)
        saved = _script_call(tools, ctx, reader["tool"], **reader["arguments"])
        assert saved.data["value"] == original
        assert compact(saved.model_dump())["data"]["value"] == original
