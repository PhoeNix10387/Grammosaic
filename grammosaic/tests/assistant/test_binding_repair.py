"""A rejected native binding can be corrected before any operation is dispatched."""

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.workflows.hosted_prompt import hosted_conversation
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.research.knowledge import store
from grammosaic.research.knowledge.models import FindReadings, WriteReadings
from tests.fixtures.assistant.advice import driver
from tests.fixtures.assistant.native import response
from tests.fixtures.assistant.tools import begin, call, start
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.mark.parametrize("name", ["workspace.proposal.create", "knowledge.save"])
def test_hosted_binding_repair_writes_only_the_corrected_operation(tools, name):
    ctx = begin(tools)
    tasks = TaskStore(tools.service, tools.config)
    question = "Save a measurement proposal or a coding rule."
    task = start(SimpleNamespace(store=tasks), ctx.research, question)
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert tasks.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    if name == "workspace.proposal.create":
        call(tools, ctx, "variables.read", ids=["grambank:GB028"])
        field, bad = "measurements", {"measurements": None}
        corrected = {"measurements": ["grambank:GB028"], "rationale": "Compare the raw codes."}

        def saved_count():
            return len(tools.service.proposals(ctx.owner, ctx.research_id))
    else:
        field, bad = "entries", {"entries": 42}
        corrected = {
            "entries": [
                {
                    "kind": "criterion",
                    "title": "Missing data",
                    "statement": "Keep unknowns separate.",
                }
            ]
        }

        def saved_count():
            return store.find(tools.service, ctx.owner, ctx.research_id, FindReadings()).total

    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=[], discoverable_tools=[name]))
    agent.open_conversation = hosted_conversation(
        {}, lambda _: None, agent.handles, restart_thread=lambda: False, read_branch=lambda: []
    )
    steps = [
        {"kind": "tools", "names": [name]},
        {"kind": "tool", "name": name, "arguments": bad},
        {"kind": "tool", "name": name, "arguments": corrected},
        {"kind": "answer", "text": "Saved."},
    ]

    async def respond(**request):
        step = steps.pop(0)
        receipts = [
            item["output"]
            for item in request["input"]
            if item.get("type") == "function_call_output"
        ]
        if step.get("arguments") == corrected:
            error = receipts[-1]
            assert error["status"] == "invalid_parameters"
            assert field in error["diagnostic"] and "array" in error["diagnostic"]
            assert saved_count() == 0
        if step["kind"] == "answer":
            assert receipts[-1]["status"] == "ok"
        return response({"step": step}), {}

    frame = {"current_request": {"source": "actual_user_message", "text": question}}
    asyncio.run(agent.run(SimpleNamespace(respond=respond), frame, user_turn=True))
    assert not steps and saved_count() == 1


def test_repeated_invalid_binding_without_new_evidence_stops():
    agent = driver()
    name = "knowledge.save"
    agent.requirements.allowed_tools = [name]
    step = {"kind": "tool", "name": name, "arguments": {"entries": 42}}
    with pytest.raises(RuntimeError, match="no_progress"):
        asyncio.run(agent.run(None, {}, saved=[response({"step": step}) for _ in range(2)]))


def test_unexpected_binding_error_is_not_a_parameter_diagnostic():
    agent = driver()
    name = "workspace.proposal.create"
    agent.requirements.allowed_tools = [name]

    def broken_lookup():
        raise TypeError("broken measurement lookup")

    agent.measurement_references = broken_lookup
    step = {"kind": "tool", "name": name, "arguments": {"measurements": ["grambank:Y"]}}
    with pytest.raises(TypeError, match="broken measurement lookup"):
        asyncio.run(agent.run(None, {}, saved=[response({"step": step})]))


@pytest.mark.parametrize("measurements", [{}, {"grambank:Y": True}, [], "grambank:Y", [None]])
def test_proposal_requires_an_array_of_issued_ids(measurements):
    agent = driver()
    agent.measurement_references = lambda: {"grambank:Y": {"id": "grambank:Y"}}
    with pytest.raises(ValueError, match="measurements"):
        agent.trusted_arguments("workspace.proposal.create", {"measurements": measurements})


@pytest.mark.parametrize("kind", [[], {}])
def test_invalid_source_kind_is_reported_at_the_selected_source(kind):
    agent = driver()
    target = {"kind": kind, "id": "E1"}
    entry = dict(kind="coding", title="Codes", statement="Definition", sources=[{"target": target}])
    decoded = agent.handles.decode_inputs({"entries": [entry]})
    with pytest.raises(ValidationError) as caught:
        WriteReadings.model_validate(decoded)
    field = ("entries", 0, "sources", 0, "target", "kind")
    assert all(e["loc"][:len(field)] == field for e in caught.value.errors())


@pytest.mark.parametrize(
    ("table", "path"),
    [
        ({"fields": 1, "origin": {"kind": "manual", "records": [["a"]]}}, "fields"),
        ({"fields": [None]}, "fields.0"),
        ({"origin": {"adjustments": 42}}, "origin.adjustments"),
        ({"origin": {"adjustments": [{"values": [False]}]}}, "origin.adjustments.0.values.0"),
        ({"origin": {"kind": "manual", "records": [None]}}, "origin.records.0"),
        ({"origin": {"kind": "manual", "records": [["a"], ["b", "c"]]}}, "origin.records.1"),
    ],
)
def test_knowledge_binding_locates_invalid_nested_input(table, path):
    entry = {"table": {"fields": [{"column": "id", "meaning": "Name"}], **table}}
    with pytest.raises(ValueError) as caught:
        driver().trusted_arguments("knowledge.save", {"entries": [{}, entry]})
    assert f"entries.1.table.{path}" in str(caught.value)


@pytest.mark.usefixtures("archived_multi_agent")
@pytest.mark.parametrize(
    ("references", "path"),
    [
        (None, "references"),
        ([42], "references.0"),
        ([{"missing_pattern": [None]}], "references.0.missing_pattern.0"),
        (
            [{"missing_pattern": [{"column_id": [], "reason": "x"}]}],
            "references.0.missing_pattern.0",
        ),
        ([{"missing_pattern": [{"column_id": "x"}]}], "references.0.missing_pattern.0"),
    ],
)
def test_worker_binding_locates_invalid_reference(references, path):
    with pytest.raises(ValueError) as caught:
        driver().trusted_arguments("research.worker.start", {"references": references})
    assert path in str(caught.value)
