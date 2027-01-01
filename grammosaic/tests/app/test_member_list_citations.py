"""Reapplying a selection must not retarget earlier citations to a chart."""

from grammosaic.research import member_lists
from grammosaic.research.code_views import ViewSource, read_member_records, save_chart
from grammosaic.research.inquiry import QuestionReading
from grammosaic.research.objects import CodeReference, RecordTarget
from grammosaic.research.report_evidence import cited_passages
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.inquiry import comparison_analysis, ok, question_with_tables, save
from tests.fixtures.saved_chart import add_csv, command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def _cite(client, service, root, source):
    analysis = comparison_analysis(client, root, source.run_id)
    table = source.model_dump(mode="json", exclude={"kind"})
    q = save(client, root, question_with_tables(analysis, ("原选区", "support", table)))
    tools, ctx, store = writing_task(client, service.config, ok(client.get(root)))
    try:
        receipt = tools.call(
            ctx,
            "workspace.read",
            {
                "part": "evidence",
                "target": source.target().model_dump(mode="json"),
            },
        )
        assert receipt.status == "ok", receipt.error
        ref = receipt.result_ref
        report = draft(ref)
        report["blocks"][0]["claims"][0]["text"] = "原图中选中了两条记录。"
        result = tools.call(ctx, "workspace.report.generate", {"report": report})
        assert result.status == "ok", result.error
        assert store.write(
            ctx.task_id,
            ctx.task_generation,
            "result",
            {
                "text": report["blocks"][0]["claims"][0]["text"],
                "claims": [report["blocks"][0]["claims"][0]],
            },
            status="succeeded",
            issued={ref: receipt.model_dump(mode="json")},
        )
        return q["id"], ctx.task_id, ref, result.data["value"]["report_id"]
    finally:
        tools.close()


def test_reapply_preserves_reply_question_and_report_members(saved_csv, monkeypatch):
    client, service, owner, rid, run, _ = saved_csv
    scope = service, owner, rid
    root = "/api/researches/" + rid
    add_csv(service, run, "members.csv", b"id\ntest:a\ntest:b\ntest:c\n")
    chart = command()
    chart.selections[0].sources.append(
        ViewSource(
            artifact_name="members.csv",
            row_indices=[0, 1, 2],
            sample_members=True,
            member_role="denominator",
            member_unit="language",
            language_key_column="id",
        )
    )
    saved = save_chart(*scope, run.id, chart)
    source = CodeReference(
        run_id=run.id,
        artifact_name=saved.name,
        selection_ids=["row-0"],
        member_focus=dict(
            run_id=run.id,
            artifact_name="members.csv",
            role="records",
            row_indices=[0, 2],
            reference_rows=[0, 1, 2],
        ),
    )

    # Stub the sample reader only. test_member_lists covers reapplying rules to real WALS rows.
    snapshots = {"before": ["test:a", "test:c"], "after": ["test:c"]}

    def diagnose(service, owner, study, query, *, mount):
        return {
            "rows": [
                dict(
                    label=key,
                    society_key=None,
                    causes=[],
                    original={"materials": {"x": {"object_keys": [key]}}},
                )
                for key in snapshots[query.sample_ref]
            ]
        }

    monkeypatch.setattr(member_lists, "diagnose_sample", diagnose)
    monkeypatch.setattr(
        member_lists,
        "materialize",
        lambda *a, **kw: {"columns": {"x": {"measurement_id": "test:x", "unit": "language"}}},
    )
    original = member_lists.keep(
        *scope,
        member_lists.KeepMemberList(
            title="原选区",
            source=source,
            rule=dict(sample_ref="before", audit=dict(base="joint")),
        ),
    )
    question, task, ref, report = _cite(client, service, root, source)
    revised = member_lists.reapply(
        *scope,
        member_lists.ReapplyMemberList(
            ref=original.summary.ref,
            sample_ref="after",
        ),
    )
    assert revised.removed == [original.members[0]]
    assert revised.members == original.members[1:]
    with service.database.session() as session:
        (reply,) = session.get(TaskRow, task).payload["citation_locations"][ref]
        ((_, _, _, _, [passage]),) = cited_passages(session, rid, report)
    reading = QuestionReading(kind="question_use", question_id=question, version=1, use_index=0)
    saved_source = member_lists.read_list(*scope, original.summary.ref).source
    assert saved_source == source
    assert (
        RecordTarget.model_validate(reply) == reading.target(*scope) == passage == source.target()
    )
    rows = read_member_records(*scope, saved_source)
    assert [r.language_key for r in rows] == snapshots["before"]
