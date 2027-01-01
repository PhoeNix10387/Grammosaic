"""A branch can have evidence or checks before it has an answer or linked analysis."""

from grammosaic.research.code import CodeRun
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion, context, reading
from tests.fixtures.inquiry import save
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def test_direct_counterexample_and_comparison_are_discoverable_after_compaction(
    saved_csv, action_lab
):
    client, _, _, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    main = save(client, root, dict(kind="question", text="能否概括到各个群体？"))
    branch = dict(kind="question", related_ids=[main["id"]])
    source = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[1])
    evidence = save(client, root, dict(
        **branch, text="第二组呢？",
        evidence_uses=[dict(target=source, role="challenge", purpose="检查第二组的反例")],
    ))
    check = save(client, root, dict(**branch, text="换一个名单呢？"))
    save(client, root, dict(
        kind="comparison", name="按共同名单", question_id=check["id"],
        reason="核实是否由入选条件造成", target="共同名单上的比例",
        baseline=dict(label="各自名单"),
        alternatives=[dict(label="共同名单", limitation="两侧没有共同成员")],
    ))

    log = Discussion(action_lab, study)
    log.compact = True
    parent = log.ask("目前有哪些证据？", inquiry_id=main["id"])
    opening = context(log.requests[0])["inquiry"]
    questions = {item["id"]: item for item in opening["questions"]}
    assert questions[evidence["id"]]["evidence_links"] == 1
    assert questions[check["id"]]["comparison_count"] == 1
    assert "两侧没有共同成员" not in str(opening)
    assert "检查第二组的反例" not in str(opening) and "decision_id" not in str(opening)

    log.compact = False
    log.read = lambda _: questions[evidence["id"]]["read"]
    parent = log.ask("看看第二组。", parent_id=parent)
    changes = log.requests[1]["input"][1]["content"]["research_state_changes"]
    [restored] = [c["value"] for c in changes if c["path"] == ["inquiry"]]
    assert restored["questions"] == opening["questions"]
    assert restored["focus"] == main["id"]
    view = reading(log.requests[-1])["judgments"]
    [use] = view["evidence_uses"]
    assert use["purpose"] == "检查第二组的反例" and use["role"] == "challenge"
    assert not view["answers"] and "comparisons" not in view

    log.read = lambda _: questions[check["id"]]["read"]
    log.ask("换名单能不能核对？", parent_id=parent)
    view = reading(log.requests[-1])["judgments"]
    [comparison] = view["comparisons"]
    assert not view["answers"] and "run_status" not in comparison
    assert not view["has_judgment_changes"]
    assert comparison["limitations"] == [{"label": "共同名单", "limitation": "两侧没有共同成员"}]


def test_focused_and_on_demand_comparison_share_exact_attempts_and_revision(saved_csv, action_lab):
    client, service, _, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    question = save(client, root, dict(kind="question", text="组内还成立吗？"))
    failed = CodeRun(
        id="within", operation_id="within", research_id=study, title="组内估计",
        language="python", code="print(1)", created_at=run.created_at, status="failed",
        case_results=[dict(key="north", status="succeeded"), dict(key="south", status="failed")],
        stderr="diagnostic only",
    )
    with service.database.session() as session:
        session.add(CodeRunRow(
            id=failed.id, research_id=study, operation_id=failed.operation_id,
            payload=failed.model_dump(mode="json"),
        ))
        session.commit()
    content = dict(
        kind="comparison", name="逐组核对", question_id=question["id"],
        reason="核实组内机会", target="组内有记录者的比例",
        baseline=dict(label="总体", sources=[dict(kind="code", id=run.id)]),
        alternatives=[dict(
            label="组内", sources=[dict(kind="code", id=failed.id)], limitation="南组尚待核查",
        )],
    )
    first = save(client, root, content)
    log = Discussion(action_lab, study)
    log.read = lambda request: context(request)["inquiry"]["read"]
    parent = log.ask("现有对照做了哪些？", inquiry_id=question["id"])
    [brief] = context(log.requests[0])["inquiry"]["comparisons"]
    assert reading(log.requests[1])["judgments"]["comparisons"] == [brief]
    assert brief["run_status"] == {run.id: "succeeded", failed.id: "failed"}
    assert brief["failed_cases"] == {failed.id: ["south"]}
    assert brief["limitations"] == [{"label": "组内", "limitation": "南组尚待核查"}]
    assert "diagnostic only" not in str(brief)

    save(client, root, {**content, "alternatives": [dict(label="新方案")]}, first)
    log.read = lambda _: brief["read"]
    parent = log.ask("核实原先的选择。", parent_id=parent)
    audit = reading(log.requests[-1])["audit"]
    assert audit["status"] == "history" and audit["original"] == first
    log.read = lambda _: brief["run_reads"][failed.id]
    log.ask("核实未成功的运行。", parent_id=parent)
    result = reading(log.requests[-1])["value"]
    assert result["id"] == failed.id and result["status"] == "failed"
