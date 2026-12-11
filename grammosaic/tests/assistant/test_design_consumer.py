"""First-design consumers use host defaults and a real task-bound draft receipt."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent, TaskRequirements
from grammosaic.config import ResourceConfig
from tests.fixtures.assistant.native import native_parameters


def test_incomplete_plan_save_uses_shared_contract_and_remains_available_without_code_reads():
    from grammosaic.assistant.tools.handlers.workspace import PlanSave
    from grammosaic.research.objects import SaveWorkspacePlan

    assert set(PlanSave.model_fields) == set(SaveWorkspacePlan.model_fields) | {"plan_id"}
    for name, field in SaveWorkspacePlan.model_fields.items():
        assert PlanSave.model_fields[name].annotation == field.annotation
    ctx = Invocation("owner", "study", {"evidence": None, "view": {}, "plans": []})
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research, proposals=lambda *a: []),
        ResourceConfig(),
    )
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["workspace.plan.save"]))
    fields = native_parameters(driver, "workspace.plan.save")["properties"]
    assert {"definition", "objective", "outputs"} <= set(fields)
    assert "form" not in fields and "design" not in fields
    assert "research.save_design" not in tools.tools


def test_partial_plan_native_codes_preserve_source_keys_and_unselected_values():
    from jsonschema import Draft202012Validator

    material = {"id": "material", "measurement": {"id": "grambank:y", "sha256": "test"}}
    ctx = Invocation(
        "owner",
        "study",
        {
            "evidence": None,
            "view": {},
            "materials": [material],
            "plans": [
                {
                    "variables": [material],
                    "definition": {
                        "y_id": "grambank:y",
                        "y_codes": {"source-0": 0, "source-1": 1},
                    },
                }
            ],
        },
    )
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research, proposals=lambda *a: []),
        ResourceConfig(),
    )
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["workspace.plan.save"]))
    schema = native_parameters(driver, "workspace.plan.save")
    mapping = schema["$defs"]["PlanDefinition"]["properties"]["y_codes"]
    assert mapping["type"] == "array"
    choices = [{"code_id": "source-1", "value": 1}]
    Draft202012Validator(mapping).validate(choices)
    args = {"variables": ["material"], "definition": {"y_id": "grambank:y", "y_codes": choices}}
    actual = driver.trusted_arguments("workspace.plan.save", args)
    assert actual["definition"] == {"y_id": "grambank:y", "y_codes": {"source-1": 1}}
    assert actual["operation_id"]
    assert args["definition"]["y_codes"] == choices


def test_stop_prevents_plan_write():
    ctx = Invocation(
        "owner", "study", {"evidence": None, "view": {}}, task_id="task", task_generation=1
    )
    calls = []
    tools = ResearchTools(
        SimpleNamespace(
            evidence=None, get=lambda *a: ctx.research, save_plan=lambda *a: calls.append(a)
        ),
        ResourceConfig(),
    )
    tools.resource_versions = lambda: {}
    ctx.cancel()
    result = tools.call(ctx, "workspace.plan.save", {"operation_id": "save", "title": "Draft"})
    assert result.status == "error"
    assert not calls and not ctx.results


def test_model_selects_source_and_host_copies_original_ids():

    ctx = Invocation(
        "owner",
        "study",
        {
            "evidence": None,
            "view": {
                "analysis_input_job": "original-job",
                "analysis_input_id": "full-input",
                "analysis_content_result_id": "full-result",
                "analysis_result": "owned-result",
            },
        },
    )
    original = {
        "input_id": "full-input",
        "result_id": "full-result",
        "artifact": "result",
        "pointer": "/contrasts/11",
    }
    ctx.results["read"] = {
        "result_ref": "read",
        "tool": "analysis.result",
        "status": "ok",
        "data": {"value": {"contrasts": [{"source": original}], "ess": {"estimates": []}}},
    }
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research, proposals=lambda *a: []),
        ResourceConfig(),
    )
    driver = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["analysis.location", "analysis.result"])
    )
    schemas = {
        name: native_parameters(driver, name) for name in ("analysis.location", "analysis.result")
    }
    assert set(schemas["analysis.location"]["required"]) == {
        "evidence_ref",
        "input_job_id",
        "result_id",
    }
    assert "enum" not in schemas["analysis.location"]["properties"]["evidence_ref"]
    assert {"result_id", "reading"} <= schemas["analysis.result"]["properties"].keys()
    args = driver.trusted_arguments(
        "analysis.location",
        {
            "evidence_ref": "E1.contrast1",
            "input_job_id": "original-job",
            "result_id": "owned-result",
        },
    )
    assert args == {
        "input_job_id": "original-job",
        "location": original,
        "result_id": "owned-result",
    }
    explicit_result = {"result_id": "owned-result"}
    assert driver.trusted_arguments("analysis.result", explicit_result) == explicit_result
    with pytest.raises(ValueError):
        driver.trusted_arguments("analysis.location", {"evidence_ref": "E1"})

    # Check the actual loop dispatch, not just argument construction.
    captured = []
    tools.call = lambda invocation, name, arguments: (
        captured.append((name, arguments))
        or SimpleNamespace(
            error=None, model_dump=lambda: {"tool": name, "status": "ok", "data": None}
        )
    )
    decision = Decision.model_validate(
        {
            "step": {
                "kind": "tool",
                "name": "analysis.location",
                "arguments": {
                    "evidence_ref": "E1.contrast1",
                    "input_job_id": "original-job",
                    "result_id": "owned-result",
                },
            }
        }
    )
    driver.apply(decision)
    assert captured == [("analysis.location", args)]
    assert ctx.results["read"]["data"]["value"]["contrasts"][0]["source"] == original
    ctx.research["view"]["analysis_input_id"] = "changed-input"
    assert (
        driver.trusted_arguments(
            "analysis.location",
            {
                "evidence_ref": "E1.contrast1",
                "input_job_id": "original-job",
                "result_id": "owned-result",
            },
        )
        == args
    )


def test_stable_reference_schema_retains_host_evidence_validation():
    from jsonschema import Draft202012Validator

    ctx = Invocation("owner", "study", {"evidence": None, "view": {}})
    for i in range(3):
        ref = f"read-{i}"
        ctx.results[ref] = {
            "result_ref": ref,
            "tool": "research.context",
            "status": "ok",
            "data": {"value": {}},
        }
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research, proposals=lambda *a: []),
        ResourceConfig(),
    )
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["research.ask"]))
    schema = native_parameters(driver, "research.ask")
    validator = Draft202012Validator(schema)
    arguments = {
        "question": "Which next step?",
        "researcher_action": None,
        "rationale": "The expert must choose the intended research direction.",
        "affected_work": [],
        "visual": None,
        "evidence_refs": ["unknown"],
        "gaps": [],
        "options": [],
        "blocking": True,
        "targets": [],
    }
    assert schema["properties"]["evidence_refs"]["items"]
    validator.validate(arguments)
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.errors import NotFoundError

    def missing(*args):
        raise NotFoundError()

    tools.saved_result = missing
    with pytest.raises(ToolFailure, match="issued valid evidence"):
        tools.references(ctx, ["unknown"])
    arguments["evidence_refs"] = ["E1"]
    validator.validate(arguments)
    finish = native_parameters(driver, "finish")
    Draft202012Validator(finish).validate(
        {"disposition": "answer", "text": "Read context.", "report": None, "activity_update": None, "next_steps": []}
    )


def test_status_question_cannot_dispatch_stop_even_if_model_names_it():
    ctx = Invocation(
        "owner",
        "study",
        {"evidence": None, "view": {}},
        task_id="task",
        task_generation=1,
    )
    calls = []
    service = SimpleNamespace(
        evidence=None,
        get=lambda *a: ctx.research,
        actions=SimpleNamespace(stop=lambda *a: calls.append(a)),
    )
    tools = ResearchTools(service, ResourceConfig())
    tools.resource_versions = lambda: {}
    ctx.user_run_request = "question"
    result = tools.call(
        ctx,
        "analysis.stop_job",
        {"operation_id": "stop", "job_id": "job", "expected_generation": 1},
    )
    assert result.status == "error" and result.error.code == "invalid_input"
    assert not calls


def test_plan_schema_pairs_original_source_ids_with_definitions_for_both_roles():
    """Display numbers differing from source IDs must stay descriptive, never executable."""
    from jsonschema import Draft202012Validator

    ctx = Invocation("owner", "study", {"evidence": None, "view": {}, "plans": []})
    items = []
    for variable, codes in (
        (
            "grambank:GBTEST",
            [
                {"ID": "GBTEST-absent", "Name": "0", "Description": "Absent"},
                {"ID": "GBTEST-present", "Name": "1", "Description": "Present"},
            ],
        ),
        (
            "dplace:EATEST",
            [
                {"ID": "EATEST-local", "Name": "3", "Description": "Local residence"},
                {"ID": "EATEST-other", "Name": "7", "Description": "Other residence"},
            ],
        ),
    ):
        items.append(
            {
                "measurement": {"id": variable, "sha256": "a" * 64},
                "definition": {"value_domain": {"categories": [
                    {"code": code["ID"]} for code in codes
                ]}},
            }
        )
    ctx.results["read"] = {
        "result_ref": "read",
        "tool": "variables.read",
        "status": "ok",
        "data": {"items": items},
    }
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research, proposals=lambda *a: []),
        ResourceConfig(),
    )
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["workspace.plan.save"]))
    definitions = native_parameters(agent, "workspace.plan.save")["$defs"]
    y = definitions["PlanDefinition"]["properties"]["y_codes"]
    assert y["type"] == "array"
    assert Draft202012Validator(y).is_valid([{"code_id": "GBTEST-present", "value": 1}])
    allowed = agent.source_codes(items)["grambank:GBTEST"]
    assert agent.code_mapping([{"code_id": "GBTEST-present", "value": 1}], allowed) == {
        "GBTEST-present": 1
    }
    with pytest.raises(ValueError, match="original source code"):
        agent.code_mapping([{"code_id": "1", "value": 1}], allowed)
    with pytest.raises(ValueError, match="once"):
        agent.code_mapping([{"code_id": "GBTEST-present", "value": 1}] * 2, allowed)
    before = native_parameters(agent, "workspace.plan.save")
    ctx.results.clear()
    assert native_parameters(agent, "workspace.plan.save") == before
    allowed = agent.source_codes(items)["grambank:GBTEST"]
    with pytest.raises(ValueError, match="original source code"):
        agent.code_mapping([{"code_id": "GBTEST-present", "value": 1}], allowed)


@pytest.mark.parametrize("all_event", [True, False])
def test_plan_receipts_report_actual_method_readiness_without_rejecting_drafts(
    all_event, monkeypatch
):
    from grammosaic.app.relationships.defaults import design_defaults
    from grammosaic.assistant.tools.handlers.workspace import PlanRead, PlanSave, WorkspaceTools

    defaults = design_defaults().model_dump(mode="json")
    definition = {
        "y_id": "wals:44A",
        "society_collection_id": "EA",
        "y_codes": {f"44A-{i}": 1 for i in range(6)} if all_event else {"44A-0": 0, "44A-1": 1},
        "terms": [
            {
                "variable_id": "dplace:X",
                "kind": "nominal",
                "code_ids": ["X-a", "X-b"],
                "representation_reason": "Original source categories",
                "prior": defaults["category_prior"],
            }
        ],
        "intercept_prior": defaults["intercept_prior"],
        "parameters": defaults["parameters"],
    }
    from grammosaic.research.objects import PlanDefinition, method_readiness

    monkeypatch.setattr("grammosaic.research.analyses.analysis_for_object", lambda *args: None)
    saved = {"id": "saved-plan", "definition": definition}
    calls = []
    tools = WorkspaceTools()
    tools.service = SimpleNamespace(
        get=lambda *args: {"analyses": []},
        plan=lambda *args: saved,
        plan_reading=lambda *args: {
            "variables": [],
            "preparation": None,
            "method_readiness": method_readiness(PlanDefinition.model_validate(definition)),
        },
    )
    tools._workspace_write = lambda *args: calls.append(args) or {"value": saved}
    ctx = SimpleNamespace(owner="owner", research_id="study")
    write = tools.workspace_save_plan(
        ctx, PlanSave(operation_id="save-plan", definition=definition)
    )
    read = tools.workspace_plan(ctx, PlanRead(plan_id="plan"))
    assert calls and write == read
    assert write["value"] is saved
    readiness = write["method_readiness"]
    assert readiness["complete"] is not all_event
    assert bool(readiness["issues"]) is all_event
    if all_event:
        assert any("two original Y codes" in issue for issue in readiness["issues"])
    assert "不证明" in readiness["meaning"]
