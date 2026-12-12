"""Native response items and tool identity survive the active research chain."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.report_contracts import ProgressReport
from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.storage import ReportRow
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from tests.fixtures.assistant.native import current_frame, tool_receipts, user_text
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.mark.parametrize("allow_evidence", [True, False])
def test_search_receipt_opens_its_permitted_readers_in_the_next_cli_step(tools, monkeypatch, allow_evidence):
    from grammosaic.assistant.workflows.hosted_prompt import hosted_conversation

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    permitted = ["variables.read"] + (["evidence.result"] if allow_evidence else [])
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]),
                          TaskRequirements(allowed_tools=[], discoverable_tools=permitted))
    agent.open_conversation = hosted_conversation(
        {}, lambda state: None, agent.handles, restart_thread=lambda: False, read_branch=lambda: [],
    )
    receipt = {
        "batch": "discovery-1",
        "candidates": [{"card": {"read": {"tool": "variables.read", "arguments": {"ids": ["v"]}}}}],
        "retrieval_paths": [{"evidence_reads": [{"tool": "evidence.result", "arguments": {"result_ref": "E1"}}]}],
    }
    monkeypatch.setattr("grammosaic.assistant.variables.batch.recall_candidates", lambda *a, **kw: receipt)

    class Client:
        calls = 0

        async def respond(self, **request):
            self.calls += 1
            names = {tool["name"] for tool in request["tools"]}
            if self.calls == 1:
                assert "search_variables" in names and "variables__read" not in names
                query = {"concept": "tone", "natural_language": "Tone systems", "keywords": "tone"}
                return {"output": [{"type": "function_call", "name": "search_variables",
                                    "arguments": json.dumps({"question": "Tone?", "queries": [query]}),
                                    "call_id": "search"}]}, {}
            assert self.calls == 2
            assert "variables__read" in names
            assert ("evidence__result" in names) is allow_evidence
            return {"output": [message({"text": "Found candidates."})]}, {}

    asyncio.run(agent.run(Client(), {"current_request": {"text": "Tone?"}}))


def test_repeated_malformed_script_repair_keeps_the_failed_run_in_terminal_error(tools):
    from grammosaic.assistant.tools.types import ToolFailure

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools, tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=["code.execute", "code.edit"]),
    )

    def apply(decision):
        assert decision.step.name == "code.execute"
        return {"status": "ok", "tool": "code.execute", "data": {"value": {
            "status": "failed", "id": "saved-run",
            "workspace_snapshot": {"entry": "main.py", "files": []},
            "failure": {"entry": "main.py", "message": "ValueError"},
        }}}

    agent.apply = apply

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(deepcopy(kwargs))
            count = len(self.requests)
            if count == 1:
                name = "code__execute"
                arguments = '{"workspace_entry": "main.py", "title": "Calculate", "language": "python"}'
            else:
                name = "code__edit"
                arguments = '{"name": "main.py", "edits": [{"old_text": "broken",}]}'
            return {"output": [
                {"type": "reasoning", "encrypted_content": "opaque-deliberation" * 500},
                {"type": "function_call", "name": name,
                 "arguments": arguments, "call_id": str(count)},
            ]}, {}

    client = Client()
    with pytest.raises(ToolFailure) as caught:
        asyncio.run(agent.run(client, {
            "current_request": {
                "source": "actual_user_message", "text": "Run the script and repair any failure.",
            },
        }))
    assert caught.value.code == "code_repair_failed"
    assert "main.py" in caught.value.message
    assert "ValueError" in caught.value.message
    assert "saved-run" in str(caught.value)
    assert len(client.requests) == 3
    assert all(len(request["input"]) == 3 for request in client.requests)
    assert "opaque-deliberation" not in str(client.requests)
    assert "workbench_readings" in str(client.requests[-1]["input"])
    feedback = list(tool_receipts(client.requests[-1]["input"]))[-1]
    assert feedback["status"] == "invalid_parameters"
    assert "line 1, column " in feedback["diagnostic"]
    assert "The tool did not run" in feedback["diagnostic"]
    assert "newlines inside source strings" in feedback["instruction"]


@pytest.mark.usefixtures("archived_multi_agent")
def test_worker_native_references_keep_exact_missingness_selection(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    name = "research.worker.start"
    agent = ResearchAgent(
        tools, tools.begin("alice", study["id"]), TaskRequirements(allowed_tools=[name])
    )
    functions, _, _ = agent.native_surface()
    worker = next(function for function in functions if function["name"] == "research__worker__start")
    for kind in ("ExplorationReference", "VisualizationReference"):
        pattern = worker["parameters"]["$defs"][kind]["properties"]["missing_pattern"]
        assert pattern["anyOf"][0]["items"]["required"] == ["column_id", "reason"]

    pattern = [{"column_id": "material-x", "reason": "source_missing"}]
    arguments = {
        "purpose": "readability",
        "title": "Inspect the chart",
        "question": "Can a reader follow this group?",
        "rationale": "Check the labels against the chart.",
        "expected_output": "Describe any ambiguity in the selected group.",
        "references": [
            {"kind": "visualization", "visualization_id": "chart", "missing_pattern": pattern}
        ],
    }
    selected = tools.tools[name].input.model_validate(agent.trusted_arguments(name, arguments))
    assert selected.references[0].missing_pattern == {"material-x": "source_missing"}
    assert arguments["references"][0]["missing_pattern"] == pattern


def test_saved_report_read_keeps_native_loop_usable_without_treating_attachments_as_materials(
    tools,
):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    report = ProgressReport(
        id="saved-report",
        research_id=study["id"],
        plan_id=None,
        title="Saved descriptive report",
        created_at="2026-10-22T00:00:00+00:00",
        html="<p>Original saved report.</p>",
        materials={
            "research": {
                key: study[key]
                for key in (
                    "id",
                    "title",
                    "question",
                    "notes",
                    "version",
                    "bag",
                )
            },
            "plans": [],
            "analyses": [],
            "records": [],
            "delegations": [],
        },
    )
    with tools.service.database.session() as session:
        session.add(
            ReportRow(id=report.id, research_id=study["id"], payload=report.model_dump(mode="json"))
        )
        session.commit()
    ctx = tools.begin("alice", study["id"])
    agent = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(
            allowed_tools=["workspace.report.read", "workspace.plan.save"],
        ),
    )

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            if len(self.requests) == 1:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "read-saved-report",
                            "name": "workspace__report__read",
                            "arguments": json.dumps({"report_id": report.id}),
                        }
                    ]
                }, {}
            feedback = next(
                item for item in kwargs["input"] if item.get("type") == "function_call_output"
            )
            assert json.loads(feedback["output"])["data"]["value"]["id"] == report.id
            assert any(tool["name"] == "workspace__plan__save" for tool in kwargs["tools"])
            return {"output": [message({"text": "已核对原报告。"})]}, {}

    client = Client()
    result = asyncio.run(
        agent.run(
            client,
            {
                "current_request": {
                    "source": "user_request",
                    "text": "读取并核对已保存报告，不重新分析。",
                }
            },
        )
    )
    assert result["text"] == "已核对原报告。" and len(client.requests) == 2
    assert agent.material_references() == {}
    saved = next(
        value for value in ctx.results.values() if value["tool"] == "workspace.report.read"
    )
    assert "materials" not in saved["data"]["value"]
    assert saved["data"]["value"]["body"] == "Original saved report."
    assert "html" not in saved["data"]["value"]


def test_result_readability_guidance_reaches_native_model_request(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]), TaskRequirements())
    question = "这张图里的 39% 是这个组里实际观察到的比例吗？"

    class Client:
        async def respond(self, **kwargs):
            system, context, user = kwargs["input"][:3]
            assert system["role"] == "system"
            assert "languages, societies or measurements" in system["content"]
            assert "typologist who may be unfamiliar with statistics" in system["content"]
            assert "Distinguish observations from estimates" in system["content"]
            assert "reference population, direction and denominator" in context["content"]
            assert user == {"role": "user", "content": question}
            return {"output": [message({"text": "这是模型估计的概率。"})]}, {}

    agent.activate("reporting")
    result = asyncio.run(
        agent.run(Client(), {"current_request": {"source": "user_request", "text": question}})
    )
    assert result["text"] == "这是模型估计的概率。"


def test_material_references_follow_authoritative_state_not_old_write_receipts(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    original = {
        "id": "saved-material",
        "measurement": {"id": "grambank:Y", "sha256": "source"},
        "name": "Saved measurement",
        "scope": {"kind": "language"},
    }
    ctx.results["result:old-write"] = {
        "tool": "workspace.bag.add",
        "status": "ok",
        "result_ref": "result:old-write",
        "data": {"value": {"materials": [original]}},
    }
    agent = ResearchAgent(tools, ctx, TaskRequirements())
    # A past write is not a second registry after the material is removed.
    assert agent.material_references() == {}
    ctx.research["materials"] = [{**original, "name": "Updated current name"}]
    assert agent.material_references()[original["id"]]["name"] == "Updated current name"


def message(step):
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": step["text"]}],
    }


def test_turn_created_delegation_has_one_fresh_record_through_correction_and_stop():
    from contextlib import nullcontext

    from tests.fixtures.assistant.advice import driver
    from tests.fixtures.assistant.native import response

    agent = driver()
    agent.tools.service.database = SimpleNamespace(
        session=lambda: nullcontext(SimpleNamespace(execute=lambda query: []))
    )
    agent.tools.service.owned = lambda *args: None
    research = {"delegations": []}
    agent.tools.service.get = lambda *args: deepcopy(research)
    delegation = {
        "id": "new-mandate",
        "task_id": agent.ctx.task_id,
        "request": "Explore the original question",
        "deliverable": "research",
        "origin": "user_message",
        "message_event_id": 17,
        "source_task_id": agent.ctx.task_id,
        "status": "active",
        "plan": None,
        "targets": [],
    }
    reasoning = {"type": "reasoning", "encrypted_content": "original opaque reasoning"}

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(deepcopy(kwargs["input"]))
            projected = current_frame(kwargs["input"])
            turn = len(self.requests)
            if turn == 1:
                assert projected["delegation"] is None
                assert "autoresearch" not in projected
                # A persisted mandate created after the opening must be read
                # from current domain state before the next provider call.
                research["delegations"] = [deepcopy(delegation)]
            else:
                assert projected["delegation"] == research["delegations"][0]
                assert projected["autoresearch"] == {
                    "delegation_id": delegation["id"],
                    "existing_analyses": [],
                }
                original = self.requests[0]
                assert kwargs["input"][0] == original[0]
                assert user_text(kwargs["input"]) == user_text(original)
                assert len(list(tool_receipts(kwargs["input"]))) == turn - 1
                assert reasoning not in kwargs["input"]
            if turn == 2:
                research["delegations"][0].update(
                    status="stopped", targets=[{"kind": "material", "id": "corrected-target"}]
                )
            if turn < 3:
                output = response({"step": {"kind": "tools", "names": []}})
                output["output"].insert(0, reasoning if turn == 1 else {"type": "reasoning"})
                return output, {}
            assert projected["delegation"]["status"] == "stopped"
            return {"output": [message({"text": "The stopped mandate remains stopped."})]}, {}

    client = Client()
    result = asyncio.run(
        agent.run(
            client,
            {
                "current_request": {"source": "actual_user_message", "text": "Review progress"},
                "delegation": None,
            },
        )
    )
    assert result["text"] == "The stopped mandate remains stopped."
    assert len(client.requests) == 3


@pytest.mark.parametrize("thinking,output_limit", [("none", 8192), ("high", 32768)])
def test_native_multiple_calls_preserve_reasoning_and_call_outputs(tools, thinking, output_limit):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    agent = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["research.context", "research.memory"])
    )
    reasoning = {"type": "reasoning", "id": "reasoning-one", "encrypted_content": "opaque"}
    calls = [
        {"type": "function_call", "name": name, "arguments": "{}", "call_id": f"call-{i}"}
        for i, name in enumerate(("research__context", "research__memory"))
    ]

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            if len(self.requests) == 1:
                return {"output": [reasoning, *calls]}, {}
            return {"output": [message({"kind": "answer", "text": "Ready."})]}, {}

    client = Client()
    result = asyncio.run(
        agent.run(
            client,
            {"current_request": {"source": "user_request", "text": "Read state"}},
            thinking=thinking,
        )
    )
    assert result["text"] == "Ready."
    assert all(request["max_output_tokens"] == output_limit for request in client.requests)
    chain = client.requests[1]["input"]
    assert reasoning in chain
    assert all(call in chain for call in calls)
    outputs = [item for item in chain if item.get("type") == "function_call_output"]
    assert [item["call_id"] for item in outputs] == ["call-0", "call-1"]
    assert all(json.loads(item["output"])["status"] == "ok" for item in outputs)
    assert all("raw" not in item for item in agent.records)


@pytest.mark.parametrize("exhaust_recovery", [False, True])
def test_output_limit_resumes_from_completed_read_without_reexecution(tools, exhaust_recovery):
    from threading import Event

    from grammosaic.assistant.tasks.execution import LoggedClient
    from grammosaic.platform.deepseek import DeepSeekResponseError

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools, tools.begin("alice", study["id"]), TaskRequirements(allowed_tools=["research.context"])
    )
    calls = []
    events = []

    async def respond(**request):
        calls.append(request)
        if len(calls) == 1:
            return {"output": [{
                "type": "function_call", "name": "research__context",
                "arguments": "{}", "call_id": "read-once",
            }]}, {}
        if len(calls) == 2 or exhaust_recovery:
            raise DeepSeekResponseError(
                code="output_limit", metrics={"output_tokens": request["max_output_tokens"]}
            )
        return {"output": [message({"kind": "answer", "text": "Ready."})]}, {}

    def emit(kind, data):
        events.append((kind, data))
        return True

    client = LoggedClient(SimpleNamespace(respond=respond), emit, Event())
    if exhaust_recovery:
        with pytest.raises(DeepSeekResponseError, match="DeepSeek request failed"):
            asyncio.run(agent.run(client, {}, thinking="high"))
    else:
        assert asyncio.run(agent.run(client, {}, thinking="high"))["text"] == "Ready."
    assert len(calls) == 3
    assert calls[2]["thinking"] == "disabled"
    assert calls[2]["max_output_tokens"] == 8192
    assert calls[2]["input"][:-1] == calls[1]["input"]
    assert [
        item["call_id"] for item in calls[2]["input"] if item.get("type") == "function_call_output"
    ] == ["read-once"]
    failures = [data for kind, data in events if kind == "model_failed"]
    assert failures[0]["code"] == "output_limit"
    assert failures[0]["metrics"]["output_tokens"] == 32768


def test_unchanged_operation_state_keeps_later_evidence_read_in_batch(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    ctx.task_id, ctx.task_generation = str(uuid4()), 1
    state = {"questions": [], "choices": [], "receipts": [], "applicable": False}
    tools.service.actions = SimpleNamespace(
        state=lambda *_: state, pending_questions=lambda *_, **__: []
    )
    initial = tools.call(ctx, "research.actions", {})
    assert initial.status == "ok"
    agent = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["research.actions", "research.context"])
    )

    def call(name, call_id, arguments="{}"):
        return {
            "type": "function_call",
            "name": name,
            "arguments": arguments,
            "call_id": call_id,
        }

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            batch = len(self.requests)
            if batch == 1:
                return {"output": [call("research__actions", "initial")]}, {}
            if batch == 2:
                return {
                    "output": [
                        call("research__actions", "unchanged", '{"operation_id": null}'),
                        call("research__context", "evidence"),
                    ]
                }, {}
            if batch == 3:
                return {"output": [call("research__actions", "unchanged-again")]}, {}
            if batch == 4:
                state["applicable"] = True
                return {"output": [call("research__actions", "changed")]}, {}
            assert batch == 5
            return {"output": [message({"text": "Reviewed."})]}, {}

    client = Client()
    assert asyncio.run(agent.run(client, {}))["text"] == "Reviewed."
    outputs = {
        item["call_id"]: json.loads(item["output"])
        for item in client.requests[-1]["input"]
        if item.get("type") == "function_call_output"
    }
    for key in ("unchanged", "unchanged-again"):
        assert outputs[key]["status"] == "ok"
        assert outputs[key]["earlier_call_id"] == "initial"
        assert outputs[key]["result_ref"] == outputs["initial"]["result_ref"]
        assert "data" not in outputs[key]
    assert outputs["evidence"]["status"] == "ok"
    assert outputs["changed"]["data"]["value"]["applicable"] is True
    assert outputs["changed"]["result_ref"] != outputs["initial"]["result_ref"]


def test_frozen_source_batch_uses_model_snapshot_without_per_read_refresh(tools, monkeypatch):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["variables.read"]))
    events = []
    original_read = tools.read_current
    original_call = tools.call

    def read_current(invocation):
        events.append("research")
        return original_read(invocation)

    def call(invocation, name, arguments):
        events.append(name)
        return original_call(invocation, name, arguments)

    class Client:
        async def respond(self, **kwargs):
            events.append("model")
            if events.count("model") == 1:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "variables__read",
                            "call_id": f"source-{identity}",
                            "arguments": json.dumps({"ids": [identity]}),
                        }
                        for identity in ("grambank:GB059", "wals:58A")
                    ]
                }, {}
            return {"output": [message({"text": "Reviewed the definitions."})]}, {}

    monkeypatch.setattr(tools, "read_current", read_current)
    monkeypatch.setattr(tools, "call", call)
    assert asyncio.run(agent.run(Client(), {}))["text"] == "Reviewed the definitions."
    assert events == [
        "research", "model", "variables.read", "variables.read", "research", "model", "research"
    ]


def test_native_contracts_keep_host_fields_out_and_final_schema_has_no_tool_union(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools,
        tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=["workspace.plan.save"]),
    )
    functions, final, dispatch = agent.native_surface()
    save = next(item for item in functions if item["name"] == "workspace__plan__save")
    assert "operation_id" not in save["parameters"]["properties"]
    assert dispatch[save["name"]] == {"kind": "tool", "name": "workspace.plan.save"}
    assert final is None
    names = {item["name"] for item in functions}
    assert "finish" in names
    assert "clarify" not in names
    assert "answer" not in dispatch


def test_saved_availability_read_exposes_original_codes_for_plan_correction(tools, monkeypatch):
    from grammosaic.assistant.tasks import session
    from grammosaic.research.objects import WorkspacePlan

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    ctx.research["plans"] = [
        WorkspacePlan(
            id="plan",
            version=1,
            variables=[
                {
                    "id": "material-y",
                    "measurement": {"id": "grambank:GB030", "sha256": "source"},
                    "name": "GB030",
                    "scope": {"kind": "language"},
                }
            ],
            definition={"y_id": "grambank:GB030", "y_codes": {"0": 0, "1": 1}},
            scope=None,
            preparation_job_id="prepared",
        ).model_dump(mode="json")
    ]
    materials = ctx.research["plans"][0]["variables"]
    ctx.research["materials"] = materials
    original = {
        "tool": "data.availability",
        "status": "ok",
        "result_ref": "result:saved-codes",
        "data": {
            "value": {
                "preparation_job_id": "prepared",
                "value": {
                    "variables": [
                        {
                            "variable_id": "grambank:GB030",
                            "code_availability": {
                                "GB030-0": {"usable": True},
                                "GB030-1": {"usable": True},
                            },
                        }
                    ]
                },
            }
        },
    }
    monkeypatch.setattr(session, "saved_evidence", lambda *args: original)
    observed = tools.call(ctx, "evidence.result", {"result_ref": original["result_ref"]})
    assert observed.status == "ok"
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["workspace.plan.save"]))

    before = agent.native_surface()[0]
    assert {"GB030-0", "GB030-1"} <= agent.source_codes(materials)["grambank:GB030"]
    arguments = {
        "variables": ["material-y"],
        "definition": {
            "y_id": "grambank:GB030",
            "y_codes": [{"code_id": "GB030-0", "value": 0}],
        },
    }
    assert agent.trusted_arguments("workspace.plan.save", arguments)["definition"]["y_codes"] == {
        "GB030-0": 0
    }
    original["data"]["value"]["preparation_job_id"] = "other-preparation"
    assert agent.source_codes(materials)["grambank:GB030"] == {"0", "1"}
    assert agent.native_surface()[0] == before
    with pytest.raises(ValueError, match="code"):
        agent.trusted_arguments("workspace.plan.save", arguments)


def test_issued_root_handle_reads_the_exact_pointer(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["evidence.result"]))
    ref = "result:" + "e" * 64
    cells = [{"y": "GB059-0", "x": "EA030-1", "weight": 2.5}]
    original = {
        "tool": "exploration.read",
        "status": "ok",
        "result_ref": ref,
        "data": {"value": {"descriptive": {"pair": {"cells": cells}}}},
    }
    ctx.results[ref] = original
    agent.handles.register(original)
    alias = agent.handles.encode(ref)
    pointer = "#/data/value/descriptive/pair/cells"
    assert agent.handles.encode(ref + pointer) == alias + pointer
    assert agent.handles.encode("unknown" + pointer) == "unknown" + pointer
    arguments = agent.handles.decode({"result_ref": alias + pointer})
    assert arguments == {"result_ref": ref + pointer}
    result = tools.call(ctx, "evidence.result", arguments)
    assert result.status == "ok"
    assert result.data == {"value": cells}
    for reference, error in (
        ("E999" + pointer, "not_found"),
        (alias + "#malformed", "invalid_reference"),
        (alias + pointer + "/-1", "invalid_reference"),
    ):
        result = tools.call(ctx, "evidence.result", agent.handles.decode({"result_ref": reference}))
        assert result.status == "error" and result.error.code == error
    agent.handles.locations[alias + ".cells"] = ref + pointer
    assert agent.handles.decode(alias + ".cells#/0") == alias + ".cells#/0"
    history_ref = "result:" + "f" * 64
    agent.handles.register_history({"result_ref": history_ref})
    assert agent.handles.decode("H1" + pointer) == history_ref + pointer


@pytest.mark.parametrize("reader", ["variables.read", "exploration.read", "evidence.result"])
def test_plan_codes_use_exact_owned_measurements_across_readers(tools, monkeypatch, reader):
    from grammosaic.assistant.tasks import session
    from grammosaic.data.variables.catalog import card_sha256

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    y_id, x_id = "grambank:GB059", "dplace:EA030"
    items, variables, materials = [], [], []
    for identity, code_id in ((y_id, "GB059-0"), (x_id, "EA030-1")):
        codes = [{"ID": code_id, "Name": "1"}]
        source = {"id": identity, "codes": codes}
        measurement = {"id": identity, "sha256": card_sha256(source)}
        definition = {
            "id": identity,
            "value_domain": {"categories": [{"code": code_id, "label": "1"}]},
        }
        items.append({"measurement": measurement, "definition": definition})
        variables.append(
            {
                "variable_id": identity,
                "measurement": definition,
                "source_measurement": measurement,
            }
        )
        materials.append({"id": "material:" + identity, "measurement": measurement})
    ctx.research["materials"] = materials
    ref = "result:" + "c" * 64
    exploration = {
        "tool": "exploration.read",
        "status": "ok",
        "result_ref": ref,
        "data": {"value": {"version": "source-exploration-v1", "variables": variables}},
    }
    if reader == "variables.read":
        ctx.results[ref] = {
            "tool": reader,
            "status": "ok",
            "result_ref": ref,
            "data": {"items": items},
        }
    elif reader == "exploration.read":
        ctx.results[ref] = exploration
    else:
        nested_ref = "result:" + "d" * 64
        nested = {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": nested_ref,
            "input": {"result_ref": ref + "#/data/value/variables"},
            "data": {"value": variables},
        }
        owned = {ref: exploration, nested_ref: nested}

        def saved(service, owner, research_id, reference):
            assert service is tools.service and owner == "alice" and research_id == study["id"]
            return owned[reference]

        monkeypatch.setattr(session, "saved_evidence", saved)
        receipt = tools.call(ctx, "evidence.result", {"result_ref": nested_ref + "#/data/value/0"})
        assert receipt.status == "ok"
        assert ref not in ctx.results

    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["workspace.plan.save"]))
    args = {
        "variables": [m["id"] for m in materials],
        "definition": {
            "y_id": y_id,
            "y_codes": [{"code_id": "GB059-0", "value": 0}],
            "terms": [{"variable_id": x_id, "code_ids": ["EA030-1"]}],
        },
    }
    assert agent.trusted_arguments("workspace.plan.save", args)["definition"]["y_codes"] == {
        "GB059-0": 0
    }
    wrong_role = deepcopy(args)
    wrong_role["definition"]["y_codes"][0]["code_id"] = "EA030-1"
    with pytest.raises(ValueError, match="original source code"):
        agent.trusted_arguments("workspace.plan.save", wrong_role)
    ctx.research["exclusions"] = [{"kind": "material", "id": materials[0]["id"]}]
    with pytest.raises(ValueError, match="original source code"):
        agent.trusted_arguments("workspace.plan.save", args)
    ctx.research["exclusions"] = []
    ctx.research["materials"] = deepcopy(materials)
    ctx.research["materials"][0]["measurement"]["sha256"] = "changed"
    with pytest.raises(ValueError, match="original source code"):
        agent.trusted_arguments("workspace.plan.save", args)


@pytest.mark.parametrize(
    "reader", ["workspace.transform.read", "exploration.read", "data.wide_measurement"]
)
def test_transformed_codes_belong_only_to_the_saved_product(tools, monkeypatch, reader):
    from grammosaic.data.variables.catalog import card_sha256
    from grammosaic.research.transforms import product_sha256

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    source = {"id": "grambank:GB059", "codes": [{"ID": "GB059-0"}]}
    identity = "derived:example"
    definition = {
        "id": identity,
        "name": "Derived measurement",
        "object_kind": "language",
        "value_domain": {"categories": [{"code": "event", "label": "Event"}]},
    }
    product = {"variable_id": identity, "definition": definition}
    material = {
        "id": "transformed",
        "measurement": {"id": identity, "sha256": product_sha256(product)},
    }
    original = {"id": "source", "measurement": {"id": source["id"], "sha256": card_sha256(source)}}
    ctx.research["products"] = [{"measurement": material["measurement"]}]
    value = (
        product
        if reader == "workspace.transform.read"
        else {
            "version": "source-exploration-v1",
            "variables": [
                {
                    "variable_id": identity,
                    "measurement": definition,
                    "source_measurement": material["measurement"],
                }
            ],
        }
    )
    if reader == "data.wide_measurement":
        value = {"preparation_job_id": "actual-preparation", "value": {"variable": definition}}
        ctx.research["plans"] = [
            {
                "variables": [material],
                "definition": {"y_id": None, "terms": []},
                "preparation_job_id": "actual-preparation",
            }
        ]
    ctx.results["read"] = {
        "tool": reader,
        "status": "ok",
        "input": {},
        "result_ref": "read",
        "data": {"value": value},
    }
    monkeypatch.setattr(
        tools.service, "transform", lambda *args: SimpleNamespace(model_dump=lambda **kw: product)
    )
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["workspace.plan.save"]))
    assert agent.source_codes([original, material]) == {
        source["id"]: set(),
        identity: {"event"},
    }
    if reader == "data.wide_measurement":
        ctx.results["read"]["data"]["value"]["preparation_job_id"] = "another-preparation"
        assert agent.source_codes([original, material])[identity] == set()


def test_batch_failure_returns_skipped_outputs_before_repair(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools,
        tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=["research.context"]),
    )
    applied = []
    original_apply = agent.apply

    def fail_call(decision):
        if decision.step.kind == "tool":
            applied.append(decision.step.name)
            raise ValueError("Missing current evidence")
        return original_apply(decision)

    agent.apply = fail_call

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            if len(self.requests) == 1:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "research__context",
                            "arguments": "{}",
                            "call_id": identity,
                        }
                        for identity in ("failed", "skipped")
                    ]
                }, {}
            return {"output": [message({"kind": "answer", "text": "Evidence is missing."})]}, {}

    client = Client()
    asyncio.run(agent.run(client, {}))
    assert applied == ["research.context"]
    outputs = [
        item for item in client.requests[1]["input"] if item.get("type") == "function_call_output"
    ]
    assert [(item["call_id"], json.loads(item["output"])["status"]) for item in outputs] == [
        ("failed", "invalid_parameters"),
        ("skipped", "not_executed"),
    ]


def test_save_then_read_refreshes_state_and_preserves_frozen_request(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    from grammosaic.assistant.tasks.store import StartTask, TaskStore

    store = TaskStore(tools.service, tools.config)
    row = store.command(
        "alice",
        study["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()), expected_version=study["version"], question="Save draft"
        ),
    )
    ctx = tools.begin("alice", study["id"])
    assert store.write(row["id"], row["generation"], "running", {}, status="running")
    ctx.task_id, ctx.task_generation = row["id"], row["generation"]
    evidence = tools.call(ctx, "research.memory", {})
    assert store.write(
        row["id"],
        row["generation"],
        "tool_completed",
        {},
        artifact=evidence.model_dump(mode="json"),
    )
    agent = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["workspace.plan.save", "research.context"])
    )
    frame = {
        "current_request": {"source": "host_continuation", "text": "Complete saved work"},
        "delegated_request": {"text": "Save the draft", "user_message_event_id": 42},
        "references": [{"kind": "plan", "id": "original-plan", "version": 1}],
        "research_state": {"plans": []},
    }

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            if len(self.requests) == 1:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": name,
                            "arguments": json.dumps(arguments),
                            "call_id": identity,
                        }
                        for name, arguments, identity in (
                            (
                                "workspace__plan__save",
                                {
                                    "title": "Draft",
                                    "reason": "Original request",
                                    "evidence_refs": [agent.handles.encode(evidence.result_ref)],
                                },
                                "save",
                            ),
                            ("research__context", {}, "read"),
                        )
                    ]
                }, {}
            return {"output": [message({"kind": "answer", "text": "Saved."})]}, {}

    client = Client()
    asyncio.run(agent.run(client, frame))
    chain = client.requests[1]["input"]
    outputs = [
        json.loads(item["output"]) for item in chain if item.get("type") == "function_call_output"
    ]
    assert all(item["status"] == "ok" for item in outputs), [
        (x.get("status"), x.get("error")) for x in outputs
    ]
    saved = outputs[0]["data"]["value"]
    assert saved["title"] == "Draft"
    assert outputs[1]["data"]["research"]["plans"][0]["id"] == saved["id"]
    assert any(plan["id"] == saved["id"] for plan in ctx.research["plans"])
    state = current_frame(chain)
    assert state["research_state"]["plans"][0]["id"] == saved["id"]
    assert evidence.result_ref not in json.dumps(state["research_state"])
    reader = state["research_state"]["plans"][0]["choice_reasons_read"]
    restored = tools.call(ctx, reader["tool"], reader["arguments"])
    assert restored.status == "ok"
    assert evidence.result_ref in json.dumps(restored.data["value"]["choice_reasons"])
    assert state["references"] == frame["references"]
    assert state["delegated_request"]["user_message_event_id"] == 42
    assert state["delegated_request"]["text"] == "Save the draft"
    assert {"role": "user", "content": "Save the draft"} not in chain
    feedback = next(item for item in chain if "Complete saved work" in item.get("content", ""))
    assert feedback["role"] == "developer"
    assert frame["research_state"]["plans"] == []


def test_returned_tool_error_is_preserved_and_later_batch_calls_are_skipped(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools,
        tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=["research.context"]),
    )
    original_apply = agent.apply
    applied = []
    error = {
        "status": "error",
        "tool": "research.context",
        "error": {
            "code": "not_found",
            "message": "Current object unavailable",
            "user_message": "Unavailable",
        },
    }

    def return_error(decision):
        if decision.step.kind == "tool":
            applied.append(decision.step.name)
            return error
        return original_apply(decision)

    agent.apply = return_error

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            if len(self.requests) == 1:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "research__context",
                            "arguments": "{}",
                            "call_id": identity,
                        }
                        for identity in ("failed", "skipped")
                    ]
                }, {}
            return {
                "output": [message({"kind": "answer", "text": "Current object unavailable."})]
            }, {}

    client = Client()
    asyncio.run(agent.run(client, {}))
    assert applied == ["research.context"]
    outputs = [
        item for item in client.requests[1]["input"] if item.get("type") == "function_call_output"
    ]
    assert outputs[0]["call_id"] == "failed"
    assert json.loads(outputs[0]["output"]) == error
    assert outputs[1]["call_id"] == "skipped"
    assert json.loads(outputs[1]["output"])["status"] == "not_executed"


@pytest.mark.parametrize("user_turn", [True, False])
def test_opening_deliverable_travels_with_the_first_tool_batch(tools, user_turn):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]),
                          TaskRequirements(allowed_tools=["research.context"]))
    timeline = []
    requests = []
    intent = "你会看到两种语序各自的比例。"
    agent.emit = lambda kind, data: timeline.append((kind, data.get("text")))
    apply = agent.apply

    def observe(decision):
        timeline.append(("apply", decision.step.kind))
        return apply(decision)

    agent.apply = observe

    class Client:
        async def respond(self, **kwargs):
            requests.append(kwargs)
            if len(requests) == 1:
                return {"work_intent": intent, "output": [{
                    "type": "function_call", "name": "research__context",
                    "arguments": "{}", "call_id": "read",
                }]}, {}
            return {"work_intent": "Unexpected later text", "output": [message({"text": "结果。"})]}, {}

    result = asyncio.run(agent.run(Client(), {}, user_turn=user_turn))
    assert [request["name"] for request in requests] == [
        "research_opening" if user_turn else "research_step", "research_step",
    ]
    assert [item for item in timeline if item[0] in {"work_intent", "apply"}] == [
        *([("work_intent", intent)] if user_turn else []), ("apply", "tool"), ("apply", "answer"),
    ]
    assert intent not in str(requests[-1]["input"])
    assert result["text"] == "结果。"
    if user_turn:
        timeline.clear()
        saved = [{"work_intent": intent, "output": [{
            "type": "function_call", "name": "research__context",
            "arguments": "{}", "call_id": "replay",
        }]}, {"output": [message({"text": "结果。"})]}]
        asyncio.run(agent.run(None, {}, saved=saved, user_turn=True))
        assert all(kind != "work_intent" for kind, _ in timeline)


@pytest.mark.parametrize("terminal", ["message", "finish"])
def test_direct_user_answer_has_no_intermediate_deliverable(tools, terminal):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]))
    events, requests = [], []
    agent.emit = lambda kind, data: events.append(kind)
    text = "这两根柱子分别代表主宾动和主动宾语言。"
    item = message({"text": text}) if terminal == "message" else {
        "type": "function_call", "name": "finish", "call_id": "done",
        "arguments": json.dumps({"disposition": "answer", "text": text}),
    }

    class Client:
        async def respond(self, **kwargs):
            requests.append(kwargs["name"])
            return {"output": [item], "work_intent": "Should never appear"}, {}

    result = asyncio.run(agent.run(Client(), {}, user_turn=True))
    assert requests == ["research_opening"]
    assert "work_intent" not in events
    assert result["text"] == text


def test_finish_is_terminal_and_does_not_execute_later_calls(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools,
        tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=["research.context"]),
    )
    response = {
        "output": [
            message({"text": "Tool narration from a mixed batch."}),
            {
                "type": "function_call",
                "name": "finish",
                "arguments": json.dumps(
                    {"disposition": "deliver", "text": "Research report.", "report": None}
                ),
                "call_id": "terminal",
            },
            {
                "type": "function_call",
                "name": "research__context",
                "arguments": "{}",
                "call_id": "later",
            },
        ]
    }
    applied = []
    original = agent.apply

    def apply(decision):
        applied.append(decision.step.kind)
        return original(decision)

    agent.apply = apply
    result = asyncio.run(agent.run(None, {}, saved=[response]))
    assert applied == ["finish"]
    assert result["text"] == "Research report."
    assert result["delivery"]["status"] == "complete"


@pytest.mark.parametrize(
    ("arguments", "has_message", "expected"),
    [
        ({"text": "null", "report": None}, True, "共同样本有 584 种语言。"),
        ({"text": None}, True, "共同样本有 584 种语言。"),
        ({}, True, "共同样本有 584 种语言。"),
        ({"text": " "}, True, "共同样本有 584 种语言。"),
        ({"text": "共同样本有 584 种语言。"}, True, "共同样本有 584 种语言。"),
        ({"text": "null", "report": {"text": "Report reply."}}, True, "共同样本有 584 种语言。"),
        ({"text": "Structured reply."}, False, "Structured reply."),
        ({"text": "null"}, False, None),
    ],
)
def test_terminal_finish_delivers_one_unambiguous_body(
    tools, arguments, has_message, expected
):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]))
    output = [
        {**message({"text": "Private reasoning"}), "type": "reasoning"},
        {**message({"text": "Tool narration"}), "phase": "commentary"},
        {**message({"text": "Quoted input"}), "role": "user"},
    ]
    if has_message:
        output.append(message({"text": "共同样本有 584 种语言。"}))
    output.append(
        {
            "type": "function_call",
            "name": "finish",
            "arguments": json.dumps({"disposition": "answer", **arguments}),
            "call_id": "terminal",
        }
    )
    result = asyncio.run(agent.run(None, {}, saved=[{"output": output}]))
    assert result["disposition"] == "answer"
    assert result["text"] == expected
    assert result["delivery"]["status"] == ("complete" if expected else "partial")


@pytest.mark.parametrize("disposition", ["answer", "deliver"])
def test_terminal_structured_text_is_authoritative_in_one_response(tools, disposition):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]))
    preamble = message({"text": "准备工作已结束。"})
    preamble["content"][0]["annotations"] = [{
        "type": "url_citation", "url": "https://example.org/unrelated", "title": "Preamble",
    }]
    finish = {"type": "function_call", "name": "finish", "call_id": "terminal",
              "arguments": json.dumps({"disposition": disposition, "text": "完整回答。"})}
    result = asyncio.run(agent.run(None, {}, saved=[{"output": [preamble, finish]}]))
    assert result["text"] == "完整回答。"
    assert result["delivery"]["status"] == "complete"


def test_identical_terminal_message_preserves_native_citation(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]))
    body = "可在文献中核对。"
    annotated = message({"text": body})
    annotated["content"][0]["annotations"] = [{
        "type": "url_citation", "url": "https://example.org/paper", "title": "Paper",
    }]
    finish = {"type": "function_call", "name": "finish", "call_id": "terminal",
              "arguments": json.dumps({"disposition": "answer", "text": body})}
    result = asyncio.run(agent.run(None, {}, saved=[{"output": [annotated, finish]}]))
    assert result["text"] == body + " [Paper](https://example.org/paper)"


def test_tools_are_discovered_without_skill_loading_and_scope_errors_return_feedback(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools,
        tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=[], discoverable_tools=["research.context"]),
    )

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            names = {tool["name"] for tool in kwargs["tools"]}
            index = len(self.requests)
            if index == 1:
                assert "research__context" not in names
                arguments = {"names": ["workspace.plan.start"]}
                name = "tools"
            elif index == 2:
                outputs = [
                    item for item in kwargs["input"] if item.get("type") == "function_call_output"
                ]
                assert "outside host task scope" in outputs[-1]["output"]
                arguments = {"names": ["planning"]}
                name = "tools"
            elif index == 3:
                assert "research__context" in names
                arguments = {}
                name = "research__context"
            else:
                return {"output": [message({"text": "Read."})]}, {}
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": name,
                        "arguments": json.dumps(arguments),
                        "call_id": str(index),
                    }
                ]
            }, {}

    client = Client()
    result = asyncio.run(agent.run(client, {"current_request": {"text": "Read state"}}))
    assert result["text"] == "Read."
    assert not agent.active_skills
    assert "variables.card" not in tools.tools
    first = client.requests[0]
    assert current_frame(first["input"])["capabilities"]["domains"][0]["name"] == "planning"
    assert "research.context" not in str(current_frame(first["input"])["capabilities"])


@pytest.mark.parametrize(
    "native_name,discoverable",
    [
        ("analysis__result", ["analysis.result"]),
        ("analysis.result", ["analysis.result"]),
        ("analysis.result", []),
        ("workspace.plan.save", ["workspace.plan.save"]),
        ("workspace__plan.save", ["workspace.plan.save"]),
        ("analysis__result", []),
        ("invented__reader", ["analysis.result"]),
        ("workspace__plan__save", ["workspace.plan.save"]),
    ],
)
def test_unknown_native_tool_exposes_only_a_permitted_reader(
    tools, native_name, discoverable
):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools,
        tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=[], discoverable_tools=discoverable),
    )
    can_open = native_name in ("analysis.result", "analysis__result") and "analysis.result" in discoverable

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(kwargs)
            turn = len(self.requests)
            names = {tool["name"] for tool in kwargs["tools"]}
            if turn == 1:
                assert "analysis__result" not in names
                name, arguments = native_name, {}
            elif turn == 2:
                outputs = [
                    item for item in kwargs["input"] if item.get("type") == "function_call_output"
                ]
                feedback = json.loads(outputs[-1]["output"])
                assert feedback["status"] == ("invalid_parameters" if can_open else "unknown_tool")
                assert ("analysis__result" in names) is can_open
                assert "workspace__plan__save" not in names
                reply = "Reader discovered." if can_open else "Unavailable reader."
                return {"output": [message({"text": reply})]}, {}
            else:
                pytest.fail("Recovering a reader should not require a discovery-only round")
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": name,
                        "arguments": json.dumps(arguments),
                        "call_id": str(turn),
                    }
                ]
            }, {}

    result = asyncio.run(agent.run(Client(), {"current_request": {"text": "Read saved result"}}))
    assert result["text"] == ("Reader discovered." if can_open else "Unavailable reader.")
    assert ("analysis.result" in agent.requirements.allowed_tools) is can_open
    assert not agent.ctx.results  # No analysis reader was executed.


def test_provider_web_items_and_annotations_survive_local_function_roundtrip(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(
        tools,
        tools.begin("alice", study["id"]),
        TaskRequirements(allowed_tools=["research.context"]),
    )
    web = {
        "type": "web_search_call",
        "id": "web-1",
        "kind": "deepseek_read_url",
        "page": {"url": "https://example.org", "text": "opaque source"},
        "signature": "opaque-signature",
        "action": {"url": "https://example.org"},
        "status": "completed",
        "error": None,
    }
    annotated = {
        "type": "message",
        "role": "assistant",
        "content": [
            {
                "type": "output_text",
                "text": "Source read.",
                "annotations": [
                    {"type": "url_citation", "url": "https://example.org", "title": "Source"}
                ],
            }
        ],
    }

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(deepcopy(kwargs))
            if len(self.requests) == 1:
                return {
                    "output": [
                        web,
                        annotated,
                        {
                            "type": "function_call",
                            "name": "research__context",
                            "arguments": "{}",
                            "call_id": "local-1",
                        },
                    ]
                }, {}
            return {"output": [message({"text": "Done."})]}, {}

    client = Client()
    asyncio.run(agent.run(client, {}))
    chain = client.requests[1]["input"]
    assert web in chain and annotated in chain
    replies = [item for item in chain if item.get("type") == "function_call_output"]
    assert [item["call_id"] for item in replies] == ["local-1"]


@pytest.mark.parametrize("repair", [True, False])
def test_web_only_response_requires_repair_and_repeated_empty_response_is_bounded(tools, repair):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]))
    web = {
        "type": "web_search_call",
        "id": "web-only",
        "kind": "deepseek_read_url",
        "signature": "unchanged",
        "status": "completed",
        "page": {"text": "source"},
    }

    class Client:
        requests = []

        async def respond(self, **kwargs):
            self.requests.append(deepcopy(kwargs))
            if len(self.requests) == 2 and repair:
                return {"output": [message({"text": "Source supports this answer."})]}, {}
            assert len(self.requests) <= 2
            return {"output": [web]}, {}

    client = Client()
    if repair:
        result = asyncio.run(agent.run(client, {}))
        assert result["text"] == "Source supports this answer."
    else:
        with pytest.raises(RuntimeError, match="no_progress"):
            asyncio.run(agent.run(client, {}))
    assert len(client.requests) == 2
    chain = client.requests[1]["input"]
    assert web in chain
    assert not any(item.get("type") == "function_call_output" for item in chain)
    feedback = [
        json.loads(item["content"])
        for item in chain
        if item.get("role") == "developer" and "invalid_parameters" in item["content"]
    ]
    assert feedback[-1]["status"] == "invalid_parameters"


@pytest.mark.parametrize("source", ["actual_user_message", "host_continuation"])
def test_empty_response_after_successful_read_on_later_turn(tools, source):
    from grammosaic.platform.deepseek import DeepSeekResponseError

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]),
                          TaskRequirements(allowed_tools=["research.context"]))
    saved = [
        {"output": [{"type": "function_call", "name": "research__context",
                     "arguments": "{}", "call_id": "context-read"}]},
        {"output": [{"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": ""}]}]},
    ]
    frame = {"current_request": {"source": source, "text": "Continue from the earlier reply."}}
    with pytest.raises(DeepSeekResponseError) as error:
        asyncio.run(agent.run(None, frame, saved=saved))
    assert error.value.code == "provider_empty_response"
    assert any(r.get("tool") == "research.context" and r.get("status") == "ok"
               for r in agent.ctx.results.values())

def test_discovery_accepts_both_published_spellings_within_scope(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]),
                          TaskRequirements(allowed_tools=[], discoverable_tools=["research.context"]))
    with pytest.raises(ValueError, match="outside host task scope"):
        agent.open_tools(["research__context", "code__execute"])
    assert agent.requirements.allowed_tools == []
    agent.open_tools(["research__context", "research.context"])
    assert agent.requirements.allowed_tools == ["research.context"]


def test_exact_permitted_reader_returns_the_observation_without_a_discovery_round(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]),
                          TaskRequirements(allowed_tools=[], discoverable_tools=["research.context"]))
    calls = []
    async def respond(**request):
        exposed = {tool["name"] for tool in request["tools"]}
        outputs = [json.loads(m["output"]) for m in request["input"]
                   if m.get("type") == "function_call_output"]
        calls.append(exposed)
        if len(calls) == 1:
            assert "research__context" not in exposed
        else:
            assert len(calls) == 2
            assert "research__context" in exposed
            assert outputs[-1]["status"] == "ok"
            return {"output": [message({"text":"Read the current study."})]}, {}
        return {"output": [{"type":"function_call", "call_id":str(len(calls)),
                            "name":"research__context", "arguments":"{}"}]}, {}
    reply = asyncio.run(agent.run(SimpleNamespace(respond=respond), {}))
    assert reply["text"] == "Read the current study."
    assert len(calls) == 2


@pytest.mark.parametrize(("native", "arguments"), [
    ("data__connections", {"question": "How are the samples linked?"}),
    ("data__connections", {"kind": "matching"}),
    ("skill", {"name": "measurements", "part": "entry"}),
])
def test_bad_reader_or_navigation_parameters_do_not_discard_a_separate_read(tools, native, arguments):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]), TaskRequirements(
        allowed_tools=["data.connections", "research.context"],
    ))

    async def respond(**request):
        outputs = [json.loads(item["output"]) for item in request["input"]
                   if item.get("type") == "function_call_output"]
        if outputs:
            assert [r["status"] for r in outputs] == ["invalid_parameters", "ok"]
            assert "input_value=" not in outputs[0]["diagnostic"]
            return {"output": [message({"text": "Read the study before selecting the pairing."})]}, {}
        return {"output": [
            {"type": "function_call", "call_id": "bad", "name": native,
             "arguments": json.dumps(arguments)},
            {"type": "function_call", "call_id": "other", "name": "research__context", "arguments": "{}"},
        ]}, {}

    assert asyncio.run(agent.run(SimpleNamespace(respond=respond), {}))["text"].startswith("Read the study")


@pytest.mark.parametrize("failure", ["not_found", "service_unavailable"])
def test_unavailable_source_allows_another_independent_read_in_same_batch(tools, failure):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]), TaskRequirements(
        allowed_tools=["workspace.report.read", "research.context"],
    ))
    original = agent.apply

    def apply(decision):
        if getattr(decision.step, "name", None) == "workspace.report.read":
            return {"status": "error", "error": {"code": failure, "message": "Unavailable report"}}
        return original(decision)

    agent.apply = apply

    class Client:
        async def respond(self, **kwargs):
            results = [json.loads(x["output"]) for x in kwargs["input"]
                       if x.get("type") == "function_call_output"]
            if results:
                assert [r["status"] for r in results] == ["error", "ok"]
                assert results[0]["error"]["code"] == failure
                return {"output": [message({"kind": "answer", "text": "Current context verified."})]}, {}
            return {"output": [
                {"type": "function_call", "call_id": "missing", "name": "workspace__report__read",
                 "arguments": json.dumps({"report_id": "missing"})},
                {"type": "function_call", "call_id": "independent", "name": "research__context",
                 "arguments": "{}"},
            ]}, {}

    assert asyncio.run(agent.run(Client(), {}))["text"] == "Current context verified."



@pytest.mark.parametrize("has_detail_reads", [False, True])
def test_invalid_evidence_pointer_preserves_independent_evidence_reads(tools, has_detail_reads):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    saved = tools.call(ctx, "research.context", {})
    original_tool = "research.context"
    if has_detail_reads:
        original_tool = "code.read"
        ctx.results[saved.result_ref] = {
            **saved.model_dump(mode="json"),
            "tool": original_tool,
            "data": {"value": {"id": "run", "status": "succeeded", "code": "print(1)"}},
        }
    agent = ResearchAgent(tools, ctx, TaskRequirements(
        allowed_tools=["evidence.result"],
    ))

    async def respond(**kwargs):
        results = {
            row["call_id"]: json.loads(row["output"])
            for row in kwargs["input"]
            if row.get("type") == "function_call_output"
        }
        if results:
            error = results["invalid"]["error"]
            assert error["code"] == "invalid_reference"
            assert ("detail_reads is a display directory" in error["message"]) == has_detail_reads
            assert results["valid"]["data"]["value"] == original_tool
            return {"output": [message({"text": "Verified the original result."})]}, {}
        return {"output": [
            {
                "type": "function_call", "call_id": identity, "name": "evidence__result",
                "arguments": json.dumps({"result_ref": saved.result_ref + pointer}),
            }
            for identity, pointer in (("invalid", "#/detail_reads"), ("valid", "#/tool"))
        ]}, {}

    answer = asyncio.run(agent.run(SimpleNamespace(respond=respond), {}))
    assert answer["text"] == "Verified the original result."

def test_missing_source_runs_independent_reads_and_discovery_before_a_write(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]), TaskRequirements(
        allowed_tools=["workspace.report.read", "research.context", "workspace.plan.save"],
    ))
    original = agent.apply
    executed = []

    def apply(decision):
        step = decision.step
        executed.append(getattr(step, "name", step.kind))
        if getattr(step, "name", None) == "workspace.report.read":
            return {"status": "error", "error": {"code": "not_found", "message": "Missing report"}}
        return original(decision)

    agent.apply = apply
    batch = [
        ("missing", "workspace__report__read", {"report_id": "missing"}),
        ("other", "research__context", {}),
        ("discover", "tools", {"names": ["research.context"]}),
        ("write", "workspace__plan__save", {}),
        ("after", "research__context", {}),
    ]

    async def respond(**kwargs):
        outputs = {m["call_id"]: json.loads(m["output"]) for m in kwargs["input"]
                   if m.get("type") == "function_call_output"}
        if not outputs:
            return {"output": [{"type": "function_call", "call_id": cid, "name": name,
                                "arguments": json.dumps(args)} for cid, name, args in batch]}, {}
        assert list(outputs) == [cid for cid, _, _ in batch]
        assert [item["call_id"] for item in outputs["missing"]["batch"]["not_executed_after"]] == ["write", "after"]
        assert outputs["other"]["status"] == "ok"
        assert outputs["discover"] == {"opened_tools": [], "already_available": ["research.context"]}
        for key in ("write", "after"):
            assert outputs[key]["status"] == "not_executed"
            assert outputs[key]["blocked_by_call_id"] == "missing"
        return {"output": [message({"text": "Verified the current context."})]}, {}

    asyncio.run(agent.run(SimpleNamespace(respond=respond), {}))
    assert "workspace.plan.save" not in executed


def test_unavailable_capability_defers_its_second_read_even_for_different_inputs(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    agent = ResearchAgent(tools, tools.begin("alice", study["id"]), TaskRequirements(
        allowed_tools=["workspace.report.read"],
    ))
    attempted = []

    def unavailable(decision):
        attempted.append(decision.step.arguments["report_id"])
        return {"status": "error", "error": {"code": "service_unavailable", "message": "Reader offline"}}

    original = agent.apply
    agent.apply = lambda decision: (
        unavailable(decision) if getattr(decision.step, "name", None) == "workspace.report.read"
        else original(decision)
    )

    async def respond(**request):
        receipts = [json.loads(item["output"]) for item in request["input"]
                    if item.get("type") == "function_call_output"]
        if receipts:
            assert [item["status"] for item in receipts] == ["error", "not_executed"]
            assert receipts[1]["blocked_by_call_id"] == "first"
            return {"output": [message({"text": "The report reader is unavailable."})]}, {}
        return {"output": [
            {"type": "function_call", "call_id": name, "name": "workspace__report__read",
             "arguments": json.dumps({"report_id": name})} for name in ("first", "second")
        ]}, {}

    asyncio.run(agent.run(SimpleNamespace(respond=respond), {}))
    assert attempted == ["first"]


def test_rejected_write_can_still_read_an_issued_receipt_but_not_a_new_object(tools):
    from grammosaic.assistant.workflows.runner import Decision
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    origin = "result:previous"
    agent.ctx.results[origin] = {"tool":"literature.keyword", "status":"ok", "result_ref":origin,
                                 "input":{}, "data":{"items":[]}}
    agent.handles.register(agent.ctx.results[origin])
    def call(name, args):
        return (Decision(step={"kind":"tool","name":name,"arguments":args}), name)
    write = call("code.execute", {})
    read = call("evidence.result", {"result_ref": agent.handles.encode(origin) + "#/data/items"})
    unknown = call("evidence.result", {"result_ref": "unissued#/data/items"})
    assert agent.independent_read_end([write, read, unknown, write], 0, "error", "not_found", "code__execute") == 2
    assert agent.independent_read_end([write, read, write], 0, "error", "conflict", "code__execute") == 1


@pytest.mark.parametrize("end_in_error", [False, True])
def test_turn_opens_one_conversation_and_releases_it_after_replay(tools, end_in_error):
    from contextlib import asynccontextmanager

    from grammosaic.assistant.workflows.conversation import open_local_conversation
    from grammosaic.platform.deepseek import DeepSeekResponseError

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    history = [{"kind": "message", "text": "Previous question"}]
    events = []

    @asynccontextmanager
    async def observe(client, invocation, **options):
        assert invocation is ctx
        async with open_local_conversation(client, invocation, **options) as turn:
            assert turn.surface.history == history
            events.append("open")
            try:
                yield turn
            finally:
                events.append("closed")

    agent = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["research.context"]), open_conversation=observe
    )
    saved = [
        {"output": [{"type": "function_call", "name": "research__context",
                     "arguments": "{}", "call_id": "read"}]},
        {"output": [] if end_in_error else [message({"text": "Done."})]},
    ]
    # Saved decisions must never dispatch or close a provider client.
    task = agent.run(None, {}, history=history, saved=saved)
    if end_in_error:
        with pytest.raises(DeepSeekResponseError):
            asyncio.run(task)
    else:
        assert asyncio.run(task)["text"] == "Done."
    assert events == ["open", "closed"]
