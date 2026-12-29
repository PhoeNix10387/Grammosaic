"""A saved delivery and current authorization carry into the same native loop."""

import pytest

from grammosaic.assistant.tools.registry import tool_catalogue
from grammosaic.assistant.workflows.runner import Decision, Report
from tests.fixtures.assistant.advice import driver
from tests.fixtures.workspace import clients as clients  # noqa: F401


def test_immediate_background_does_not_require_a_time_estimate(clients, monkeypatch):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from tests.fixtures.workspace import ManualExecutor, create

    client, _, config = clients
    rid = create(client)["id"]
    service = client.app.state.research
    queue = ManualExecutor()
    monkeypatch.setattr(service, "numerical_executor", queue)
    tools = ResearchTools(service, config)
    ctx = tools.begin(client.get("/api/auth/me").json()["id"], rid)
    receipt = tools.call(ctx, "code.execute", {
        "title": "Synthetic", "language": "python", "code": "print(1)", "background": True,
    })
    assert receipt.status == "ok", receipt.error
    run = receipt.data["value"]
    assert (run["background"], run["timeout_seconds"], run["status"]) == (True, None, "queued")
    assert len(queue.jobs) == 1


def saved_report(agent, publication):
    agent.ctx.results.clear()
    agent.ctx.results["report-receipt"] = {
        "tool": "workspace.report.generate",
        "status": "ok",
        "data": {
            "value": {
                "report_id": "report",
                "publication": publication,
                "complete": publication == "published",
            }
        },
    }


def test_saved_report_fulfils_document_request_without_duplicate_interpretation():
    agent = driver()
    agent.requirements.requested_output = "report"
    saved_report(agent, "published")
    agent.complete(Report(text="The report is ready."))
    assert agent.delivery.status == "complete"
    assert any(item.id == "report:report" for item in agent.delivery.items)
    answer = agent.apply(
        Decision.model_validate(
            {
                "step": {"kind": "answer", "text": "The report is ready."},
            }
        )
    )
    assert answer["delivery"]["status"] == "complete"


@pytest.mark.parametrize(
    "status,publication", [("ok", "draft"), ("error", "published"), ("ok", "previous")]
)
def test_report_delivery_requires_actual_publication_by_this_task(status, publication):
    agent = driver()
    agent.requirements.requested_output = "report"
    saved_report(agent, "published" if publication == "previous" else publication)
    agent.ctx.results["report-receipt"]["status"] = status
    if publication == "previous":
        agent.ctx.loaded_evidence_refs.add("report-receipt")
    with pytest.raises(ValueError, match="published"):
        agent.finish_turn(Report(text="Partial work."), disposition="deliver")


def test_authorized_delegation_opens_mandate_discovery_in_same_turn():
    agent = driver()
    agent.requirements.discoverable_tools = [
        "workspace.delegation.start",
        "workspace.report.generate",
    ]
    agent.ctx.research["delegations"] = [
        {
            "id": "delegation",
            "task_id": "another-task",
            "status": "active",
        }
    ]
    agent.refresh_delegated_tools()
    assert "workspace.delegation.materials" not in agent.requirements.discoverable_tools
    assert (
        "workspace.report.generate"
        in agent.open_tools(["workspace.report.generate"])["available_tools"]
    )
    agent.ctx.research["delegations"][0]["task_id"] = agent.ctx.task_id
    agent.refresh_delegated_tools()
    assert {"workspace.delegation.materials", "workspace.report.generate"} <= set(
        agent.requirements.discoverable_tools
    )
    assert "workspace.delegation.materials" not in agent.requirements.allowed_tools


def test_delegated_materials_rejection_explains_actual_request_prerequisite():
    agent = driver()
    agent.requirements.discoverable_tools = ["workspace.delegation.start"]
    original_allowed = list(agent.requirements.allowed_tools)
    with pytest.raises(ValueError, match="Tool outside host task scope") as error:
        agent.open_tools(["workspace.delegation.materials"])
    message = str(error.value)
    assert (
        "workspace.delegation.materials" in message
        and "active research delegation for this task" in message
    )
    assert "workspace.delegation.start only if the researcher explicitly delegated" in message
    assert "Reuse an existing mandate" in message
    assert "standalone document use workspace.report.generate" in message
    assert "Tool availability does not expand the user's request" in message
    assert agent.requirements.allowed_tools == original_allowed
    assert agent.requirements.discoverable_tools == ["workspace.delegation.start"]
    assert agent.current_delegation() is None
    description = agent.tools.tools["workspace.delegation.start"].descriptor()["description"]
    assert "standalone" in description
    assert "actual researcher explicitly" in description


