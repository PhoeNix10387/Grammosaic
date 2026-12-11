"""Assistant adapters preserve optional saved reasons on real operation commands."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tools.handlers.materials import (
    MaterialReductionSelect,
    MaterialsTools,
    ScopeMaterials,
    TransformMaterials,
)
from grammosaic.assistant.tools.handlers.workspace import (
    PlanPrepare,
    PlanSave,
    PlanStart,
    RequirementRead,
    WorkspaceTools,
)

BASIS = {
    "reason": "Use the expert's restricted population and saved finding",
    "guidance_ids": ["requirement:expert:2"],
    "record_ids": ["finding:population"],
}


@pytest.mark.parametrize(
    "model,method,payload,service_method",
    [
        (
            ScopeMaterials,
            "material_scope",
            {"material_ids": ["saved"], "scope": {"kind": "language"}},
            "scope_materials",
        ),
        (
            TransformMaterials,
            "material_transform",
            {"input_variable_ids": ["saved"], "method": {"kind": "numeric", "function": "ln"}},
            "transform_materials",
        ),
        (
            MaterialReductionSelect,
            "material_reduction_select",
            {"calculation_id": "fit", "components": [1]},
            "select_material_reduction_components",
        ),
        (PlanSave, "workspace_save_plan", {"title": "Restricted method"}, "save_plan"),
        (
            PlanPrepare,
            "workspace_prepare_plan",
            {"plan_id": "method", "expected_version": 2},
            "prepare_plan",
        ),
        (
            PlanStart,
            "workspace_start_plan",
            {"plan_id": "method", "expected_version": 2},
            "start_plan",
        ),
    ],
)
def test_operation_basis_reaches_shared_command(
    monkeypatch, model, method, payload, service_method
):
    monkeypatch.setattr("grammosaic.assistant.tasks.autoresearch.current", lambda *_: {})
    calls = []

    class Tools(MaterialsTools, WorkspaceTools):
        def _workspace_write(self, ctx, operation, *args):
            calls.append((operation, args))
            return {"value": {"id": "method"}}

        def _plan_receipt(self, ctx, value):
            return {"value": value}

    command = model(operation_id="operation", operation_basis=BASIS, **payload)
    getattr(Tools(), method)(SimpleNamespace(), command)
    assert calls[0][0] == service_method
    saved = next(arg for arg in calls[0][1] if hasattr(arg, "operation_basis"))
    assert saved.operation_basis.model_dump() == BASIS
    assert model(operation_id="operation", **payload).operation_basis is None


def test_full_guidance_read_returns_exact_identity_and_original_author():
    guidance = {
        "id": "expert",
        "version": 2,
        "origin": {"author": "user"},
        "recorder": {"author": "assistant"},
        "source_message_event_id": 17,
        "status": "active",
        "history": [],
    }
    tools = WorkspaceTools()
    tools.service = SimpleNamespace(read_requirement=lambda *_: guidance)
    value = tools.workspace_requirement_read(
        SimpleNamespace(owner="owner", research_id="research"),
        RequirementRead(requirement_id="expert"),
    )["value"]
    assert value["record_id"] == "requirement:expert:2"
    assert value["origin"]["author"] == "user"
    assert value["recorder"]["author"] == "assistant"
    assert value["source_message_event_id"] == 17
    assert "implemented" not in value


def test_workbench_guidance_instructions_have_current_manifest():
    content = SkillRegistry().load("workbench")
    assert "source_message_event_id" in content["content"]
    assert "earlier original message from history" in content["content"]
    assert "Never invent an event ID" in content["content"]
    assert "operation_basis" in content["content"]


def test_memory_directory_keeps_attribution_and_reason_without_expanding_operation():
    from grammosaic.assistant.tasks.memory import directory

    entry = {
        "id": "operation:one:scope",
        "record_type": "reason",
        "summary": "Restricted the population",
        "targets": [{"kind": "material", "id": "saved"}],
        "origin": {"author": "user"},
        "recorder": {"author": "assistant"},
        "source_message_event_id": 17,
        "operation": {"before": ["large frozen object"]},
    }
    value = directory([entry])[0]
    assert value["summary"] == "Restricted the population"
    assert value["targets"] == entry["targets"]
    assert value["recorder"] == entry["recorder"]
    assert value["source_message_event_id"] == 17
    assert value["read"]["arguments"] == {"record_id": entry["id"]}
    assert "operation" not in value


def test_interpretation_basis_reaches_shared_service():
    from grammosaic.assistant.tools.handlers.workspace import MeasurementInterpretationRequest

    args = MeasurementInterpretationRequest(
        material_id="saved",
        measurement={"id": "source", "digest": "a" * 64},
        expected_interpretations=[],
        statement="Restricted interpretation",
        basis="Source definition",
        operation_basis=BASIS,
    )
    calls = []
    result = SimpleNamespace(
        material_id="saved", measurement_ref=args.measurement, interpretation_refs=[]
    )
    tools = WorkspaceTools()
    tools.service = SimpleNamespace(
        save_measurement_interpretation=lambda *a, **kw: calls.append((a, kw)) or result,
        assistant_state=lambda *_: {"id": "research"},
    )
    ctx = SimpleNamespace(owner="owner", research_id="research", task_id="task", task_generation=1)
    receipt = tools.measurement_interpret(ctx, args)
    assert calls[0][0][3].operation_basis.model_dump() == BASIS
    assert calls[0][1] == {"task_context": {"task_id": "task", "generation": 1}}
    assert receipt["value"]["statement"] == args.statement


def test_code_handler_preserves_optional_operation_basis(monkeypatch):
    from grammosaic.assistant.tools.handlers.code import CodeExecute, CodeTools

    received = []
    run = SimpleNamespace(id="run", status="succeeded", artifacts=[], science_choices=None, model_dump=lambda **_: {"id": "run"})
    monkeypatch.setattr(
        "grammosaic.research.code.execute", lambda *a, **kw: received.append(a[3]) or run
    )
    tools = CodeTools()
    tools.service = object()
    tools._code_analysis = lambda *_: None
    args = CodeExecute(
        title="Check population", language="python", code="pass", operation_basis=BASIS
    )
    tools.code_execute(SimpleNamespace(owner="owner", research_id="research", task_id=None), args)
    assert received[0].operation_basis.model_dump() == BASIS
    assert CodeExecute(title="Check", language="python", code="pass").operation_basis is None


@pytest.mark.parametrize("name", ["code.execute", "code.read"])
def test_code_receipt_defers_frozen_guidance_but_preserves_original(name):
    from copy import deepcopy

    from grammosaic.assistant.workflows.tool_feedback import compact

    original = {
        "result_ref": "result:code",
        "tool": name,
        "status": "ok",
        "data": {
            "value": {
                "id": "run",
                "status": "completed",
                "resolved_operation_basis": {
                    "reason": "Actual prompted work",
                    "guidance": [{"content": "Full frozen text"}],
                },
            }
        },
    }
    before = deepcopy(original)
    shown = compact(original)
    assert "resolved_operation_basis" not in shown["data"]["value"]
    assert shown["detail_reads"]["resolved_operation_basis"]["arguments"]["result_ref"] == (
        "result:code#/data/value/resolved_operation_basis"
    )
    assert original == before


def test_preparation_summary_defers_full_basis_to_original_input():
    from copy import deepcopy

    from grammosaic.assistant.workflows.tool_feedback import compact

    original = {
        "result_ref": "result:prepare",
        "tool": "workspace.plan.prepare",
        "status": "ok",
        "data": {
            "value": {
                "id": "preparation",
                "status": "queued",
                "input": {
                    "execution_input": {"materials": []},
                    "operation_basis": {
                        "reason": "Restricted population",
                        "guidance": [{"content": "Full frozen text"}],
                    },
                },
            }
        },
    }
    before = deepcopy(original)
    shown = compact(original)
    basis = shown["data"]["value"]["input"]["operation_basis"]
    assert basis["reason"] == "Restricted population"
    assert "guidance" not in basis
    assert (
        basis["read"]["arguments"]["result_ref"]
        == "result:prepare#/data/value/input/operation_basis"
    )
    assert original == before
