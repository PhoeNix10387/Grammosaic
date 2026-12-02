"""Native runner integration for reading-segment reuse and safe stage handoff."""

import asyncio
import json
from copy import deepcopy
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.contracts import ToolResult
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def native(identity, name, **arguments):
    return {
        "type": "function_call",
        "call_id": identity,
        "name": name.replace(".", "__"),
        "arguments": json.dumps(arguments),
    }


def outputs(messages):
    return {
        item["call_id"]: json.loads(item["output"])
        for item in messages
        if item.get("type") == "function_call_output"
    }


def read(identity, name):
    arguments = {"material_id": "material:X"} if name == "measurement.read" else {}
    if name == "exploration.read":
        arguments = {"query": {"variables": ["material:X"]}}
    return native(identity, name, **arguments)


def finish(identity):
    return native(identity, "finish", disposition="continue", text="Reading assessed.")


def answer():
    return response({"step": {"kind": "answer", "text": "Checked."}}), {}


@pytest.fixture
def loop_agent(tools, monkeypatch):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Assess the available source.",
        ),
    )
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    agent = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(
            allowed_tools=[
                "measurement.read",
                "exploration.read",
                "workspace.read",
                "research.memory",
            ]
        ),
    )
    measurement = {
        "id": "db:X",
        "name": "Order",
        "definition": "Published meaning",
        "value_domain": {"categories": [{"code": "1", "description": "Present"}]},
    }
    interpretation = {
        "statement": "Presence is attested.",
        "category_rules": [{"code": "1", "description": "Attested"}],
    }
    reference = {"id": "db:X", "sha256": "exact-digest"}
    values = {
        "research.memory": {
            "version": 1,
            "entries": [
                {
                    "id": "expert:1",
                    "record_type": "expert_guidance",
                    "summary": "Keep uncertain cases",
                    "text": "Keep uncertain cases",
                    "status": "active",
                    "qualification": "Assess their influence separately",
                },
            ],
        },
        "measurement.read": {
            "measurement_ref": reference,
            "measurement": measurement,
            "interpretations": [interpretation],
            "material_id": "material:X",
        },
        "exploration.read": {
            "variables": [
                {
                    "variable_id": "db:X",
                    "column_id": "material:X",
                    "column_name": "Order",
                    "source_measurement": reference,
                    "measurement": measurement,
                    "adopted_interpretations": [interpretation],
                    "scope": {"families": ["f"]},
                    "included_codes": ["1"],
                    "selected_units": 7,
                    "coverage": {"units": 7},
                }
            ],
            "total": 7,
            "descriptive": {"common_units": 7, "candidate_units": 8},
        },
        "workspace.read": {"title": ctx.research["title"], "other": "Visible change"},
    }
    original_call = tools.call

    def synthetic_call(invocation, name, arguments):
        if name not in values:
            return original_call(invocation, name, arguments)
        result = ToolResult(
            tool=name,
            status="ok",
            research_id=ctx.research_id,
            evidence=None,
            result_ref="result:synthetic:" + name,
            input=arguments,
            data={"value": deepcopy(values[name])},
        )
        # Persist the full original just as the dispatcher does. ResearchAgent.apply
        # applies compact before the native feedback and handle encoding paths.
        invocation.results[result.result_ref] = result.model_dump(mode="json")
        return result

    monkeypatch.setattr(tools, "call", synthetic_call)
    return agent


def directory(messages, reference):
    return next(
        entry
        for entry in current_frame(messages)["saved_evidence"]
        if entry["result_ref"] == reference
    )


def test_runner_reuses_meaning_and_directory_then_restores_full_next_segment(loop_agent):
    agent = loop_agent

    class Client:
        count = 0
        exploration_ref = None

        async def respond(self, **kwargs):
            self.count += 1
            messages = kwargs["input"]
            feedback = outputs(messages)
            if self.count == 1:
                return {"output": [read("measurement", "measurement.read")]}, {}
            if self.count == 2:
                assert feedback["measurement"]["status"] == "ok"
                assert feedback["measurement"]["data"]["value"]["measurement"]["definition"]
                return {"output": [read("exploration", "exploration.read")]}, {}
            if self.count == 3:
                value = feedback["exploration"]
                self.exploration_ref = value["result_ref"]
                column = value["data"]["value"]["variables"][0]
                assert column["meaning_from"] == {
                    "result_ref": feedback["measurement"]["result_ref"],
                    "call_id": "measurement",
                    "fields": ["measurement", "interpretation_summary"],
                }
                assert column["effective_category_rules"] and column["selected_units"] == 7
                assert self.exploration_ref not in {
                    item["result_ref"] for item in current_frame(messages)["saved_evidence"]
                }
                return {"output": [finish("stage")]}, {}
            if self.count == 4:
                assert list(feedback) == ["stage"]
                assert "completed_work" in current_frame(messages)
                saved = directory(messages, self.exploration_ref)
                assert "supplied_in_call" not in saved
                assert {"saved_columns", "saved_scope", "saved_counts", "input"} <= saved.keys()
                return {"output": [read("reopened", "exploration.read")]}, {}
            assert self.count == 5
            column = feedback["reopened"]["data"]["value"]["variables"][0]
            assert "meaning_from" not in column
            assert column["measurement"] and column["interpretation_summary"]
            assert "earlier_call_id" not in feedback["reopened"]
            return answer()

    assert (
        asyncio.run(agent.run(Client(), {"memory_reader": "research.memory"}))["text"] == "Checked."
    )


