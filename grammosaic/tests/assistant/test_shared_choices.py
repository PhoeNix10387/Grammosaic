"""Assistant choices call shared writes and distinguish current state from frozen context."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.context import research_content
from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools
from tests.fixtures.assistant.native import native_parameters


class Tools(WorkspaceTools):
    def references(self, ctx, refs):
        pass

    def __init__(self, service):
        self.service = service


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
    }
    projection = research_content(state)
    assert projection["requirements"] == [
        {**state["requirements"][0], "record_id": "requirement:r:1"}
    ]
    assert projection["exclusions"] == state["exclusions"]
    assert "plans" not in projection


def test_native_choice_targets_shared_pending_proposals_from_earlier_turns():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.allowed_tools = ["research.ask"]
    proposals = [{"id": "prior-proposal", "status": "pending", "kind": "measurements"}]
    agent.tools.service = SimpleNamespace(proposals=lambda *args: proposals)
    schema = native_parameters(agent, "research.ask")
    options = schema["$defs"]["ResearchChoiceOption"]["anyOf"]
    adoption = next(o for o in options if o["properties"]["action"]["const"] == "adopt_proposal")
    assert "enum" not in adoption["properties"]["target"]["properties"]["proposal_id"]
    proposals[0]["status"] = "adopted"
    assert native_parameters(agent, "research.ask") == schema


def test_measurement_proposal_uses_shared_command_and_original_generation():
    from grammosaic.research.choices import ProposeMeasurements

    calls = []
    service = SimpleNamespace(
        assistant_state=lambda *args: {},
        propose_measurements=lambda *a, **kw: calls.append((a, kw)) or {"id": "m"},
    )
    ctx = SimpleNamespace(owner="owner", research_id="research", task_id="task", task_generation=2)
    command = ProposeMeasurements(
        operation_id="measurement-proposal",
        measurements=[{"id": "grambank:Y", "sha256": "source"}],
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


def test_stable_native_identity_fields_preserve_exact_definition():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    name = "workspace.proposal.create"
    with pytest.raises(ValueError, match="measurement IDs"):
        agent.trusted_arguments(name, {"measurements": ["unknown"]})
    before = agent.tool_schema(name)
    saved = {"id": "grambank:Y", "sha256": "original"}
    agent.ctx.results["read"] = {
        "tool": "variables.read",
        "status": "ok",
        "data": {"items": [{"measurement": saved}]},
    }
    assert agent.tool_schema(name) == before
    original = agent.trusted_arguments(name, {"measurements": ["grambank:Y"]})
    assert original["measurements"] == [saved]
    with pytest.raises(ValueError):
        agent.trusted_arguments(name, {"measurements": [dict(saved, sha256="replaced")]})
