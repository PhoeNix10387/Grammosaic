"""Current-step inputs and located measurement saves, without UI or model calls."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.advice import native_choice_schema
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve
from grammosaic.research.workbench.state import CreateResearch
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
        "status": "ok",
        "result_ref": "search",
        "data": {
            "items": [
                {
                    "card": {
                        "id": "x",
                        "source": {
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
    wrapper = compact({
        "tool": "evidence.result", "status": "ok", "result_ref": "result:expanded",
        "input": {"result_ref": source["result_ref"]}, "data": {"value": source},
    })
    assert len(str(wrapper)) < 2500
    assert source == before
    assert (
        resolve({"search": {"status": "ok", **source}}, "search#/data/items/0/card")["source"][
            "Description"
        ]
        == before["data"]["items"][0]["card"]["source"]["Description"]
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
        "measurements": ["grambank:GB028"],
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
                    "text": "Read complete.",
                }
            }
        )
    )
    assert result["text"] == "Read complete."
    definition = {"properties": {"target": {}, "action": {}}, "required": []}
    from grammosaic.app.research.action_contracts import ActionTarget

    schema = native_choice_schema(definition, ActionTarget.model_json_schema())
    assert all(branch["properties"]["action"]["const"] != "adopt" for branch in schema["anyOf"])


def test_repeated_evidence_keeps_the_original_observation(tools):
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
    assert again == first
    assert driver.apply(decision) == first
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

    tools.service.actions = SimpleNamespace(publish=unavailable)
    monkeypatch.setattr(actions, "operation_receipt", absent)
    args = actions.AskInput(
        operation_id=str(uuid4()), question="Which source?", gaps=["Source undecided"]
    )
    with pytest.raises(ToolFailure, match="Installed data are loading") as error:
        tools._action(ctx, args, host.PublishQuestion, "publish")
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


@pytest.mark.parametrize(
    "fragment",
    [
        [{"status": "undetermined"}],
        "source text",
        44,
        None,
        {"items": [{"society": "Javanese"}, {"society": None}, {"society": {}}]},
        {"items": None},
    ],
)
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
