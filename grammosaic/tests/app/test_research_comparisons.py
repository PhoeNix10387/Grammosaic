"""Compare existing and pending work without changing the analyst's answer or its scope."""

from grammosaic.research.discussion import discussion_frame
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import CodeRunRow, MemoryRow, ResearchRecord, TaskRow
from tests.fixtures.inquiry import answers, ok, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def proposed(q):
    return dict(
        kind="comparison",
        name="分组后差异是否仍在？",
        question_id=q["id"],
        reason="区分组内差异和语言较多的群体对总数的影响。",
        target="原样本中逐语言计算的阳性比例差",
        baseline=dict(label="原始样本"),
        alternatives=[
            dict(label="只保留有对照的组", changes={"membership": "同时有两类记录"}),
            dict(
                label="组等权",
                different_target="各组内比例差的等权平均",
                changes={"weights": "各组等权"},
            ),
        ],
    )


def test_comparison_revisions_link_attempts_and_keep_the_question_they_checked(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    work = ok(client.post(root + "/analyses", json=op(title="核对", code_run_ids=[run.id])))
    q = save(client, root, {"kind": "question", "text": "两类是否有差异？"})
    plan = proposed(q)
    original = save(client, root, plan)
    assert original["compared_question_version"] == 1
    assert "comparison_runs" not in ok(client.get(root + "/history/work"))["inquiry"]
    save(client, root, {"kind": "question", "text": "只看同一语系时还有差异吗？"}, q)
    attempt = dict(
        id="failed",
        status="failed",
        title="组内核对",
        created_at=run.created_at,
        resolved_files=[
            dict(
                name=name,
                kind="common_sample",
                provenance={"sample_ref": "same-sample", "weighting": "members"},
            )
            for name in ("first", "second")
        ],
    )
    with service.database.session() as s:
        s.add(CodeRunRow(id="failed", research_id=study, operation_id="attempt", payload=attempt))
        s.commit()
    source = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[1])
    seed(service, study, "answer", [source])
    plan["record_id"] = "answer"
    plan["baseline"]["sources"] = [dict(kind="analysis", id=work["id"]), source]
    plan["alternatives"][0]["sources"] = [dict(kind="code", id="failed")]
    revised = save(client, root, plan, original)
    assert revised["compared_question_version"] == 1
    assert answers(client, root, q["id"]) == {}
    overview = ok(client.get(root + "/history/work"))["inquiry"]
    assert overview["items"][-1] == revised
    runs = {r["id"]: r for r in overview["comparison_runs"]}
    assert runs[run.id]["analysis_id"] == work["id"]
    assert runs["failed"]["sample_refs"] == ["same-sample"]
    assert runs["failed"]["status"] == "failed"
    with service.database.session() as session:
        frame = discussion_frame(session, session.get(ResearchRecord, study), None, [])
        [comparison] = frame["comparisons"]
        assert comparison == dict(
            id=original["id"], version=2, name=plan["name"], question_version=1,
            record_id="answer",
            read=dict(tool="workspace.read", arguments=dict(
                part="audit", audit_kind="revisions",
                audit_revision=dict(subject_id=original["id"], version=2),
            )),
            run_status={run.id: "succeeded", "failed": "failed"},
            run_reads={
                key: dict(tool="code.read", arguments=dict(run_id=key))
                for key in (run.id, "failed")
            },
        )

    def trace(version):
        return read_trace(
            service, owner, study, RecordTarget(kind="inquiry", id=original["id"], version=version)
        )

    assert len(trace("1").inputs) == 1
    new = trace("2")
    assert {(link.target.kind, link.target.id) for link in new.inputs} == {
        ("record", "answer"),
        ("analysis", work["id"]),
        ("code", run.id),
        ("code", "failed"),
        ("inquiry", q["id"]),
    }
    assert new.inputs[0].target.version == "1"
    assert new.original["alternatives"][-1]["different_target"] == "各组内比例差的等权平均"
    used = read_trace(service, owner, study, RecordTarget(**source))
    assert any(
        link.role == "discusses" and link.target.id == original["id"] and link.label == "原始样本"
        for link in used.uses
    )
    assert not any(link.role == "bound" and link.target.id == original["id"] for link in used.uses)
    assert (
        client.post(
            root + "/inquiry", json=op(content=plan, subject_id=original["id"], expected_version=1)
        ).status_code
        == 409
    )


