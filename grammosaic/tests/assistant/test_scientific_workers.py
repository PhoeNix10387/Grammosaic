"""Synthetic bounded child-task lifecycle, without provider dispatch."""
# ruff: noqa: F401,F811

from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import BaseModel, Field


from grammosaic.app.storage import TaskRow
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tasks.workers import read, start, stop
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import ConflictError
from tests.fixtures.workspace import clients, create

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


class Request(BaseModel):
    purpose: str = "research"
    operation_id: str
    title: str = "Check definitions"
    question: str = "Read the measurement definitions and identify contrary cases."
    rationale: str = "The definition may not fit the question."
    expected_output: str = "Evidence with actual reading scope and limitations."
    references: list = Field(default_factory=list)
    allow_computation: bool = False


@pytest.fixture
def worker_case(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    owner = client.get("/api/auth/me").json()["id"]
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    source = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            question="Read and investigate these sources.",
        ),
    )
    ctx = Invocation(
        owner,
        research["id"],
        source["input"],
        task_id=source["id"],
        task_generation=source["generation"],
    )
    return runtime, ctx, submitted


def test_worker_request_is_frozen_and_retry_does_not_enqueue_twice(worker_case):
    runtime, ctx, submitted = worker_case
    request = Request(operation_id=uuid4().hex)
    child = start(runtime, ctx, request)
    assert start(runtime, ctx, request) == child
    assert len(submitted) == 1
    assert "input" not in child
    child = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    assert child["worker"]["parent_task_id"] == ctx.task_id
    assert child["worker"]["parent_generation"] == ctx.task_generation
    from grammosaic.app.research.user_messages import latest_research_user_event

    with runtime.store.database.session() as session:
        assert child["worker"]["user_input_cursor"] == latest_research_user_event(
            session, ctx.research_id
        )
    assert child["worker"]["user_input_cursor"] > 0
    assert not child.get("delegation_id")
    assert child["references"] == []
    assert "research.worker.start" not in child["worker"]["allowed_tools"]
    assert "code.execute" not in child["worker"]["allowed_tools"]
    assert child["input"]["id"] == ctx.research_id


def test_partial_failure_preserves_evidence_and_stop_blocks_late_write(worker_case):
    runtime, ctx, _ = worker_case
    child = start(runtime, ctx, Request(operation_id=uuid4().hex))
    evidence = {
        "tool": "variables.read",
        "status": "ok",
        "result_ref": "result:part",
        "data": {"value": {"definition": "Contrary case"}},
        "resource_versions": {},
    }
    assert runtime.store.write(child["id"], 1, "tool_completed", {}, artifact=evidence)
    args = SimpleNamespace(worker_id=child["id"])
    assert read(runtime, ctx, args)["evidence"][0]["result_ref"] == "result:part"
    assert ctx.results["result:part"]["data"]["value"]["definition"] == "Contrary case"
    result = stop(runtime, ctx, SimpleCommand(operation_id=uuid4().hex, worker_id=child["id"]))
    assert result["status"] == "stopped"
    assert not runtime.store.write(
        child["id"], 1, "result", {"text": "Late answer"}, status="succeeded"
    )
    assert read(runtime, ctx, args)["evidence"][0]["result_ref"] == "result:part"


class SimpleCommand(BaseModel):
    operation_id: str
    worker_id: str


def test_workers_are_bounded_and_cannot_recursively_dispatch(worker_case):
    runtime, ctx, _ = worker_case
    child = start(runtime, ctx, Request(operation_id=uuid4().hex))
    nested = Invocation(
        ctx.owner, ctx.research_id, ctx.research, task_id=child["id"], task_generation=1
    )
    with pytest.raises(ConflictError, match="cannot create"):
        start(runtime, nested, Request(operation_id=uuid4().hex))
    start(runtime, ctx, Request(operation_id=uuid4().hex))
    with pytest.raises(ConflictError, match="two"):
        start(runtime, ctx, Request(operation_id=uuid4().hex))
    with runtime.store.database.session() as session:
        parent = session.get(TaskRow, ctx.task_id)
        parent.status = "stopped"
        session.commit()
    with pytest.raises(ConflictError, match="no longer live"):
        start(runtime, ctx, Request(operation_id=uuid4().hex))


def test_worker_runtime_uses_fresh_context_and_same_configured_reasoning(worker_case, monkeypatch):
    import asyncio

    from grammosaic.assistant.tasks.runtime import AssistantRuntime

    runtime, ctx, _ = worker_case
    child = start(runtime, ctx, Request(operation_id=uuid4().hex))
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    observed = {}
    structured = {
        "summary": "Measurement does not fit",
        "actual_read_scope": [],
        "findings": ["The task premise does not hold"],
        "evidence_refs": [],
        "contrary_evidence": [],
        "limitations": [],
        "requests": [],
    }

    class Driver:
        def __init__(self, tools, invocation, requirements, skills):
            observed["requirements"] = requirements
            self.handles = SimpleNamespace(encode=lambda value: value)

        def activate(self, skill, part):
            observed["skill"] = (skill, part)

        def open_tools(self, names):
            observed["direct_readers"] = list(names)

        async def run(self, client, frame, *, history, thinking):
            observed.update(frame=frame, history=history, thinking=thinking, client=client)
            return {"text": structured["summary"], "worker_output": structured}

    monkeypatch.setattr("grammosaic.assistant.tasks.runtime.ResearchAgent", Driver)
    toolset = SimpleNamespace(tools={"variables.read": SimpleNamespace(effect="read")})
    client = object()
    output = asyncio.run(
        AssistantRuntime._assist_worker(runtime, toolset, ctx, row, lambda *args: True, client)
    )
    assert output["worker_output"] == structured
    assert observed["history"] == []
    assert observed["frame"]["current_request"]["source"] == "bounded_worker_task"
    assert "delegation" not in observed["frame"]
    assert "session_context" not in observed["frame"]
    assert observed["thinking"] == runtime.config.assistant_reasoning_effort
    assert observed["client"] is client
    assert observed["skill"] == ("research", "worker")
    assert observed["requirements"].allowed_tools == []
    assert observed["direct_readers"] == []
    assert observed["requirements"].discoverable_tools == ["variables.read"]


def test_failed_worker_keeps_committed_partial_output(worker_case):
    runtime, ctx, _ = worker_case
    child = start(runtime, ctx, Request(operation_id=uuid4().hex))
    partial = {
        "tool": "variables.read",
        "status": "ok",
        "result_ref": "result:partial",
        "data": {"value": {"definition": "Narrow scope"}},
    }
    assert runtime.store.write(child["id"], 1, "tool_completed", {}, artifact=partial)
    failed_read = {
        "result_ref": "result:failed-read",
        "tool": "literature.read",
        "status": "error",
        "error": {"code": "not_found", "user_message": "Requested source is unavailable"},
    }
    assert runtime.store.write(child["id"], 1, "tool_completed", {}, artifact=failed_read)
    assert runtime.store.write(
        child["id"], 1, "error", {"message": "Source unavailable"}, status="failed"
    )
    result = read(runtime, ctx, SimpleNamespace(worker_id=child["id"]))
    assert result["status"] == "failed"
    assert result["error"] == "Source unavailable"
    evidence = {value["result_ref"]: value for value in result["evidence"]}
    assert "result:partial" in evidence
    assert evidence["result:failed-read"]["error"] == failed_read["error"]
    assert ctx.results["result:partial"] == partial