def test_catalogue_separates_discovery_from_full_call_contract():
    agent = driver()
    tool = agent.tools.tools["code.execute"]
    catalogue = tool_catalogue(agent.tools.tools, {tool.name})
    assert catalogue == [{"name": tool.name, "description": tool.discovery_summary}]
    assert "workspace_snapshot" not in catalogue[0]["description"]
    assert "workspace_snapshot" in tool.descriptor()["description"]


def test_catalogue_uses_native_presence_independently_of_description():
    from dataclasses import replace

    agent = driver()
    tool = agent.tools.tools["code.execute"]
    tools = {tool.name: replace(tool, description="Full native contract")}
    opened = [{"type": "function", "name": "code__execute", "description": "Other wording"}]
    assert tool_catalogue(tools, {tool.name}, opened) == [{"name": tool.name}]
    assert tool_catalogue(tools, {tool.name}, []) == [
        {"name": tool.name, "description": tool.discovery_summary}
    ]
    opened[0].pop("description")
    assert tool_catalogue(tools, {tool.name}, opened) == [{"name": tool.name}]
    assert tool_catalogue(tools, set(), opened) == []
    opened[0]["type"] = "custom"
    assert tool_catalogue(tools, {tool.name}, opened) == [
        {"name": tool.name, "description": tool.discovery_summary}
    ]


def test_catalogue_tracks_native_availability_and_encoded_names():
    agent = driver()
    name = "code.execute"
    agent.requirements.allowed_tools = [name]
    native, _, _ = agent.native_surface()
    catalogue = tool_catalogue(agent.tools.tools, {name}, native)
    assert catalogue == [{"name": name}]
    agent.requirements.allowed_tools = []
    native, _, _ = agent.native_surface()
    assert tool_catalogue(agent.tools.tools, {name}, native) == [
        {"name": name, "description": agent.tools.tools[name].discovery_summary}
    ]


def test_all_registered_capabilities_have_authored_discovery_and_native_contracts():
    from dataclasses import replace

    agent = driver()
    tools = agent.tools.tools
    catalogue = tool_catalogue(tools, set(tools))
    assert {item["name"] for item in catalogue} == set(tools)
    assert len(catalogue) == len(tools)
    for entry in catalogue:
        tool = tools[entry["name"]]
        assert entry["description"] == tool.discovery_summary
        assert tool.discovery_summary.strip()
        assert "\n" not in tool.discovery_summary
        # Discovery can evolve without altering descriptions, schemas or permissions.
        assert (
            replace(tool, discovery_summary="Revised discovery").descriptor() == tool.descriptor()
        )
        assert (
            replace(tool, description="Revised native contract").discovery_summary
            == tool.discovery_summary
        )
    native = [{"type": "function", "name": name.replace(".", "__")} for name in tools]
    assert tool_catalogue(tools, set(tools), native) == [{"name": name} for name in tools]


def test_discovery_metadata_does_not_change_native_functions_or_permissions():
    from dataclasses import replace

    agent = driver()
    agent.requirements.allowed_tools = list(agent.tools.tools)
    allowed = list(agent.requirements.allowed_tools)
    discoverable = list(agent.requirements.discoverable_tools)
    original_native, _, _ = agent.native_surface()
    native_by_name = {item["name"]: item for item in original_native}
    for name, tool in agent.tools.tools.items():
        assert {target for target, _ in tool.next_actions} <= set(allowed)
        expected = tool.descriptor()["description"]
        assert native_by_name[name.replace(".", "__")]["description"] == expected
    agent.tools.tools = {
        name: replace(tool, discovery_summary="Different discovery summary")
        for name, tool in agent.tools.tools.items()
    }
    changed_native, _, _ = agent.native_surface()
    assert changed_native == original_native
    assert agent.requirements.allowed_tools == allowed
    assert agent.requirements.discoverable_tools == discoverable


@pytest.mark.parametrize(
    "name,distinction",
    [
        ("variables.read", "before adoption"),
        ("measurement.read", "saved material's definition"),
        ("measurement.read", "workspace.read(part='judgments')"),
        ("variables.source.search", "full source documentation"),
        ("exploration.read", "original material observations"),
        ("exploration.form", "without fitting"),
        ("exploration.diagnose", "overlapping exclusions"),
        ("exploration.sample", "joint membership"),
        ("exploration.sample", "coding notes"),
        ("code.execute", "binary, continuous and ordered"),
        ("code.artifact", "estimates and diagnostics"),
        ("code.read", "exact input provenance"),
    ],
)
def test_discovery_retains_scientific_capability_distinctions(name, distinction):
    agent = driver()
    (entry,) = tool_catalogue(agent.tools.tools, {name})
    assert distinction in entry["description"]