def test_compare_exact_reply_finding_and_exclude_notices_and_foreign_replies(saved_csv):
    client, service, owner, study, _, _ = saved_csv
    root = f"/api/researches/{study}"
    foreign = create(client)["id"]
    question = save(client, root, {"kind": "question", "text": "改变判据后方向是否一致？"})
    with service.database.session() as session:
        for key, research in (("reply", study), ("foreign", foreign)):
            session.add(
                TaskRow(
                    id=key,
                    research_id=research,
                    kind="assistant",
                    status="succeeded",
                    version=1,
                    generation=1,
                    payload={
                        "created_at": "2026-12-20T00:00:00+00:00",
                        "result": {
                            "claims": [
                                {"text": "已核对", "basis": "operation"},
                                {"text": "两组比例不同", "basis": "inference"},
                            ]
                        },
                    },
                )
            )
        session.commit()
    for missing in ("reply:claim:0", "foreign:claim:1", "reply:claim:2"):
        content = {**proposed(question), "record_id": f"task:{missing}"}
        assert client.post(root + "/inquiry", json=op(content=content)).status_code == 404
    identity = "task:reply:claim:1"
    comparison = save(client, root, {**proposed(question), "record_id": identity})
    assert comparison["content"]["record_id"] == identity
    trace = read_trace(
        service, owner, study, RecordTarget(kind="inquiry", id=comparison["id"], version="1")
    )
    assert any(link.target.id == identity for link in trace.inputs)
    with service.database.session() as session:
        assert session.get(MemoryRow, identity) is None
    assert answers(client, root, question["id"]) == {}


def test_compare_rejects_missing_or_foreign_links_and_ambiguous_reference(saved_csv):
    client, service, _, study, run, _ = saved_csv
    local = f"/api/researches/{study}"
    foreign = f"/api/researches/{create(client)['id']}"
    q = save(client, local, {"kind": "question", "text": "q"})
    plan = proposed(q)
    assert client.post(foreign + "/inquiry", json=op(content=plan)).status_code == 404
    other = save(client, foreign, {"kind": "question", "text": "q"})
    plan = proposed(other)
    seed(service, study, "local", [])

    def attempt(**updates):
        return client.post(foreign + "/inquiry", json=op(content={**plan, **updates})).status_code

    assert attempt(record_id="local") == 404
    for src in [
        dict(kind="code", id=run.id),
        dict(kind="common_sample", id="unknown"),
        dict(kind="analysis", id="other-analysis"),
    ]:
        assert attempt(baseline=dict(label="ref", sources=[src])) == 404
    assert attempt(baseline=dict(label="ref", different_target="other")) == 422
    assert attempt(baseline=dict(label=plan["alternatives"][0]["label"])) == 422
    assert not any(
        i["content"]["kind"] == "comparison"
        for i in ok(client.get(foreign + "/history/work"))["inquiry"]["items"]
    )


def test_comparison_has_a_closed_native_contract_and_skips_unmentioned_dimensions():
    from grammosaic.assistant.tools.native_schema import function_parameters
    from grammosaic.research.comparison_links import ResearchComparison

    schema = function_parameters(ResearchComparison.model_json_schema())
    axes = schema["$defs"]["ComparisonConditions"]
    assert axes["additionalProperties"] is False
    assert {"membership", "pairing", "weights", "method"} <= axes["properties"].keys()
    proposal = proposed({"id": "which"})
    proposal["alternatives"][0]["changes"]["weights"] = None
    saved = ResearchComparison.model_validate(proposal).model_dump(mode="json")
    assert saved["baseline"]["changes"] == {}
    assert saved["alternatives"][0]["changes"] == {"membership": "同时有两类记录"}
