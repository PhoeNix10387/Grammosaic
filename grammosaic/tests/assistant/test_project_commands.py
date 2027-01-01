"""Project commands are real research operations, even when called through a tool alias."""

import json

import pytest

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research import code
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, tools
from tests.fixtures.assistant.discussion import Discussion, reading
from tests.fixtures.inquiry import ok
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients


def intake(lab):
    script = b"""from pathlib import Path
import sys
print('entry')
print('diagnostic', file=sys.stderr)
Path('data.csv').write_text('x,y\\na,1\\nb,2\\n')
"""
    archive = packed(("E1/read.py", script), ("other.py", b"print('unrelated')"))
    project = ok(send(lab.a, lab.research["id"], archive))["project"]
    return {"project_id": project["id"], "revision": project["revision"]}


def command(address):
    return {
        "title": "Run one script",
        "language": "python",
        "project": {**address, "cwd": "E1", "argv": ["python", "read.py"], "paths": ["E1"]},
        "return_stdout": True,
    }


def test_command_is_a_pinned_operation_even_without_a_flat_script(action_lab):
    from types import SimpleNamespace

    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.assistant.tasks.object_readings import object_readings
    from grammosaic.assistant.tools.native_bindings import computation_inputs
    from grammosaic.research.evidence_trace import read_trace
    from grammosaic.research.objects import CodeReference

    lab = action_lab
    address = intake(lab)
    log = Discussion(lab)
    log.steps = [
        {"kind": "tool", "name": "project.inspect", "arguments": {
            **address, "action": "search", "query": "entry", "scope": "text",
        }},
        {"kind": "tool", "name": "code.execute", "arguments": command(address)},
    ]
    tid = log.ask(
        "请检查并试跑 E1 下的程序", references=[dict(kind="project", **address)],
        scope=dict(mode="trial", target="试运行", products=[], forbid=[]),
    )
    tools = {t["name"]: t["parameters"] for t in log.requests[1]["tools"]}
    assert "project__edit" not in tools
    assert "project" in tools["code__execute"]["properties"]
    assert reading(log.requests[1])["value"]["results"][0]["path"] == "E1/read.py"
    last = reading(log.requests[-1])["value"]
    assert last["status"] == "succeeded" and last["stdout"].strip() == "entry"
    assert last["project_read"]["arguments"] == address
    assert last["project_file_count"] == 1
    assert not {"project_members", "workspace_import"}.intersection(last)
    ranges = lab.runtime.store.evidence_delivery(lab.owner, lab.research["id"], tid)
    assert {
        r["text_field"] for e in ranges if e["status"] == "delivered" for r in e["ranges"]
        if r["kind"] == "run_text" and r["run_id"] == last["id"]
    } == {"stdout", "stderr"}

    scope = lab.service, lab.owner, lab.research["id"]
    selection = CodeReference(
        run_id=last["id"], artifact_name="project/E1/data.csv", row_indices=[1],
    )
    captured = freeze_reference(*scope, selection)
    assert "project_members" not in captured["value"]
    assert "argv" not in captured["value"]["project"]
    envelope = {"status": "ok", "result_ref": "result:table"}
    attached = compact({
        **envelope, "tool": "workspace.reference", "data": {"value": captured},
    })["data"]["value"]
    trace = read_trace(*scope, selection.target())
    evidence = compact({
        **envelope, "tool": "workspace.read", "data": {"evidence": trace.model_dump(mode="json")},
    })["data"]["evidence"]["original"]
    ctx = SimpleNamespace(owner=lab.owner, research_id=scope[-1], references=[])
    [screen] = object_readings(lab.service, ctx, selection.model_dump(mode="json"))
    for view in (attached, evidence, screen):
        assert "workspace_import" not in view
        assert view["project_read"]["arguments"] == address
        assert view["selected_file"]["row_indices"] == [1]
        assert computation_inputs(view) == {"project", "artifact"}


