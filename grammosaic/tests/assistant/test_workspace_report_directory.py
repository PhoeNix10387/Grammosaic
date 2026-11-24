from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools
from grammosaic.assistant.workflows.tool_feedback import compact, compact_workspace


def saved_directory():
    plans = []
    for index in range(8):
        plans.append(
            {
                "id": f"compiled-{index}",
                "revision": 2,
                "preparation": {"preparation_id": "frozen"},
                "specification": {"scope": {"glottocodes": [f"lang-{i}" for i in range(1000)]}},
                "workspace_plan": {
                    "id": f"workspace-{index}",
                    "version": 1,
                    "title": f"Analysis {index}",
                    "question": "Original question?",
                    "variables": [{"measurement": {"id": "X"}, "name": "Meaning"}],
                    "scope": {"excluded_family_roots": ["family"]},
                },
                "jobs": [
                    {
                        "id": f"old-run-{index}",
                        "plan_id": f"compiled-{index}",
                        "revision": 1,
                        "kind": "run",
                        "status": "succeeded",
                        "updated_at": "1",
                        "input_job_id": "frozen-input-job",
                        "input_id": "frozen-input",
                        "result_handle": f"saved-result-{index}",
                        "content_result_id": "content",
                    },
                    {
                        "id": f"new-input-{index}",
                        "revision": 2,
                        "kind": "input",
                        "status": "failed",
                        "updated_at": "2",
                        "error": "Support unavailable",
                    },
                ],
            }
        )
    return {
        "value": {},
        "reading": {"plans": []},
        "relationship_plans": plans,
        "analyses": [
            {
                "id": "analysis",
                "title": "Research analysis",
                "question": "Why?",
                "relationship_plan_ids": [p["id"] for p in plans],
            }
        ],
    }


def test_directory_keeps_every_analysis_and_exact_frozen_result_bindings():
    data = saved_directory()
    original = deepcopy(data)
    receipt = {
        "tool": "workspace.read",
        "status": "ok",
        "result_ref": "result:workspace",
        "data": data,
    }
    shown = compact(receipt)["data"]["relationship_plans"]
    assert len(shown) == 8
    for index, plan in enumerate(shown):
        assert plan["id"] == f"compiled-{index}"
        assert plan["analysis"][0]["id"] == "analysis"
        assert plan["workspace_plan"]["question"] == "Original question?"
        assert plan["workspace_plan"]["variables"][0]["name"] == "Meaning"
        assert "scope" not in plan["workspace_plan"]
        assert plan["status"] == "failed"
        assert plan["jobs"][0]["revision"] == 1
        assert plan["jobs"][0]["input_id"] == "frozen-input"
        assert plan["jobs"][0]["result_read"]["arguments"] == {"result_id": f"saved-result-{index}"}
        assert plan["read"]["specification"]["arguments"] == {
            "plan_id": f"compiled-{index}",
            "revision": 2,
        }
        exact = resolve(
            {receipt["result_ref"]: receipt}, plan["read"]["captured"]["arguments"]["result_ref"]
        )
        assert exact == original["relationship_plans"][index]
        assert "specification" not in plan
    assert data == original


def test_reuses_existing_plan_overview_only_for_matching_saved_version():
    data = saved_directory()
    overview = {"id": "workspace-0", "version": 1, "variables": [{"role": "y"}]}
    data["reading"]["plans"] = [overview]
    shown = compact_workspace(data, "result:workspace")["relationship_plans"]
    assert shown[0]["workspace_plan"] == overview
    overview["version"] = 2
    shown = compact_workspace(data, "result:workspace")["relationship_plans"]
    assert shown[0]["workspace_plan"]["version"] == 1


def test_workspace_handler_loads_saved_jobs_without_reading_results(monkeypatch):
    data = saved_directory()
    plans = data["relationship_plans"]
    jobs = [p.pop("jobs") for p in plans]
    host = WorkspaceTools()
    host.service = SimpleNamespace(
        get=Mock(return_value={"analyses": data["analyses"]}),
        relationships=SimpleNamespace(plans=Mock(return_value=plans), jobs=Mock(side_effect=jobs)),
    )
    monkeypatch.setattr(host, "_research_receipt", Mock(return_value={"value": {}, "reading": {}}))
    monkeypatch.setattr("grammosaic.app.reports.list_reports", Mock(return_value=[]))
    monkeypatch.setattr(
        "grammosaic.research.visualizations.list_visualizations", Mock(return_value=[])
    )
    ctx = SimpleNamespace(owner="owner", research_id="research")
    output = host.workspace_read(ctx, None)
    assert len(output["relationship_plans"]) == 8
    assert host.service.relationships.jobs.call_count == 8
    assert output["relationship_plans"][0]["jobs"] == jobs[0]