def test_cross_batch_meaning_reference_defers_handoff_until_clean_finish(loop_agent):
    agent = loop_agent

    class Client:
        count = 0

        async def respond(self, **kwargs):
            self.count += 1
            messages = kwargs["input"]
            feedback = outputs(messages)
            if self.count == 1:
                return {"output": [read("measurement", "measurement.read")]}, {}
            if self.count == 2:
                return {"output": [read("exploration", "exploration.read"), finish("linked")]}, {}
            if self.count == 3:
                assert "completed_work" not in current_frame(messages)
                assert (
                    feedback["exploration"]["data"]["value"]["variables"][0]["meaning_from"][
                        "call_id"
                    ]
                    == "measurement"
                )
                assert feedback["linked"]["status"] != "error"
                assert "measurement" in feedback
                return {"output": [finish("clean")]}, {}
            assert self.count == 4
            assert list(feedback) == ["clean"]
            assert "completed_work" in current_frame(messages)
            return answer()

    assert (
        asyncio.run(agent.run(Client(), {"memory_reader": "research.memory"}))["text"] == "Checked."
    )


def test_workspace_reference_to_call_context_prevents_dangling_handoff(loop_agent):
    class Client:
        count = 0

        async def respond(self, **kwargs):
            self.count += 1
            messages = kwargs["input"]
            feedback = outputs(messages)
            if self.count == 1:
                return {"output": [read("workspace", "workspace.read"), finish("linked")]}, {}
            if self.count == 2:
                assert feedback["workspace"]["supplied_context_fields"] == ["title"]
                assert feedback["workspace"]["data"]["value"] == {"other": "Visible change"}
                assert "completed_work" not in current_frame(messages)
                return {"output": [finish("clean")]}, {}
            assert self.count == 3
            assert list(feedback) == ["clean"]
            assert "completed_work" in current_frame(messages)
            return answer()

    frame = {
        "memory_reader": "research.memory",
        "research_state": {"title": loop_agent.ctx.research["title"]},
    }
    assert asyncio.run(loop_agent.run(Client(), frame))["text"] == "Checked."


def test_worker_retains_complete_feedback_without_segment_projection(loop_agent):
    agent = loop_agent
    agent.ctx.worker_scope = {"purpose": "readability"}

    class Observed(Exception):
        pass

    class Client:
        count = 0

        async def respond(self, **kwargs):
            self.count += 1
            messages = kwargs["input"]
            if self.count == 1:
                return {"output": [read("measurement", "measurement.read")]}, {}
            if self.count == 2:
                return {
                    "output": [
                        read("exploration", "exploration.read"),
                        read("workspace", "workspace.read"),
                    ]
                }, {}
            feedback = outputs(messages)
            column = feedback["exploration"]["data"]["value"]["variables"][0]
            assert column["measurement"] and column["interpretation_summary"]
            assert "meaning_from" not in column
            assert "supplied_context_fields" not in feedback["workspace"]
            assert feedback["workspace"]["data"]["value"]["title"] == agent.ctx.research["title"]
            scope = feedback["exploration"]["evidence_scope"]
            assert "saved_columns" in scope and "supplied_in_call" not in scope
            assert feedback["exploration"]["result_ref"] not in {
                item["result_ref"] for item in current_frame(messages)["saved_evidence"]
            }
            raise Observed

    frame = {
        "memory_reader": "research.memory",
        "research_state": {"title": loop_agent.ctx.research["title"]},
    }
    with pytest.raises(Observed):
        asyncio.run(agent.run(Client(), frame))


