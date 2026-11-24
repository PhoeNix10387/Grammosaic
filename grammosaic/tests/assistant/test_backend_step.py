"""Current-step inputs and located measurement saves, without UI or model calls."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.app.research.contracts import CreateResearch
from grammosaic.assistant.tasks.context import operation_context
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.advice import native_choice_schema
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent, TaskRequirements
from tests.fixtures.assistant.native import native_parameters
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_invalid_source_locations_are_rejected(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    read = tools.call(ctx, "variables.read", {"ids": ["grambank:GB028"]})
    with pytest.raises(ToolFailure):
        tools.references(ctx, [read.result_ref + "#/data/items/99"])
    for bad in ("#/data/items/-1", "#/data/items/01", "#data/items/0"):
        with pytest.raises(ToolFailure):
            tools.references(ctx, [read.result_ref + bad])
    fragment = tools.call(
        ctx, "evidence.result", {"result_ref": read.result_ref + "#/data/items/0"}
    )
    assert fragment.data["value"] == read.data["items"][0]


def test_search_root_expansion_stays_brief_and_full_definition_is_addressable():
    source = {
        "tool": "variables.keyword",
        "result_ref": "search",
        "data": {
            "items": [
                {
                    "card": {
                        "id": "x",
                        "parameter": {
                            "Name": "x",
                            "Description": "Long original definition. " * 10000,
                        },
                    },
                }
            ]
        },
    }
    before = deepcopy(source)
    view = compact(source)
    assert len(str(view)) < 2000
    wrapper = compact({"tool": "evidence.result", "data": {"value": source}})
    assert len(str(wrapper)) < 2500
    assert source == before
    assert (
        resolve(
            {"search": {"status": "ok", **source}}, "search#/data/items/0/card"
        )["parameter"]["Description"]
        == before["data"]["items"][0]["card"]["parameter"]["Description"]
    )


def test_nonce_and_choices_are_host_bound_and_plain_reply_needs_no_menu(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    driver = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["workspace.proposal.create"])
    )
    tools.call(ctx, "variables.read", {"ids": ["grambank:GB028"]})
    model = driver.model_arguments(
        "workspace.proposal.create",
        tools.tools["workspace.proposal.create"].input.model_json_schema(),
    )
    assert "operation_id" not in model["properties"]
    args = {
        "target": {"kind": "measurements", "measurements": []},
        "rationale": "Choice",
        "evidence_refs": [],
    }
    assert (
        driver.trusted_arguments("workspace.proposal.create", args)["operation_id"]
        == driver.trusted_arguments("workspace.proposal.create", args)["operation_id"]
    )
    result = driver.apply(
        Decision.model_validate(
            {
                "step": {
                    "kind": "finish",
                    "disposition": "answer",
                    "report": {"text": "Read complete."},
                }
            }
        )
    )
    assert result["text"] == "Read complete."
    ctx.results["job-read"] = {
        "tool": "analysis.job",
        "status": "ok",
        "data": {
            "value": {
                "id": "owned-job",
                "generation": 3,
                "status": "running",
            }
        },
    }
    stop_schema = driver.model_arguments(
        "analysis.stop_job", tools.tools["analysis.stop_job"].input.model_json_schema()
    )
    assert "expected_generation" not in stop_schema["properties"]
    stopped_args = driver.trusted_arguments("analysis.stop_job", {"job_id": "owned-job"})
    assert stopped_args["expected_generation"] == 3
    assert "operation_id" in stopped_args
    definition = {"properties": {"target": {}, "action": {}}, "required": []}
    from grammosaic.app.research.action_contracts import ActionTarget

    schema = native_choice_schema(definition, ActionTarget.model_json_schema())
    assert all(branch["properties"]["action"]["const"] != "adopt" for branch in schema["anyOf"])


def test_default_operations_exclude_completed_history_and_keep_current_handoff():
    state = {
        "preparations": [{"id": "done", "status": "ready"}, {"id": "working", "status": "running"}],
        "receipts": [
            {"id": "old", "action": "start", "job": {"id": "j1", "status": "completed"}},
            {"id": "live", "action": "start", "job": {"id": "j2", "status": "running"}},
            {"id": "handoff", "action": "adopt", "continuation_task_id": "this-task"},
        ],
    }
    live_read = {
        "tool": "analysis.job",
        "status": "ok",
        "data": {"value": {"id": "j2", "status": "running"}},
    }
    assert [p["id"] for p in operation_context(state, "this-task")["submitted_operations"]] == [
        "handoff"
    ]
    value = operation_context(state, "this-task", [live_read])
    assert [p["id"] for p in value["preparations"]] == ["working"]
    assert [p["id"] for p in value["submitted_operations"]] == ["live", "handoff"]
    assert len(state["receipts"]) == 3


def test_repeated_evidence_reports_no_progress_without_refetching(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    read = tools.call(ctx, "variables.read", {"ids": ["grambank:GB028"]})
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["evidence.result"]))
    decision = Decision.model_validate(
        {
            "step": {
                "kind": "tool",
                "name": "evidence.result",
                "arguments": {"result_ref": read.result_ref + "#/data/items/0"},
            }
        }
    )
    first = driver.apply(decision)
    progress = ctx.progress
    again = driver.apply(decision)
    assert first["status"] == "ok"
    assert again["error"]["code"] == "no_progress"
    assert ctx.progress == progress
    # The loop, rather than direct dispatch, owns repeated-failure termination.
    assert driver.apply(decision)["error"]["code"] == "no_progress"
    assert ctx.progress == progress


def test_unavailable_assets_without_committed_receipt_are_a_known_wait(monkeypatch, tools):
    from grammosaic.app.research import action_contracts as host
    from grammosaic.assistant.tools.handlers import actions
    from grammosaic.errors import AssetUnavailableError, NotFoundError

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    ctx.task_id, ctx.task_generation = "test-task", 1

    def unavailable(*args):
        raise AssetUnavailableError("Installed data are loading")

    def absent(*args, **kwargs):
        raise NotFoundError

    tools.service.actions = SimpleNamespace(stop=unavailable)
    monkeypatch.setattr(actions, "operation_receipt", absent)
    args = actions.StopInput(operation_id=str(uuid4()), job_id="owned-job", expected_generation=1)
    with pytest.raises(ToolFailure, match="Installed data are loading") as error:
        tools._action(ctx, args, host.StopResearchJob, "stop")
    assert error.value.code == "service_unavailable"
    assert not ctx.unknown_operations


def test_tool_reports_asset_readiness_failure_instead_of_aborting(tools):
    from dataclasses import replace

    from grammosaic.errors import AssetUnavailableError

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])

    def unavailable(*args):
        raise AssetUnavailableError("Installed data are loading")

    tools.tools["research.context"] = replace(tools.tools["research.context"], handler=unavailable)
    result = tools.call(ctx, "research.context", {})
    assert result.status == "error"
    assert result.error.code == "service_unavailable"
    assert result.error.message == "Installed data are loading"
    assert result.data == {"public_error": "data_asset_unavailable"}
    assert not ctx.unknown_operations


def test_discovery_report_cannot_bypass_read_only_tools_with_a_menu(tools):
    from grammosaic.assistant.workflows.runner import Report

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    driver = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["variables.read", "evidence.result"])
    )
    report_schema = native_parameters(driver, "finish")["properties"]["report"]["anyOf"][0]
    assert "research_questions" not in report_schema["properties"]
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Report(text="Candidates", research_questions=[{"question": "Choose a pair"}])
    offered = {function["name"] for function in driver.native_surface()[0]}
    assert "research__ask" not in offered


@pytest.mark.parametrize("fragment", [[{"status": "undetermined"}], "source text", 44, None])
def test_evidence_index_accepts_non_object_fragments(tools, fragment):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    ctx.results["result:fragment"] = {
        "result_ref": "result:fragment",
        "tool": "evidence.result",
        "status": "ok",
        "data": {"value": fragment},
        "input": {"result_ref": "result:source#/data/value/pairs"},
    }
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["evidence.result"]))
    entry = next(
        item for item in driver.evidence_index() if item["result_ref"] == "result:fragment"
    )
    assert entry.get("relation") is None
    assert entry.get("available_member_names", []) == []
    assert ctx.results["result:fragment"]["data"]["value"] == fragment
    driver.native_surface()
