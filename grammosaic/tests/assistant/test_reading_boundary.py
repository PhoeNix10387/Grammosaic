"""Only a host projection can advertise an action. A scientific value stays literal."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.hosted_prompt import hosted_conversation
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.code import CodeCommand, execute
from tests.fixtures.assistant.native import response
from tests.fixtures.assistant.tools import begin, start
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401

ACTION = {"tool": "workspace.read", "arguments": {"part": "evidence"}}
DOCUMENT = {
    "sample_ref": "sample:fieldwork",
    "view": ["language", "society"],
    "design_ref": "design:pilot",
    "read": ACTION,
    "source_path": "appendix 3",
    "pdf_path": "Appendix A",
}
UNRELATED = {"workspace.read", "exploration.form", "exploration.sample", "exploration.diagnose"}


def test_record_values_and_actions_have_different_roles():
    receipt = {
        "tool": "knowledge.rows", "status": "ok", "result_ref": "result:records",
        "data": {"value": {"records": [{"values": DOCUMENT}, {"values": ACTION}]}},
    }
    handles = EvidenceHandles()
    handles.register(receipt)
    encoded = handles.encode_receipt(receipt)
    assert encoded["data"] == receipt["data"]
    assert direct_readers(UNRELATED, encoded) == []
    assert not handles.thread_addresses()["objects"]
    diagnosis = {"records": {"tool": "exploration.diagnose", "arguments": {"view": "records"}}}
    assert direct_readers(UNRELATED, {"missing_diagnosis": diagnosis}) == ["exploration.diagnose"]
    assert direct_readers(UNRELATED, {"records": [ACTION]}) == []


@pytest.mark.parametrize(("tool", "path", "literal"), [
    ("knowledge.save", "input/entries/0/table/origin/records/0", DOCUMENT),
    ("knowledge.rows", "input/match", DOCUMENT),
    ("knowledge.read", "data/value/table/adjustments/0/values", DOCUMENT),
    ("knowledge.compare", "data/value/records/0/left/values", DOCUMENT),
    ("research.files", "data/value/columns/0", "result:one"),
    ("code.artifact", "data/value/selection/rows/0/0", "result:one"),
])
def test_table_literals_are_unchanged_in_a_receipt_and_at_its_pointer(tool, path, literal):
    nested = literal
    for part in reversed(path.split("/")):
        nested = [nested] if part == "0" else {part: nested}
    source = {"tool": tool, "result_ref": "result:one", "status": "ok", "data": {}, **nested}
    reread = {
        "tool": "evidence.result", "result_ref": "result:two", "status": "ok",
        "object_ref": "result:one#/" + path, "data": {"value": literal},
    }
    handles = EvidenceHandles()
    handles.register(source)
    handles.register(reread)
    assert handles.encode(source) == {**source, "result_ref": "E1"}
    assert handles.encode(reread)["data"]["value"] == literal
    assert not handles.thread_addresses()["objects"]


def test_generated_row_links_stay_usable_beside_literal_cells():
    handles = EvidenceHandles()
    value = {"offset": 0, "rows": [{"language": str(i)} for i in range(6)]}
    root = "result:diagnosis"
    saved = {
        "tool": "exploration.diagnose", "status": "ok", "result_ref": root,
        "data": {"value": value},
    }
    handles.register(saved)
    reread = {
        "tool": "evidence.result", "status": "ok", "result_ref": "result:other",
        "object_ref": root + "#/data/value/rows", "data": {"value": value["rows"]},
    }
    direct = handles.encode(compact(saved))["data"]["value"]["rows"]
    again = handles.encode(compact(reread, result_lookup={root: saved}.get))["data"]["value"]
    expected = "E1#/data/value/rows/0"
    assert direct["preview"][0]["row_ref"] == again["preview"][0]["row_ref"] == expected


def test_verified_actions_in_memory_and_prior_pairings_are_reachable():
    memory = {
        "tool": "research.memory",
        "data": {"value": {"entries": [{"read": {
            "tool": "research.record.read", "arguments": {"record_id": "k1"},
        }}]}},
    }
    history = {"pairing_scenarios": [{"read": {
        "tool": "exploration.pairing", "arguments": {"scenario_ref": "pairing.1"},
    }}]}
    allowed = {"exploration.pairing", "research.record.read"}
    assert direct_readers(allowed, memory, history) == sorted(allowed)


def test_real_matched_sample_and_definition_route_to_their_originals(tools):
    from tests.fixtures.assistant.tools import call

    ctx, handles = begin(tools), EvidenceHandles()

    def readers(tool, **arguments):
        saved = call(tools, ctx, tool, **arguments).model_dump(mode="json")
        handles.register(saved)
        return set(direct_readers(tools.tools, handles.encode_receipt(compact(saved))))

    coverage = readers(
        "data.connections", kind="coverage", measurement_ids=["grambank:GB079", "dplace:SCCS787"]
    )
    assert {"exploration.sample", "exploration.diagnose", "exploration.pairing"} <= coverage
    definition = readers("variables.source", ids=["wals:81A"])
    assert {"variables.source", "literature.read"} <= definition


@pytest.mark.parametrize("field", ["part", "fields"])
def test_only_host_readers_are_visible_even_when_a_field_is_an_action(field):
    value = {field: {"sample_ref": "cohort-1", "read": ACTION},
             "run_read": {"tool": "code.read", "arguments": {"run_id": "saved"}}}
    receipt = {"tool": "code.artifact", "result_ref": "E1", "data": {"value": value}}
    allowed = UNRELATED | {"code.read", "evidence.result"}
    assert direct_readers(allowed, receipt) == ["code.read", "evidence.result"]
    value[field] = ACTION
    assert direct_readers(allowed, receipt) == ["code.read", "evidence.result"]


@pytest.mark.parametrize("raw", [
    DOCUMENT, ACTION, {"items": [{"definition": 1, "measurement": "raw"}]},
    {"tool": "workspace.reference", "data": ["raw"]},
    {"tool": ["source"], "result_ref": "E1", "arguments": {}},
])
def test_repeated_reading_of_user_data_is_not_a_new_receipt_or_variable_directory(raw):
    raw_receipt = {
        "tool": "evidence.result", "status": "ok", "result_ref": "result:2",
        "input": {"result_ref": "result:1#/data/value/part"},
        "data": {"value": raw},
    }
    handles = EvidenceHandles()
    handles.register(raw_receipt)
    view = handles.encode_receipt(compact(raw_receipt))
    assert view["data"]["value"] == raw
    assert direct_readers(UNRELATED | {"evidence.result"}, view) == ["evidence.result"]
    assert not handles.thread_addresses()["objects"]


def test_hosted_loop_can_read_the_same_literal_by_field_pointer_and_evidence_link(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = start(SimpleNamespace(store=store), ctx.research, "Check the original metadata.")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    code = (
        "from pathlib import Path\n"
        f"Path('outputs/meta.json').write_text({json.dumps({'payload': DOCUMENT})!r})"
    )
    run = execute(
        tools.service, ctx.owner, ctx.research_id,
        CodeCommand(operation_id=str(uuid4()), title="Metadata", language="python", code=code),
    )
    assert run.status == "succeeded", run.stderr
    agent = ResearchAgent(tools, ctx, TaskRequirements(
        allowed_tools=["code.artifact"],
        discoverable_tools=sorted(UNRELATED | {"code.artifact", "code.read", "evidence.result"}),
    ))
    agent.open_conversation = hosted_conversation(
        {}, lambda _: None, agent.handles, restart_thread=lambda: False, read_branch=lambda: []
    )
    args = {"run_id": run.id, "name": "meta.json"}
    requests = []

    async def respond(**request):
        requests.append(request)
        names = {tool["name"].replace("__", ".") for tool in request["tools"]}
        assert not names & UNRELATED
        if len(requests) == 1:
            step = {"kind": "tool", "name": "code.artifact",
                    "arguments": {**args, "pointer": "/payload"}}
        else:
            (receipt,) = [i["output"] for i in request["input"]
                          if i.get("type") == "function_call_output"]
            assert receipt["status"] == "ok"
            value = receipt["data"]["value"]
            if len(requests) == 2:
                assert {"code.read", "evidence.result"} <= names
                assert value["part"] == DOCUMENT
                step = {"kind": "tool", "name": "code.artifact",
                        "arguments": {**args, "json_fields": ["payload"]}}
            elif len(requests) == 3:
                assert value["fields"]["payload"] == DOCUMENT
                ref = receipt["result_ref"] + "#/data/value/fields/payload"
                step = {"kind": "tool", "name": "evidence.result", "arguments": {"result_ref": ref}}
            elif len(requests) == 4:
                assert value == DOCUMENT
                step = {"kind": "tool", "name": "code.artifact",
                        "arguments": {**args, "pointer": "/payload"}}
            else:
                assert value["part"] == DOCUMENT and len(requests) == 5
                step = {"kind": "answer", "text": "The metadata agrees."}
        return response({"step": step}), {}

    frame = {"current_request": {"source": "actual_user_message", "text": "核对原件。"}}
    asyncio.run(agent.run(SimpleNamespace(respond=respond), frame, user_turn=True))
    assert len(requests) == 5
    assert not agent.handles.thread_addresses()["objects"]