def test_memory_context_reference_survives_stage_boundary_and_expert_update(
    loop_agent, monkeypatch
):
    from grammosaic.assistant.tasks.memory import directory

    entry = {
        "id": "expert:1",
        "record_type": "expert_guidance",
        "summary": "Keep uncertain cases",
        "status": "active",
        "qualification": "Assess their influence separately",
    }
    state = {"entries": directory([entry])}
    monkeypatch.setattr(
        "grammosaic.assistant.tasks.memory.current_memory", lambda *args, **kwargs: deepcopy(state)
    )

    class Client:
        count = 0

        async def respond(self, **kwargs):
            self.count += 1
            messages = kwargs["input"]
            feedback = outputs(messages)
            if self.count == 1:
                return {"output": [native("memory", "research.memory"), finish("linked")]}, {}
            if self.count == 2:
                reading = feedback["memory"]
                assert reading["supplied_context_entries"] == ["expert:1"]
                assert "completed_work" not in current_frame(messages)
                assert (
                    current_frame(messages)["research_memory"]["entries"][0]["summary"]
                    == entry["summary"]
                )
                state["entries"] = directory(
                    [
                        {**entry, "status": "superseded", "superseded_by": "expert:2"},
                        {
                            "id": "expert:2",
                            "record_type": "expert_guidance",
                            "summary": "Exclude uncertain cases in the main analysis",
                        },
                    ]
                )
                return {"output": [finish("clean")]}, {}
            assert self.count == 3
            assert list(feedback) == ["clean"]
            assert "completed_work" in current_frame(messages)
            restored = deepcopy(current_frame(messages)["research_memory"])
            for record in restored["entries"]:
                assert record.pop("read_by_id") is True
                record["read"] = {
                    "tool": "research.record.read",
                    "arguments": {"record_id": record["id"]},
                }
            assert restored == state
            return answer()

    assert (
        asyncio.run(loop_agent.run(Client(), {"memory_reader": "research.memory"}))["text"]
        == "Checked."
    )


def test_retained_frozen_schemas_keep_scope_and_differences_after_native_decision():
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.session import SessionPrompt

    shared_columns = [{"name": f"source_field_{i}", "datatype": "string"} for i in range(8)]
    source_note = "Independent frozen provenance for input columns. " * 5

    def schema(identity, scope, columns):
        return {
            "tool": "data.wide_schema",
            "status": "ok",
            "result_ref": identity,
            "input": {"query": {"scope": scope}},
            "data": {"value": {
                "preparation_job_id": identity,
                "generation": 1,
                "read_only": True,
                "execution_authorized": False,
                "value": {
                    "columns": columns,
                    "column_sources": {"coordinates": source_note},
                    "scope_exclusions": scope,
                },
            }},
        }

    first = schema("E1", {"family_roots": ["other"]}, shared_columns)
    changed_columns = shared_columns[:4] + [
        {"name": "source_field_4", "datatype": "number"},
    ] + shared_columns[5:]
    second = schema("E2", {"family_roots": ["one"]}, changed_columns)
    registry = SimpleNamespace(catalogue=lambda: [])
    surface = SessionPrompt({}, [], registry)

    def packet():
        return surface.messages([], [], [])

    opening = packet()
    surface.extend([native("first", "data.wide_schema"), native("second", "data.wide_schema")])
    surface.append_output("first", first)
    surface.append_output("second", second)
    before = packet()
    assert outputs(before) == {"first": first, "second": second}
    surface.extend([finish("stage")])
    surface.append_output("stage", {"status": "ok"})
    retained = outputs(packet())
    assert retained["first"] == first
    assert retained["second"]["input"] == second["input"]
    schema_value = retained["second"]["data"]["value"]["value"]
    assert schema_value["scope_exclusions"] == {"family_roots": ["one"]}
    assert schema_value["columns"] == [
        {"exact_rows_from": "E1#/data/value/value/columns", "offset": 0, "count": 4},
        changed_columns[4],
        {"exact_rows_from": "E1#/data/value/value/columns", "offset": 5, "count": 3},
    ]
    assert schema_value["exact_fields_from"] == {
        "column_sources": "E1#/data/value/value/column_sources",
    }
    assert outputs(before)["second"] == second
    assert outputs(opening) == {}

    surface.handoff(len(surface.exchanges) - 2, [], "task", 1)
    assert set(outputs(packet())) == {"stage"}
    surface.extend([native("reopened", "data.wide_schema")])
    surface.append_output("reopened", second)
    surface.extend([{"type": "message"}])
    assert outputs(packet())["reopened"] == second
    assert outputs(packet())["reopened"]["data"]["value"]["value"]["columns"] == changed_columns
