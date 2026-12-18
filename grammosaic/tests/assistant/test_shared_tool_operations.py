"""Native strict schemas and shared saved-object operations on synthetic research data."""
# ruff: noqa: F401,F811

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.workspace import clients, create, op, seed_trial


@pytest.fixture
def synthetic_tools(clients, code_foundation):
    client, _, config = clients
    assets, catalog = code_foundation
    research = create(client)
    service = client.app.state.research
    service.evidence = catalog
    owner = client.get("/api/auth/me").json()["id"]
    materials = service.add_variables(
        owner, research["id"], [{key: catalog.cards["dplace:X1"][key] for key in ("id", "sha256")}]
    )["materials"]
    trial = seed_trial(
        client,
        research["id"],
        variables=[
            {
                **{key: materials[0][key] for key in ("measurement", "name", "scope")},
                "id": "draft:unrelated",
                "source_material_id": materials[0]["id"],
            }
        ],
        focus={"variable_ids": ["draft:unrelated"]},
    )
    store = TaskStore(service, config)
    row = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=service.get(owner, research["id"])["version"],
                question="Synthetic direct material and chart checks",
            )
        ),
    )
    store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, research["id"])
    ctx.task_id, ctx.task_generation = row["id"], row["generation"]
    yield tools, ctx, materials[0], trial
    tools.close()


def checked(tools, ctx, tool_name, **arguments):
    observed = tools.call(ctx, tool_name, arguments)
    assert observed.status == "ok", observed.error
    return observed.data


def test_native_strict_surface_exposes_shared_operations_and_saved_science(synthetic_tools):
    tools, ctx, _, _ = synthetic_tools
    names = [
        "materials.transform",
        "materials.scope",
        "materials.reduction.select",
        "chart.save",
        "code.execute",
        "research.record.save",
        "code.artifact",
    ]
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=names))
    functions, _, dispatch = driver.native_surface()
    native = {function["name"]: function for function in functions}
    for name in names:
        function = native[name.replace(".", "__")]
        assert function["strict"] is True
        assert function["parameters"]["additionalProperties"] is False
        assert dispatch[function["name"]] == {"kind": "tool", "name": name}
    record = native["research__record__save"]["parameters"]["properties"]
    assert set(record["basis"]["enum"]) == {"source", "program_fact", "inference", "unknown"}
    assert "supersedes" in record["action"]["description"]
    code = native["code__execute"]["parameters"]
    assert "/work/outputs/" in code["properties"]["code"]["description"]
    assert code["properties"]["background"]["type"] == "boolean"
    encoded = json.dumps(code)
    assert '"const": "run_input"' in encoded and '"const": "artifact"' in encoded
    assert code["properties"]["timeout_seconds"]["maximum"] == 3600
    assert {"run_id", "result_keys"} <= native["code__artifact"]["parameters"]["properties"].keys()


def test_direct_material_to_method_free_code_and_chart_preserves_current_trial(synthetic_tools):
    tools, ctx, original, trial = synthetic_tools
    scoped = checked(
        tools,
        ctx,
        "materials.scope",
        **op(
            material_ids=[original["id"]],
            scope={"kind": "society", "society_areas": ["A"]},
            save_as_new=True,
        ),
    )["value"]["materials"][0]
    transformed = checked(
        tools,
        ctx,
        "materials.transform",
        **op(input_variable_ids=[scoped["id"]], method={"kind": "numeric", "function": "ln"}),
    )["value"]
    material = transformed["material"]
    assert material["id"] != scoped["id"] != original["id"]
    assert material["scope"] == scoped["scope"]
    assert transformed["product"]["fixed_parameters"]
    run = checked(
        tools,
        ctx,
        "code.execute",
        title="Synthetic shared material read",
        language="python",
        files=[{"kind": "materials", "name": "derived.json", "material_ids": [material["id"]]}],
        code="""import json
from pathlib import Path
f=json.loads(Path('files.json').read_text())[0]
data=json.loads(Path(f['path']).read_text())
assert data['observations']
assert data['variables'][0]['measurement']['id'].startswith('derived:')
Path('outputs/values.csv').write_text('category,value\\noriginal,1\\nderived,2\\n')
""",
    )["value"]
    assert run["status"] == "succeeded", run
    chart = checked(
        tools,
        ctx,
        "chart.save",
        run_id=run["id"],
        operation_id=uuid4().hex,
        title="Synthetic native chart",
        chart={
            "kind": "bar",
            "source": {"artifact_name": "values.csv"},
            "x": "category",
            "y": "value",
            "category_order": ["derived", "original"],
            "category_labels": [{"value": "derived", "label": "Derived material"}],
        },
    )["value"]
    artifact = chart["artifact"]["name"]
    assert chart["record_target"] == {"kind": "code", "id": run["id"], "artifact_name": artifact}
    reader = chart["read"]
    observed = tools.call(ctx, reader["tool"], reader["arguments"])
    assert observed.status == "ok", observed.error
    assert TaskStore(tools.service, tools.config).write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {"tool": observed.tool, "status": observed.status, "result_ref": observed.result_ref},
        artifact=observed.model_dump(mode="json"),
    )
    read = observed.data
    view = json.loads(read["value"]["content"])
    assert view["chart"]["category_order"] == ["derived", "original"]
    assert view["chart"]["category_labels"] == {"derived": "Derived material"}
    assert view["chart"]["source"]["artifact_name"] == "values.csv"
    saved = checked(
        tools,
        ctx,
        "research.record.save",
        operation_id=uuid4().hex,
        record_type="finding",
        title="Synthetic category comparison",
        summary="Derived is higher than original in the test table.",
        content="The two categories have values 2 and 1, respectively.",
        basis="inference",
        targets=[chart["record_target"]],
        evidence_refs=[observed.result_ref],
    )
    assert saved["value"]["targets"][0] == chart["record_target"]
    assert tools.service.get(ctx.owner, ctx.research_id)["trial"] == trial
