"""Current code evidence follows saved replacement identities; old bytes remain readable."""

import hashlib

import pytest

from grammosaic.app.report_narrative import report_evidence
from grammosaic.app.reports import generate_report, publish_saved_report, read_report
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers.code import CodeRunRead, CodeTableRead
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import InvalidInputError
from grammosaic.research.code import CodeArtifact, CodeRun
from grammosaic.research.report_content import ReportContentError, ReportDraft
from grammosaic.storage.workspace import CodeRunRow, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_archived_diagnostics_keep_original_content_and_point_to_adopted_report_evidence(clients):
    client, other, config = clients
    research_id = create(client)["id"]
    foreign_id = create(other)["id"]
    state = client.app.state
    service = state.assistant.store.service
    tools = ResearchTools(service, config)
    ctx = tools.begin("user_a", research_id)
    ctx.task_id, ctx.task_generation = "author", 1
    name = "diagnostics.json"
    archived_body, adopted_body = '{"difference": -0.38}', '{"difference": -0.22}'
    with service.database.session() as session:
        for run_id, body, study in (
            ("archive", archived_body, research_id),
            ("adopted", adopted_body, research_id),
            ("foreign", adopted_body, foreign_id),
        ):
            root = config.runtime_root / "code-runs" / study / run_id / "work/outputs"
            root.mkdir(parents=True)
            (root / name).write_text(body)
            outputs = [
                CodeArtifact(
                    name=name,
                    url=f"/api/researches/{study}/code-runs/{run_id}/files/{name}",
                    media_type="application/json",
                    size=len(body),
                    sha256=hashlib.sha256(body.encode()).hexdigest(),
                )
            ]
            run = CodeRun(
                id=run_id,
                research_id=study,
                operation_id="code-" + run_id,
                created_at="2026-11-19T00:00:00Z",
                title="Saved diagnostics",
                language="python",
                code="print('stored artifact')",
                status="succeeded",
                artifacts=outputs,
            )
            from tests.fixtures.saved_chart import record_invocation

            record_invocation(service, run)
            session.add(
                CodeRunRow(
                    id=run.id,
                    research_id=study,
                    operation_id=run.operation_id,
                    payload=run.model_dump(mode="json"),
                )
            )
        session.add(
            TaskRow(
                id=ctx.task_id,
                research_id=research_id,
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={},
            )
        )
        session.commit()

    document = dict(
        title="Diagnostics",
        blocks=[
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "Read the saved estimate.",
                        "basis": "program_fact",
                        "evidence_refs": [],
                        "qualification": "",
                    }
                ],
            },
            {"kind": "heading", "title": "Diagnostics"},
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "The archived estimate.",
                        "basis": "program_fact",
                        "evidence_refs": [],
                        "qualification": "",
                    }
                ],
            },
            {"kind": "artifact", "run_id": "archive", "name": name},
        ],
    )
    task_context = {"task_id": ctx.task_id, "generation": ctx.task_generation}
    historical = generate_report(
        service,
        ctx.owner,
        research_id,
        narrative=ReportDraft.model_validate(document),
        task_context=task_context,
    )

    def replace(original, replacement, operation, *, session=ctx, fields=None, host=tools):
        return host.call(
            session,
            "code.artifact.replace",
            {
                "operation_id": "replace-" + operation,
                "original": {"run_id": original, "name": name},
                **({"json_fields": fields} if fields else {}),
                "replacement": {
                    "run_id": replacement,
                    "name": name,
                    "reason": "Map predictors to observations",
                },
            },
        )

    unbound = tools.begin(ctx.owner, research_id)
    assert (
        replace("archive", "adopted", "unbound", session=unbound).error.code
        == "invalid_authorization"
    )
    delivery = DurableTools(
        state.assistant, {"id": ctx.task_id, "background_delivery": True}, 1, lambda *_: None
    )
    try:
        with pytest.raises(ToolFailure) as error:
            replace("archive", "adopted", "delivery", host=delivery)
        assert error.value.code == "invalid_authorization"
    finally:
        delivery.close()
    assert replace("archive", "foreign", "foreign").error.code == "not_found"
    assert replace("archive", "archive", "self").error.code == "conflict"
    saved = replace("archive", "adopted", "diagnostics")
    assert saved.status == "ok", saved.error
    assert replace("archive", "adopted", "diagnostics").data == saved.data
    selected = replace("archive", "adopted", "readvalues", fields=["difference", "replications"])
    assert selected.status == "ok", selected.error
    verified = selected.data["value"]["adopted_values"]
    assert verified["run_id"] == "adopted" and verified["fields"] == {"difference": -0.22}
    assert verified["missing_fields"] == ["replications"]
    assert replace("adopted", "archive", "cycle").error.code == "conflict"

    directory = {item["id"]: item for item in tools.call(ctx, "code.list", {}).data["items"]}
    adopted = {"tool": "code.artifact", "arguments": {"run_id": "adopted", "name": name}}
    assert directory["archive"]["artifacts"][0]["adopted_read"] == adopted
    assert "superseded_by" not in directory["adopted"]["artifacts"][0]
    archive = tools.code_read(ctx, CodeRunRead(run_id="archive"))["value"]
    assert archive["artifacts"][0]["adopted_read"] == adopted
    old = tools.code_artifact_read(ctx, CodeTableRead(run_id="archive", name=name))
    new = tools.code_artifact_read(ctx, CodeTableRead(run_id="adopted", name=name))
    assert old["value"]["content"] == archived_body and old["value"]["adopted_read"] == adopted
    assert new["value"]["content"] == adopted_body
    path = f"/api/researches/{research_id}/code-runs/archive/files/{name}"
    assert client.get(path).text == archived_body
    assert read_report(service, ctx.owner, research_id, historical.id).html == historical.html
    with pytest.raises(InvalidInputError, match=f"run_id=adopted、name={name}"):
        publish_saved_report(
            service, ctx.owner, research_id, historical.id, task_context=task_context
        )
    draft = ReportDraft.model_validate(document)
    with pytest.raises(ReportContentError, match=f"run_id=adopted、name={name}"):
        generate_report(service, ctx.owner, research_id, narrative=draft)
    draft.blocks[3].run_id = "adopted"
    evidence = report_evidence("result:archive", {"tool": "code.artifact", "data": old}, None)
    draft.blocks[0].claims[0].evidence_refs = [evidence.reference]
    with pytest.raises(ReportContentError, match="run_id=adopted"):
        generate_report(
            service,
            ctx.owner,
            research_id,
            narrative=draft,
            evidence=[evidence],
        )
    evidence = report_evidence("result:adopted", {"tool": "code.artifact", "data": new}, None)
    draft.blocks[0].claims[0].evidence_refs = [evidence.reference]
    report = generate_report(
        service, ctx.owner, research_id, narrative=draft, evidence=[evidence]
    )
    assert [item["run_id"] for item in report.materials.code_artifacts] == ["adopted"]
