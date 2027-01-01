"""Follow issued audit readers through dispatch against an isolated study."""

from uuid import uuid4

from sqlalchemy import select

from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.research import inquiry, judgment_decisions
from grammosaic.research.code import CodeRun
from grammosaic.research.judgment_state import DecideJudgment
from grammosaic.storage.workspace import CodeRunRow, InquiryRevisionRow
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401
from tests.fixtures.inquiry import seed
from tests.fixtures.saved_chart import add_csv


def save(tools, ctx, content, prior=None):
    return inquiry.save(
        tools.service,
        ctx.owner,
        ctx.research_id,
        inquiry.SaveInquiry(
            operation_id=str(uuid4()),
            content=content,
            subject_id=prior and prior["id"],
            expected_version=prior["version"] if prior else 0,
        ),
    )


def audit(tools, ctx, kind, **args):
    return call(tools, ctx, "workspace.read", part="audit", audit_kind=kind, **args).data["audit"]


def follow(tools, ctx, read):
    return call(tools, ctx, read["tool"], **read["arguments"]).data


def test_unassigned_and_withdrawn_findings_keep_own_readers(tools):
    ctx = begin(tools)
    q = save(tools, ctx, {"kind": "question", "text": "Which observations are independent?"})
    for key in ("alone", "withdrawn"):
        seed(tools.service, ctx.research_id, key, [])
    prior = None
    for kind in ("apply", "withdraw"):
        prior = judgment_decisions.save(
            tools.service,
            ctx.owner,
            ctx.research_id,
            DecideJudgment(
                operation_id=str(uuid4()),
                reason=kind + " reason",
                decision=dict(
                    kind=kind,
                    question_id=q["id"],
                    record_id="withdrawn",
                    **({"previous_id": prior.id} if prior else {}),
                ),
            ),
        )
    assert not call(tools, ctx, "workspace.read", part="inquiry").data["inquiry"].get("findings")
    page = audit(tools, ctx, "records", limit=1)
    assert page["next_offset"] == 1
    (alone,) = page["items"]
    assert alone["id"] == "alone" and not alone["question_uses"]
    assert follow(tools, ctx, alone["read"])["value"]["text"] == "alone"
    second = audit(tools, ctx, "records", offset=page["next_offset"])
    assert not second.get("next_offset")
    (old,) = second["items"]
    assert old["status"] == "history"
    (use,) = old["question_uses"]
    assert use == dict(
        question_id=q["id"], decision_id=prior.id, decision="withdraw", status="history"
    )
    assert (
        follow(tools, ctx, old["read"])["value"]["question_uses"][0]["reason"] == "withdraw reason"
    )


def test_rewrite_and_study_boundaries_apply_to_issued_addresses(tools):
    ctx = begin(tools)
    old = save(tools, ctx, {"kind": "question", "text": "Original " * 100})
    save(tools, ctx, {"kind": "question", "text": "Replacement"}, old)
    page = audit(tools, ctx, "revisions", limit=1)
    (first,) = page["items"]
    assert first["status"] == "history" and len(first["title"]) <= 160
    assert follow(tools, ctx, first["read"])["audit"]["original"] == old
    assert audit(tools, ctx, "revisions", offset=1)["items"][0]["status"] == "current"
    address = first["read"]["arguments"]
    assert tools.call(begin(tools), "workspace.read", address).status == "error"
    with tools.service.database.session() as session:
        row = session.scalar(
            select(InquiryRevisionRow).where(
                InquiryRevisionRow.subject_id == old["id"], InquiryRevisionRow.version == 1
            )
        )
        row.payload = {"withdrawn": True}
        session.commit()
    assert tools.call(ctx, "workspace.read", address).status == "error"
    assert [item["version"] for item in audit(tools, ctx, "revisions")["items"]] == [2]
    ctx.owner = "bob"
    assert tools.call(ctx, "workspace.read", {"part": "audit"}).status == "error"


def test_failed_historical_comparison_and_unattached_result(tools):
    ctx = begin(tools)
    q = save(tools, ctx, {"kind": "question", "text": "Which estimate?"})
    with tools.service.database.session() as session:
        for status in ("failed", "succeeded"):
            run = CodeRun(
                id=status,
                operation_id=str(uuid4()),
                research_id=ctx.research_id,
                title="Calculation",
                language="python",
                code="print(2)",
                status=status,
                created_at="2026-01-01T00:00:00Z",
                stderr="private log" * 500,
                stdout="2",
            )
            session.add(
                CodeRunRow(
                    id=run.id,
                    research_id=ctx.research_id,
                    operation_id=run.operation_id,
                    payload=run.model_dump(mode="json"),
                )
            )
        session.commit()
    add_csv(tools.service, run, "counts.csv", b"observations\n317\n")
    content = dict(
        kind="comparison",
        question_id=q["id"],
        name="Check",
        reason="Choice",
        target="Count",
        baseline={"label": "base"},
        alternatives=[{"label": "variant", "sources": [{"kind": "code", "id": "failed"}]}],
    )
    old = save(tools, ctx, content)
    save(tools, ctx, {**content, "alternatives": [{"label": "proposal"}]}, old)
    page = audit(tools, ctx, "revisions")
    (comparison,) = [item for item in page["items"] if item.get("run_status")]
    assert comparison["status"] == "history" and comparison["run_status"] == {"failed": "failed"}
    assert follow(tools, ctx, comparison["read"])["audit"]["original"] == old
    assert follow(tools, ctx, comparison["run_reads"]["failed"])["value"]["status"] == "failed"
    assert "code.read" in direct_readers(
        ["code.read"], {"tool": "workspace.read", "status": "ok", "data": {"audit": page}}
    )
    runs = audit(tools, ctx, "runs")
    assert "private log" not in str(runs)
    assert {item["id"] for item in runs["items"]} == {"failed", "succeeded"}
    for item in runs["items"]:
        assert not item.get("analysis_id")
        original = follow(tools, ctx, item["read"])["value"]
        assert original["status"] == item["status"]
        if item["status"] == "succeeded":
            assert item["artifact_count"] == 1
            table = call(
                tools,
                ctx,
                "code.artifact",
                run_id=item["id"],
                name=original["artifacts"][0]["name"],
                row_indices=[0],
            )
            assert table.data["value"]["selection"]["rows"] == [["317"]]
