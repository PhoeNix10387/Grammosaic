"""Assistant tools share scoped material publication and draft ID contracts."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tasks.actions import saved_plan_results
from grammosaic.assistant.tasks.context import research_content
from grammosaic.assistant.tools.handlers.materials import MaterialsTools, ScopeMaterials
from grammosaic.assistant.tools.handlers.workspace import ExplorationRead, WorkspaceTools
from grammosaic.assistant.workflows.runner import ResearchAgent


class _MaterialWorkspaceTools(MaterialsTools, WorkspaceTools):
    pass


def test_publication_calls_shared_service_and_is_not_plan_save():
    calls = []
    research = {"id": "research", "bag": [], "materials": [], "plans": [], "trial": None}

    class Tools(_MaterialWorkspaceTools):
        service = SimpleNamespace(
            scope_materials=lambda *args, **kwargs: calls.append((args, kwargs)) or {"materials": []},
            assistant_state=lambda *_: research,
        )

    ctx = SimpleNamespace(owner="owner", research_id="research", task_id="task", task_generation=2)
    command = ScopeMaterials(
        operation_id="publish-operation", material_ids=["saved"], scope={"kind": "language"}
    )
    receipt = Tools().material_scope(ctx, command)
    assert calls[0][0] == ("owner", "research", command)
    assert calls[0][1] == {"task_context": {"task_id": "task", "generation": 2}}
    result = {"status": "ok", "tool": "materials.scope", "data": receipt}
    assert saved_plan_results(SimpleNamespace(results={"publish": result})) == []
    assert research_content(research)["materials"] == []


def test_exploration_tool_accepts_item_ids_and_rejects_scope():
    assert ExplorationRead(query={"variables": ["draft-a"]}).query.variables == ["draft-a"]
    assert ExplorationRead(query={
        "variables": ["draft-a"], "society_collection_id": "dplace-dataset-ea",
    }).query.society_collection_id == "dplace-dataset-ea"
    with pytest.raises(ValidationError):
        ExplorationRead(query={"variables": ["draft-a"], "family_roots": ["root"]})


def test_measurement_and_material_references_keep_distinct_identities():
    measurement = {"id": "grambank:GB001", "sha256": "hash"}
    material = {
        "id": "material:one",
        "measurement": measurement,
        "name": "Narrow",
        "scope": {"kind": "language"},
    }
    loop = object.__new__(ResearchAgent)
    loop.ctx = SimpleNamespace(
        research={"bag": [material["id"]], "materials": [material], "plans": [], "products": []},
        results={},
    )
    assert loop.measurement_references() == {measurement["id"]: measurement}
    assert loop.material_references() == {material["id"]: material}


def test_material_publication_requires_durable_task():
    from grammosaic.assistant.tools.types import ToolFailure

    ctx = SimpleNamespace(owner="owner", research_id="research", task_id=None, task_generation=None)
    command = ScopeMaterials(
        operation_id="publish-operation", material_ids=["saved"], scope={"kind": "language"}
    )
    with pytest.raises(ToolFailure):
        _MaterialWorkspaceTools().material_scope(ctx, command)


def test_reference_consumer_delivers_sent_trial_and_selected_records():
    from copy import deepcopy

    from grammosaic.assistant.tasks.actions import read_discussion
    from grammosaic.assistant.tools.types import Invocation
    from grammosaic.assistant.workflows.tool_feedback import compact

    from grammosaic.app.research.discussion_contracts import TrialReference
    from tests.fixtures.workspace import trial_item

    request = TrialReference(
        draft={
            "variables": [trial_item({"id": "grambank:Y", "sha256": "sent-y"})],
            "focus": {"variable_ids": ["draft:grambank:Y"]},
        }
    ).model_dump(mode="json")
    references = [
        {
            "kind": "trial",
            "request": request,
            "value": deepcopy(request["draft"]),
            "materials": [{"id": "original", "name": "Sent name"}],
            "read_query": {"variables": ["original"]},
        },
        {
            "kind": "exploration",
            "request": {
                "kind": "exploration",
                "query": {"variables": ["original"]},
                "object_keys": ["selected"],
                "reading": {"view": "table", "variable_id": None},
            },
            "observations": [{"object_key": "selected", "value": "sent actual value"}],
            "read_query": {"variables": ["original"]},
        },
    ]
    sent = deepcopy(references)
    ctx = Invocation(
        "owner",
        "research",
        {"evidence": None, "trial": {"id": "other", "version": 9}},
        references=references,
    )
    reads = read_discussion(None, ctx)
    assert [compact(result)["data"]["value"] for result in reads] == sent
    assert [result["data"]["value"] for result in ctx.results.values()] == sent


def test_material_tools_forward_distinct_operations_without_inference():
    from grammosaic.assistant.tools.handlers.workspace import (
        BagAdd,
        BagRemove,
        ExcludeResearchObject,
        ExclusionRestore,
        MaterialRename,
    )

    calls = []
    measurement = {"id": "dplace:X", "sha256": "measurement-version"}
    ctx = SimpleNamespace(
        research={"materials": [{"id": "material", "name": "Scoped measure", "measurement": measurement}]},
    )

    class Tools(MaterialsTools, WorkspaceTools):
        def _workspace_write(self, ctx, method, *args, **kwargs):
            calls.append((method, args, kwargs))
            if method == "add_variables":
                kwargs["adopted_ids"].append("material")
            return {"value": {"id": "research"}}

        def _research_receipt(self, ctx, value):
            return {"value": value}

    tools = Tools()
    added = tools.bag_add(ctx, BagAdd(material_ids=["material"]))
    tools.bag_remove(None, BagRemove(material_id="material"))
    exclusion = ExcludeResearchObject(
        operation_id="exclude-object", kind="measurement", id="dplace:X", reason="scientific reason"
    )
    tools.material_exclude(None, exclusion)
    tools.material_rename(
        None, MaterialRename(operation_id="rename-object", material_id="material", name="New name")
    )
    tools.exclusion_restore(
        None, ExclusionRestore(operation_id="restore-object", kind="material", id="material")
    )
    assert calls[0] == (
        "add_variables",
        ([],),
        {"restore_excluded": False, "material_ids": ["material"], "adopted_ids": ["material"]},
    )
    assert added["value"]["adopted_materials"] == [{
        "name": "Scoped measure",
        "measurement": measurement,
        "reference": {"kind": "material", "material_id": "material"},
        "record_target": {"kind": "material", "id": "material"},
        "activity_source": {"kind": "material", "id": "material"},
    }]
    assert calls[1] == ("remove_variable", ("material",), {})
    assert calls[2] == ("exclude_object", (exclusion,), {})
    assert calls[3][0:2] == ("rename_material", ("material", calls[3][1][1]))
    assert calls[3][1][1].name == "New name"
    assert calls[4][0:2] == ("restore_exclusion", ("material", "material", calls[4][1][2]))
