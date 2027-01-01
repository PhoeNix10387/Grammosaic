"""Open analysis results remain readable in discussion and saved reports."""

# ruff: noqa: F401,F811
from pathlib import Path
from uuid import uuid4

from grammosaic.app import reports
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research.discussion_contracts import CodeReference
from grammosaic.research.report_content import ReportDraft
from tests.fixtures.workspace import clients, create


def test_code_tool_feedback_discussion_and_report_share_original_artifact(clients, monkeypatch):
    a, _, config = clients
    research = create(a)
    service = a.app.state.research
    owner = a.get("/api/auth/me").json()["id"]
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, research["id"])
    executed = tools.call(
        ctx,
        "code.execute",
        {
            "title": "Synthetic summary",
            "language": "python",
            "inputs": [{"name": "values", "value_json": "[2,4,6]"}],
            "code": """import json
from pathlib import Path
v=json.loads(Path('input.json').read_text())['values']
Path('outputs/summary.html').write_text('<h1>Mean</h1><p>'+str(sum(v)/len(v))+'</p>')
Path('outputs/values.csv').write_text('value\\n'+'\\n'.join(map(str,v)))
print(sum(v)/len(v))
""",
        },
    )
    assert executed.status == "ok", executed
    run = executed.data["value"]
    assert run["status"] == "succeeded", run
    assert run["stdout"] == "4.0\n"
    assert "inputs" not in run and "code" not in run
    ref = CodeReference(run_id=run["id"], artifact_name="summary.html")
    snapshot = freeze_reference(service, owner, research["id"], ref)
    assert snapshot["value"]["inputs"] == {"values": [2, 4, 6]}
    content = tools.call(ctx, "code.artifact", {"run_id": run["id"], "name": "summary.html"})
    assert "<p>4.0</p>" in content.data["value"]["content"]
    # Publication is committed by the ordinary tool loop before this task ends.
    from grammosaic.assistant.tasks.execution import DurableTools
    from grammosaic.assistant.tasks.memory import snapshot
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.storage.workspace import ResearchRecord

    runtime = a.app.state.assistant
    current = service.get(owner, research["id"])
    task = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id="publish-finding",
            expected_version=current["version"],
            question="Explain the synthetic summary",
        ),
    )
    runtime.store.write(task["id"], task["generation"], "started", {}, status="running")
    durable = DurableTools(runtime, task, task["generation"], lambda *args: True)
    invocation = durable.begin(owner, research["id"])
    invocation.task_id, invocation.task_generation = task["id"], task["generation"]
    evidence = durable.call(
        invocation, "code.artifact", {"run_id": run["id"], "name": "summary.html"}
    )
    args = {
        "operation_id": "synthetic-finding",
        "record_type": "finding",
        "title": "Synthetic mean",
        "summary": "The synthetic mean is 4",
        "content": "The synthetic mean is 4",
        "basis": "inference",
        "qualification": "Synthetic values only",
        "evidence_refs": [evidence.result_ref],
        "targets": [{"kind": "code", "id": run["id"], "artifact_name": "summary.html"}],
    }
    before_finding = runtime.store.get(owner, research["id"], task["id"])
    finding_time = "2026-10-24T15:00:00+00:00"
    monkeypatch.setattr("grammosaic.assistant.tasks.store.utc_now_iso", lambda: finding_time)
    published = durable.call(invocation, "research.record.save", args)
    assert published.status == "ok", published.error
    active = next(
        item for item in runtime.store.list(owner, research["id"]) if item["id"] == task["id"]
    )
    assert active["status"] == "running" and active["result"] is None
    assert active["version"] == before_finding["version"]
    assert active["updated_at"] == finding_time != before_finding["updated_at"]
    response = a.get(
        f"/api/researches/{research['id']}/code-runs/{run['id']}/findings",
        params={"artifact_name": "summary.html"},
    )
    assert response.json()[0]["claim"]["text"] == "The synthetic mean is 4"
    assert (
        a.get(
            f"/api/researches/{research['id']}/code-runs/{run['id']}/findings",
            params={"artifact_name": "values.csv"},
        ).json()
        == []
    )
    monkeypatch.setattr(
        "grammosaic.assistant.tasks.store.utc_now_iso", lambda: "2026-10-24T15:01:00+00:00"
    )
    assert not runtime.store.write(
        task["id"], task["generation"] - 1, "tool_completed", {}, artifact=published.model_dump()
    )
    rejected = durable.call(
        invocation,
        "research.record.save",
        {
            **args,
            "operation_id": "missing-file",
            "targets": [{"kind": "code", "id": run["id"], "artifact_name": "missing.csv"}],
        },
    )
    assert rejected.status == "error"
    assert runtime.store.get(owner, research["id"], task["id"])["updated_at"] == finding_time
    rejected = durable.call(
        invocation,
        "research.record.save",
        {
            **args,
            "operation_id": "missing-evidence",
            "evidence_refs": ["result:not-read"],
        },
    )
    assert rejected.status == "error"
    with service.database.session() as session:
        memory = snapshot(session, session.get(ResearchRecord, research["id"]))
        assert any(e.id == published.data["value"]["id"] for e in memory.entries)
    runtime.store.write(task["id"], task["generation"], "failed", {}, status="failed")
    assert (
        len(a.get(f"/api/researches/{research['id']}/code-runs/{run['id']}/findings").json()) == 1
    )
    durable.close()
    derived = tools.call(
        ctx,
        "code.execute",
        {
            "title": "Read prior observation",
            "language": "python",
            "input_refs": [{"name": "prior", "reference": content.result_ref + "#/data/value"}],
            "code": "import json; print(json.load(open('input.json'))['prior']['content'])",
        },
    )
    assert derived.status == "ok" and derived.data["value"]["status"] == "succeeded"
    assert "<p>4.0</p>" in derived.data["value"]["stdout"]
    inspected = tools.call(ctx, "code.read", {"run_id": derived.data["value"]["id"]})
    assert (
        inspected.data["value"]["source_refs"][0]["reference"]
        == content.result_ref + "#/data/value"
    )
    narrative = ReportDraft.model_validate(
        {
            "title": "Synthetic report",
            "blocks": [
                {
                    "kind": "paragraph",
                    "claims": [
                        {
                            "text": "The synthetic mean is 4.",
                            "basis": "inference",
                            "qualification": "Synthetic teaching data",
                            "evidence_refs": [content.result_ref],
                        }
                    ],
                },
                {"kind": "heading", "title": "Mean"},
                {
                    "kind": "paragraph",
                    "claims": [
                        {
                            "text": "Three input values.",
                            "basis": "inference",
                            "qualification": "Synthetic",
                            "evidence_refs": [content.result_ref],
                        }
                    ],
                },
                {
                    "kind": "artifact",
                    "run_id": run["id"],
                    "name": "summary.html",
                    "caption": "Original computed summary",
                },
                {
                    "kind": "artifact",
                    "run_id": run["id"],
                    "name": "values.csv",
                    "caption": "Original values",
                },
            ],
        }
    )
    saved = reports.generate_report(
        service, owner, research["id"], narrative=narrative
    )
    assert len(saved.materials.code_artifacts) == 2
    for artifact in saved.materials.code_artifacts:
        execution = artifact["execution"]
        assert "inputs" not in execution
        reference = execution["inputs_reference"]
        assert reference["run_id"] == run["id"] and reference["field"] == "inputs"
        original_run = a.get(reference["url"])
        assert original_run.status_code == 200
        assert original_run.json()["inputs"] == {"values": [2, 4, 6]}
        assert execution["code"] == original_run.json()["code"]
        assert execution["source_refs"] == original_run.json()["source_refs"]
    assert 'sandbox=""' in saved.html and "&lt;p&gt;4.0&lt;/p&gt;" in saved.html
    original = saved.html
    # Reading the report is independent of later file loss or rewriting.
    path = (
        config.runtime_root
        / "code-runs"
        / run["research_id"]
        / run["id"]
        / "work/outputs/summary.html"
    )
    path.write_text("changed local file")
    assert reports.read_report(service, owner, research["id"], saved.id).html == original
