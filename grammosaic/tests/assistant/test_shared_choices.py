"""Assistant choices call shared writes and distinguish current state from frozen context."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.context import research_content
from grammosaic.assistant.tools.handlers.workspace import ProposalCreate, WorkspaceTools
from grammosaic.assistant.tools.types import ToolFailure
from tests.fixtures.assistant.native import native_parameters


class Tools(WorkspaceTools):
    def references(self, ctx, refs):
        pass

    def __init__(self, service):
        self.service = service


def test_choice_writes_bind_original_task_generation():
    calls = []
    service = SimpleNamespace(
        assistant_state=lambda *args: {},
        propose_plan=lambda *a, **kw: calls.append((a, kw)) or {"id": "p"},
    )
    ctx = SimpleNamespace(owner="owner", research_id="research", task_id="task", task_generation=4)
    command = ProposalCreate(
        operation_id="proposal-task",
        target={
            "kind": "plan",
            "plan_id": "plan",
            "expected_version": 1,
            "updates": [{"field": "question", "value": "New question"}],
        },
        rationale="Question",
    )
    assert Tools(service).workspace_proposal_create(ctx, command) == {"value": {"id": "p"}}
    assert calls[0][0][:2] == ("owner", "research")
    assert calls[0][0][2].plan_id == "plan"
    assert calls[0][1] == {"task_context": {"task_id": "task", "generation": 4}}
    ctx.task_generation = None
    with pytest.raises(ToolFailure):
        Tools(service).workspace_proposal_create(ctx, command)
    assert len(calls) == 1


def test_proposal_read_uses_current_shared_state():
    current = [{"id": "old-turn", "status": "pending"}]
    service = SimpleNamespace(proposals=lambda owner, research_id: current)
    ctx = SimpleNamespace(owner="owner", research_id="research")
    tools = Tools(service)
    assert tools.workspace_proposals_read(ctx, None) == {"items": current}
    current[0]["status"] = "adopted"
    assert tools.workspace_proposals_read(ctx, None)["items"][0]["status"] == "adopted"


def test_persistent_requirements_and_reasons_are_shared_context():
    state = {
        "requirements": [{"id": "r", "version": 1, "text": "Question"}],
        "exclusions": [{"kind": "measurement", "id": "x", "reason": "Reason"}],
        "plans": [{"choice_reasons": {"definition": "Evidence"}}],
    }
    projection = research_content(state)
    assert projection["requirements"] == [
        {**state["requirements"][0], "record_id": "requirement:r:1"}
    ]
    assert projection["exclusions"] == state["exclusions"]
    assert projection["plans"] == state["plans"]


def test_native_choice_targets_shared_pending_proposals_from_earlier_turns():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.allowed_tools = ["research.ask"]
    proposals = [{"id": "prior-plan-proposal", "status": "pending", "kind": "plan"}]
    agent.tools.service = SimpleNamespace(proposals=lambda *args: proposals)
    schema = native_parameters(agent, "research.ask")
    options = schema["$defs"]["ResearchChoiceOption"]["anyOf"]
    adoption = next(o for o in options if o["properties"]["action"]["const"] == "adopt_proposal")
    assert "enum" not in adoption["properties"]["target"]["properties"]["proposal_id"]
    proposals[0]["status"] = "adopted"
    assert native_parameters(agent, "research.ask") == schema


def test_native_plan_patch_uses_strict_source_code_keys():
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
    from tests.fixtures.assistant.advice import context, tools

    registry = tools()
    registry.service = SimpleNamespace(proposals=lambda *args: [])
    ctx = context()
    ctx.research["plans"] = [
        {
            "id": "p",
            "variables": [{"id": "m", "measurement": {"id": "grambank:y", "sha256": "test"}}],
            "definition": {"y_id": "grambank:y", "y_codes": {"a": 0, "b": 1}},
        }
    ]
    agent = ResearchAgent(
        registry, ctx, TaskRequirements(allowed_tools=["workspace.proposal.create"])
    )
    schema = native_parameters(agent, "workspace.proposal.create")
    mapping = schema["$defs"]["CodesUpdate"]["properties"]["value"]
    assert mapping["type"] == "array"
    assert mapping["items"]["additionalProperties"] is False
    trusted = agent.trusted_arguments(
        "workspace.proposal.create",
        {
            "target": {
                "kind": "plan",
                "plan_id": "p",
                "expected_version": 1,
                "updates": [
                    {"field": "definition.y_codes", "value": [{"code_id": "a", "value": 0}]}
                ],
            },
            "rationale": "Question",
            "evidence_refs": [],
        },
    )
    assert trusted["target"]["updates"][0]["value"] == {"a": 0}


def test_adopted_plan_start_binding_only_uses_exact_proposal_target():
    from grammosaic.assistant.tasks.actions import saved_plan_results

    ctx = SimpleNamespace(
        owner="o",
        research_id="r",
        results={
            "resolve": {
                "tool": "workspace.proposal.resolve",
                "status": "ok",
                "input": {"outcome": "adopt", "proposal_id": "proposal"},
                "data": {
                    "value": {
                        "plans": [
                            {"id": "target", "version": 3},
                            {"id": "unrelated", "version": 8},
                        ]
                    }
                },
            }
        },
    )
    service = SimpleNamespace(
        proposal=lambda *args: {
            "kind": "plan",
            "status": "adopted",
            "plan_id": "target",
            "adopted_plan_version": 3,
        }
    )
    assert saved_plan_results(ctx, service) == [{"id": "target", "version": 3}]
    ctx.results["resolve"]["input"]["outcome"] = "dismiss"
    assert saved_plan_results(ctx, service) == []


def test_measurement_proposal_uses_shared_command_and_original_generation():
    from grammosaic.research.choices import ProposeMeasurements

    calls = []
    service = SimpleNamespace(
        assistant_state=lambda *args: {},
        propose_measurements=lambda *a, **kw: calls.append((a, kw)) or {"id": "m"},
    )
    ctx = SimpleNamespace(owner="owner", research_id="research", task_id="task", task_generation=2)
    command = ProposalCreate(
        operation_id="measurement-proposal",
        target={"kind": "measurements", "measurements": [{"id": "grambank:Y", "sha256": "source"}]},
        rationale="Alternative measurement",
        evidence_refs=["result:original"],
    )
    result = Tools(service).workspace_proposal_create(ctx, command)
    assert result == {"value": {"id": "m"}}
    original = calls[0][0][2]
    assert isinstance(original, ProposeMeasurements)
    assert original.measurements[0].id == "grambank:Y"
    assert original.evidence_refs == ["result:original"]
    assert calls[0][1] == {"task_context": {"task_id": "task", "generation": 2}}


def test_plan_proposal_reuses_domain_validation_without_committing_invalid_updates():
    from pydantic import ValidationError

    calls = []
    service = SimpleNamespace(get=lambda *args: {}, propose_plan=lambda *a, **kw: calls.append(a))
    ctx = SimpleNamespace(owner="owner", research_id="research", task_id="task", task_generation=2)
    command = ProposalCreate(
        operation_id="invalid-plan-proposal",
        target={
            "kind": "plan",
            "plan_id": "p",
            "expected_version": 1,
            "updates": [
                {"field": "question", "value": "First"},
                {"field": "question", "value": "Duplicate"},
            ],
        },
        rationale="Question",
    )
    with pytest.raises(ValidationError, match="同一建议不能重复修改同一选择"):
        Tools(service).workspace_proposal_create(ctx, command)
    assert not calls


def test_stable_native_identity_fields_keep_host_issuance_checks():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    for name, arguments in (
        ("workspace.plan.save", {"variables": ["unknown"]}),
        ("inclusion.result", {"job_id": "unknown"}),
        ("analysis.stop_job", {"job_id": "unknown"}),
        (
            "workspace.proposal.create",
            {"target": {"kind": "measurements", "measurements": ["unknown"]}},
        ),
    ):
        with pytest.raises(ValueError):
            agent.trusted_arguments(name, arguments)
    before = agent.tool_schema("inclusion.result")
    agent.ctx.results["jobs"] = {
        "tool": "inclusion.list",
        "status": "ok",
        "data": {"value": {"jobs": [{"id": "ready", "status": "succeeded"}]}},
    }
    assert agent.tool_schema("inclusion.result") == before
    assert agent.trusted_arguments("inclusion.result", {"job_id": "ready"}) == {"job_id": "ready"}
    agent.ctx.results["jobs"]["data"]["value"]["jobs"][0]["status"] = "running"
    with pytest.raises(ValueError):
        agent.trusted_arguments("inclusion.result", {"job_id": "ready"})