@pytest.mark.parametrize("mode,forbid", [("read", []), ("research", ["compute", "edit"])])
def test_reading_never_grants_edits_or_a_shell(action_lab, mode, forbid):
    lab = action_lab
    address = intake(lab)
    row = start(lab, "只查找，不改动也不计算。", references=[dict(kind="project", **address)])
    assert lab.runtime.store.write(row["id"], 1, "progress", {}, status="running")
    host, ctx = tools(lab, row)
    try:
        host.bind_scope(ctx, dict(mode=mode, target="阅读", products=[], forbid=forbid))
        result = host.call(
            ctx, "project.inspect", {**address, "action": "search", "query": "entry"}
        )
        assert result.status == "ok"
        for name, args in [
            ("project.edit", {**address, "action": "create", "path": "leak", "new_text": "x"}),
            ("code.execute", command(address)),
        ]:
            with pytest.raises(ToolFailure) as denied:
                host.call(ctx, name, args)
            assert denied.value.code == "invalid_authorization"
    finally:
        host.close()
    assert not code.list_runs(lab.service, lab.owner, lab.research["id"])


def test_receipt_never_rebroadcasts_commands_or_an_entire_project_tree():
    address = {"project_id": "p", "revision": "v"}
    project = {**address, "cwd": ".", "argv": ["sh", "-c", "echo " + "x" * 20000]}
    receipt = {
        "tool": "code.execute", "status": "ok", "result_ref": "result:run",
        "data": {"value": {
            "id": "run", "status": "succeeded", "project": project,
            "project_members": {"E1": None, "E1/a": "private", "E1/b": "hidden"},
        }},
    }
    reading = compact(receipt)
    page = reading["data"]["value"]
    assert page["project_file_count"] == 2 and page["project_read"]["arguments"] == address
    assert {"project", "project_members"} <= reading["detail_reads"].keys()
    assert "private" not in json.dumps(reading) and "x" * 100 not in json.dumps(reading)
    handles = EvidenceHandles()
    handles.references = {"E1/read.py": "E2", "query": "E3"}
    displayed = handles.encode({
        "tool": "project.inspect", "status": "ok", "result_ref": "result:search",
        "data": {"value": {"results": [{"path": "E1/read.py", "text": "query"}]}},
    })
    assert displayed["data"]["value"]["results"] == [{"path": "E1/read.py", "text": "query"}]


def test_project_scientific_examples_and_inventory_are_read_only(action_lab):
    lab = action_lab
    address = intake(lab)
    log = Discussion(lab)
    log.steps = [
        {"kind": "tool", "name": "project.inspect", "arguments": {
            **address, "action": "software", "query": "numpy",
        }},
        {"kind": "tool", "name": "project.inspect", "arguments": {
            **address, "action": "components", "query": "weighted_distribution",
        }},
    ]
    tid = log.ask(
        "只读，看看能用什么软件和分布方法", references=[dict(kind="project", **address)],
        scope=dict(mode="read", target="检查", products=[], forbid=["external"]),
    )
    inventory = reading(log.requests[1])["value"]
    assert any(r["name"] == "numpy" for r in inventory["results"])
    example = reading(log.requests[-1])["value"]["results"][0]
    assert "weighted_distribution" in example["example"]
    assert example["diagnostic"] and example["method_references"]
    ranges = lab.runtime.store.evidence_delivery(lab.owner, lab.research["id"], tid)
    assert not [r for m in ranges for r in m["ranges"] if r["kind"] == "project_text"]
    assert not code.list_runs(lab.service, lab.owner, lab.research["id"])


def test_project_environment_defers_long_lists_and_preserves_software_differences():
    value = {
        "run_id": "run", "runtime": {"packages": {"private": "1.0"}},
        "invocation": {"project_members": {"source": "private"}},
        "software": {"requirements": [{"line": 1, "name": "private"}]},
        "environment": {
            "runtime_sha256": "test", "software_sha256": "private",
            "software": {
                "packages": [{"source": "PyPI", "language": "python", "name": "demo",
                              "version": "3.0", "url": "private"}],
                "difference_count": 1, "alternative": "先做有限核对",
            },
        },
    }
    result = compact({
        "tool": "code.read", "status": "ok", "result_ref": "result:run",
        "data": {"value": value},
    })
    assert "private" not in json.dumps(result)
    assert value["environment"]["software"]["packages"][0]["url"] == "private"
    view = result["data"]["value"]
    assert view["environment"]["software"]["difference_count"] == 1
    assert view["environment"]["software"]["alternative"] == "先做有限核对"
    assert set(result["detail_reads"]) >= {"environment", "software", "runtime", "invocation"}
