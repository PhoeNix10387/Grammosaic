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
    directory = compact(receipt)["data"]
    shown = directory["relationship_plans"]
    assert len(shown) == 8
    for index, plan in enumerate(shown):
        assert plan["id"] == f"compiled-{index}"
        assert plan["analysis"][0]["id"] == "analysis"
        assert plan["workspace_plan"]["question"] == "Original question?"
        assert plan["workspace_plan"]["variables"][0]["name"] == "Meaning"
        assert "scope" not in plan["workspace_plan"]
        assert plan["status"] == "failed"
        assert plan["jobs"][0]["revision"] == 1
        result = directory["saved_results"][index]
        assert (result["plan_id"], result["revision"], result["run_id"]) == (
            plan["id"], 1, plan["jobs"][0]["id"]
        )
        assert result["input_id"] == "frozen-input" and "title" not in result
        assert result["read"]["arguments"] == {"result_id": f"saved-result-{index}", "reading": "findings"}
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


def test_directory_labels_results_at_their_revision_and_lists_each_analysis_once():
    data = saved_directory()
    plan = data["relationship_plans"][0]
    plan["jobs"][0]["revision"] = plan["revision"]
    data["reading"]["analyses"] = deepcopy(data["analyses"])
    receipt = {"tool": "workspace.read", "status": "ok", "result_ref": "R", "data": data}
    shown = compact(receipt)["data"]
    assert shown["saved_results"][0]["title"] == plan["workspace_plan"]["title"]
    assert shown["analyses"] == data["analyses"] and "analyses" not in shown["value"]
    assert "analyses" in data["reading"]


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
    jobs = [p["jobs"] for p in plans]
    host = WorkspaceTools()
    host.service = SimpleNamespace(
        assistant_state=Mock(return_value={"analyses": data["analyses"]}),
        relationships=SimpleNamespace(plans=Mock(return_value=plans)),
    )
    monkeypatch.setattr(host, "_research_receipt", Mock(return_value={"value": {}, "reading": {}}))
    monkeypatch.setattr("grammosaic.app.reports.list_reports", Mock(return_value=[]))
    monkeypatch.setattr(
        "grammosaic.research.visualizations.list_visualizations", Mock(return_value=[])
    )
    ctx = SimpleNamespace(owner="owner", research_id="research")
    output = host.workspace_read(ctx, None)
    assert len(output["relationship_plans"]) == 8
    host.service.relationships.plans.assert_called_once_with("owner", "research", include_jobs=True)
    assert output["relationship_plans"][0]["jobs"] == jobs[0]
