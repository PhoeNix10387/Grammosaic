"""A completed report review gives bounded continuation information, not approval."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks import reviewers, workers
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.types import Invocation
from grammosaic.storage.workspace import ArtifactRow, ReportRow
from tests.fixtures.assistant.actions import finish_review as finish
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


def completed():
    result = {"status": "succeeded", "disposition": "answer", "worker_output": {
        "findings": ["Qualified conclusion supported."], "review_concerns": [],
        "actual_read_scope": ["Exact report and cited result overview"],
        "limitations": ["No new numerical diagnostics"],
    }}
    review = {"subject": "report", "nodes": {"report:one": "stamp"},
              "facts": {"nodes": {"report:one": {"report_id": "one"}}}}
    artifacts = {"body": {"tool": "workspace.report.read", "status": "ok",
                          "input": {"report_id": "one", "reading": "body"}}}
    return result, review, artifacts


def test_completion_preserves_exact_report_scope_and_limits():
    result, review, artifacts = completed()
    original = deepcopy((result, review, artifacts))
    completion = workers._report_review_completion(result, review, artifacts)
    assert completion["reports"] == [{"report_id": "one",
                                       "body_read_refs": ["body"]}]
    assert "actual_read_scope" not in completion
    assert "limitations" not in completion
    assert (result, review, artifacts) == original


@pytest.mark.parametrize("change", ["failed", "blocked", "waiting", "concern", "missing_output",
                                    "missing_concerns", "figures_only", "wrong_report",
                                    "read_failed", "ordinary_worker", "no_report"])
def test_incomplete_or_other_work_gets_no_completion(change):
    result, review, artifacts = completed()
    if change == "failed":
        result["status"] = "failed"
    elif change in {"blocked", "waiting"}:
        result["disposition"] = "blocked" if change == "blocked" else "wait_background"
    elif change == "concern":
        result["worker_output"]["review_concerns"] = [{"question": "Unresolved inference"}]
    elif change == "missing_output":
        result["worker_output"] = None
    elif change == "missing_concerns":
        result["worker_output"].pop("review_concerns")
    elif change == "figures_only":
        artifacts["body"]["input"]["reading"] = "figures"
    elif change == "wrong_report":
        artifacts["body"]["input"]["report_id"] = "another"
    elif change == "read_failed":
        artifacts["body"]["status"] = "error"
    elif change == "ordinary_worker":
        review = {}
    elif change == "no_report":
        review["facts"]["nodes"] = {}
    assert workers._report_review_completion(result, review, artifacts) is None


def test_worker_read_adds_completion_only_after_actual_report_body_read(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    owner = client.get("/api/auth/me").json()["id"]
    parent = runtime.store.command(owner, research["id"], "start", StartTask(
        operation_id=uuid4().hex, expected_version=research["version"], question="Review report"))
    ctx = Invocation(owner, research["id"], parent["input"], task_id=parent["id"],
                     task_generation=parent["generation"])
    with runtime.store.database.session() as session:
        session.add(ReportRow(id="one", research_id=research["id"], payload={
            "id": "one", "html": "<p>Qualified conclusion</p>", "created_at": "2026-11-15",
            "materials": {"narrative": {"title": "Report"}, "evidence": []}}))
        session.commit()
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    args = SimpleNamespace(worker_id=child["id"])
    assert "report_review_completion" not in workers.read(runtime, ctx, args)
    with runtime.store.database.session() as session:
        session.add(ArtifactRow(task_id=child["id"], ref="body", payload={
            "tool": "workspace.report.read", "status": "ok",
            "input": {"report_id": "one", "reading": "body"},
            "data": {"value": {"body": "Qualified conclusion"}}}))
        session.commit()
    read = workers.read(runtime, ctx, args)
    assert read["report_review_completion"]["reports"][0]["report_id"] == "one"
    assert read["worker_output"]["findings"] == ["The measure concerns norms."]
    assert read["evidence"][0]["result_ref"] == "body"
    assert ctx.results["body"]["data"]["value"]["body"] == "Qualified conclusion"
