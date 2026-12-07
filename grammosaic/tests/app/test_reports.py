import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from grammosaic.app.relationships.contracts import OwnedPredictiveReview
from grammosaic.app.report_contracts import ReportMaterials
from grammosaic.app.report_rendering import (
    render_decomposition,
    render_probabilities,
    render_records,
    render_report,
)
from grammosaic.modeling.methods.additive_contracts import ResultView
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.objects import WorkspacePlan
from tests.fixtures.modeling.additive_saved import saved as saved
from tests.fixtures.modeling.predictive_review import request as predictive_example
from tests.fixtures.relationships import owned as owned
from tests.fixtures.workspace import clients as clients


def render_fixture(researches, relationships, owner, research_id, plan_id=None):
    """Typed collected materials; scientific readers remain explicit substitutes."""
    research = researches.get(owner, research_id).copy()
    plans = research.pop("plans")
    example = json.loads(
        (
            Path(__file__).parents[1] / "fixtures/modeling/additive-contract-examples.json"
        ).read_text()
    )
    analyses = []
    for plan in plans:
        if not plan.get("analysis_plan_id"):
            continue
        analysis_id = plan["analysis_plan_id"]
        jobs = [
            {
                "id": f"job-{index}",
                "research_id": research_id,
                "plan_id": analysis_id,
                "revision": 1,
                "generation": 1,
                "created_at": "now",
                "updated_at": "now",
                **job,
            }
            for index, job in enumerate(relationships.jobs(owner, research_id, analysis_id))
        ]
        analyses.append(
            {
                "plan": {
                    "id": analysis_id,
                    "research_id": research_id,
                    "revision": 1,
                    "research_version": 1,
                    "created_at": "now",
                    "updated_at": "now",
                    "reason": "Original adopted analysis",
                    "workspace_plan": plan,
                    "preparation": {
                        key: key
                        for key in (
                            "preparation_job_id",
                            "preparation_id",
                            "source_preparation_id",
                            "catalog_context_id",
                        )
                    },
                    "specification": example["specification"],
                },
                "jobs": jobs,
            }
        )
    materials = ReportMaterials.model_validate(
        {
            "research": research,
            "plans": plans,
            "analyses": analyses,
            "records": [],
            "delegations": [],
            "results": [],
        }
    )
    return render_report(materials, relationships, owner, plan_id=plan_id)


def readers(plan=None):
    research = {
        "id": "r",
        "title": "<script>unsafe</script>",
        "version": 3,
        "question": "Original question",
        "notes": "",
        "bag": [],
        "plans": []
        if plan is None
        else [WorkspacePlan(version=1, scope=None, **plan).model_dump(mode="json")],
    }
    return SimpleNamespace(get=Mock(return_value=research)), SimpleNamespace(
        jobs=Mock(return_value=[]), result=Mock()
    )


def test_report_is_partial_and_escapes_research_text():
    research, relationships = readers()
    report = render_fixture(research, relationships, "owner", "r")
    assert "部分进度报告" in report.html
    assert "&lt;script&gt;unsafe&lt;/script&gt;" in report.html
    assert "<script>" not in report.html
    relationships.jobs.assert_not_called()


@pytest.mark.parametrize("kind", ["prior", "posterior"])
def test_probability_only_reports_do_not_describe_generated_replications(kind):
    from grammosaic.app.report_rendering import predictive_section

    result_id = "result" if kind == "posterior" else None
    review = SimpleNamespace(
        kind=kind,
        status="complete",
        value=predictive_example(
            kind=kind, result_id=result_id, replicated_language_y=None
        ),
    )
    relationships = SimpleNamespace(predictive_review=lambda *_: review)
    run = dict(result_handle="handle", content_result_id=result_id) if result_id else None
    summary = {}
    html = predictive_section(
        relationships, "owner", "research", "job", "input", kind, run, saved_checks=summary
    )

    assert summary[kind]["checks"] == []
    assert "仅概率分布" in html
    assert "尚无可呈现的复制响应统计量" in html
    assert '<figure class="predictive-check">' not in html
    assert "生成一次 Bernoulli 复制观察" not in html
    assert "每语言生成一次响应" not in html
    assert "每语言复制一次响应" not in html


def test_predictive_risks_stay_visible_and_generic_guidance_stays_in_details():
    from research_methods.models.binary.predictive_types import PredictiveCheck

    from grammosaic.app.report_narrative import ReportDraft, render_narrative
    from grammosaic.app.report_rendering import predictive_section

    reviews = [
        OwnedPredictiveReview(
            input_job_id="original-job",
            input_id="original-input",
            kind=kind,
            status="complete",
            result_handle="handle" if kind == "posterior" else None,
            content_result_id="result" if kind == "posterior" else None,
            value=predictive_example(
                kind=kind,
                input_id="original-input",
                result_id="result" if kind == "posterior" else None,
            ),
        )
        for kind in ("prior", "posterior")
    ]
    for review in reviews:
        nominal = next(w for w in review.value.warnings if w.startswith("nominal_x:x "))
        review.value = review.value.model_copy(
            update={
                "warnings": (
                    *review.value.warnings,
                    nominal.replace("nominal_x:x ", "nominal_x:another-variable "),
                    "Actual saved predictive limitation",
                ),
            }
        )
    prior = reviews[0]
    prior.value = prior.value.model_copy(
        update={
            "checks": (
                *prior.value.checks,
                PredictiveCheck(
                    check_id="spatial:unavailable",
                    kind="spatial_disagreement",
                    label="Synthetic spatial check",
                    status="unavailable",
                    unit="disagreement_fraction",
                    definition="Requires original society coordinates.",
                    unavailable_reason="No frozen society coordinates",
                ),
            ),
        }
    )
    relationships = SimpleNamespace(predictive_review=Mock(side_effect=reviews))
    warnings = []
    saved_checks = {}
    technical = predictive_section(
        relationships,
        "owner",
        "research",
        "original-job",
        "original-input",
        "prior",
        warnings=warnings,
        saved_checks=saved_checks,
    )
    technical += predictive_section(
        relationships,
        "owner",
        "research",
        "original-job",
        "original-input",
        "posterior",
        dict(result_handle="handle", content_result_id="result"),
        warnings=warnings,
    )
    assert (
        technical.count("未覆盖检查：Synthetic spatial check：No frozen society coordinates") == 1
    )
    assert all("draws" not in group["event_fraction"] for group in saved_checks["prior"]["groups"])
    assert all(
        "draws" not in check["statistic"]
        for check in saved_checks["prior"]["checks"]
        if check["statistic"] is not None
    )
    assert relationships.predictive_review.call_count == 2
    relationships.predictive_review.assert_any_call(
        "owner", "research", "original-job", "original-input", "prior"
    )
    draft = ReportDraft.model_validate(
        dict(
            title="Study",
            answer=dict(text="Answer", basis="inference", evidence_refs=[], qualification=""),
        )
    )
    html = render_narrative(
        SimpleNamespace(narrative=draft, evidence=[], analyses=[], code_artifacts=[]),
        {},
        "today",
        technical,
        warnings=warnings,
    )
    visible, detail = html.split('<details class="observed-limits">', 1)
    for name in ("先验", "后验"):
        assert f"{name}预测检查：Actual saved predictive limitation" in detail
    assert "每种语言只提供一次二值观察" not in visible
    assert "预测检查中的尾部比例仅用于描述" not in visible
    assert "同一种语言可能出现在多个地区组或社会类别组中" not in visible
    assert "The relationship model uses" not in visible and "groups overlap" not in visible
    for review in reviews:
        for original in review.value.warnings:
            assert original in detail
    assert "随机种子" in detail


def test_report_records_render_markdown_without_executing_source_html():
    entry = MemoryEntry(
        id="candidate",
        kind="suggestion",
        text="Original stored record",
        content="## Original concept\n\n- **Variable**: GB030\n\n<script>alert(1)</script>"
        "\n\n[unsafe](javascript:alert(1))",
    )
    rendered = render_records([entry])
    assert "<h2>Original concept</h2>" in rendered
    assert "<strong>Variable</strong>: GB030" in rendered
    assert "<script>" not in rendered
    assert 'href="javascript:' not in rendered
    assert "Original stored record" not in rendered


def test_report_probability_absence_is_explicit():
    availability = ResultView.model_fields["category_probabilities"].default_factory()
    html = render_probabilities(availability.model_dump(mode="json"))
    assert "尚未保存样本参照概率" in html
    assert "事件概率中位数" not in html


def test_report_decomposition_keeps_raw_coefficients_and_layer_difference_distinct():
    posterior = dict(median=0.4, q025=-0.2, q975=0.9)
    value = dict(
        input=dict(
            terms=[
                dict(
                    variable_id="x",
                    levels=[dict(code_id="a", label="类别 A"), dict(code_id="b", label="类别 B")],
                )
            ]
        ),
        parameters=[
            dict(code_id="a", parameter="u:x[a]", estimand="between_family", posterior=posterior)
        ],
        family_decomposition=dict(
            focal_variable_id="x",
            contrasts=[
                dict(
                    from_code_id="a",
                    to_code_id="b",
                    estimand="between_minus_within",
                    log_odds=posterior,
                    information_reason="组成无变化，不能解释为观察支持",
                )
            ],
        ),
    )
    html = render_decomposition(value)
    assert "原始系数" in html and "语系之间" in html
    assert "组间减组内" in html and "类别 A → 类别 B" in html
    assert "不是两个具体语系的关系差" in html
    assert "组成无变化" in html


def test_report_probability_layers_keep_their_conditions_and_unavailable_reason():
    value = dict(
        input_id="i",
        result_id="r",
        draws=3,
        categories=[],
        differences=[],
        continuous=[
            dict(
                variable_id="x",
                estimand=level,
                fixed_conditions=condition,
                unit="年",
                observed_min=0,
                observed_max=2,
                q25=0,
                q75=2,
                points=[],
                difference=None,
                difference_reason="合成示例，无已保存增量",
            )
            for level, condition in [
                ("within_family", "固定语系均值"),
                ("between_family", "固定组内偏离"),
            ]
        ],
        unavailable=[dict(variable_id="z", reason="类别转移份额未指定")],
        limitations=[],
        provenance={},
    )
    html = render_probabilities(dict(status="complete", result=value))
    assert "语系内部概率曲线" in html and "语系之间概率曲线" in html
    assert "固定语系均值" in html and "固定组内偏离" in html
    assert "类别转移份额未指定" in html


@pytest.mark.parametrize(
    "prediction_state,run_status",
    [
        ("not_computed", "succeeded"),
        ("available", "succeeded"),
        ("running", "running"),
        ("failed", "failed"),
        ("stopped", "stopped"),
    ],
)
def test_report_keeps_original_result_specification_separate_from_current_plan(
    prediction_state, run_status
):
    predictive_available = prediction_state == "available"
    unfinished = prediction_state in {"running", "failed", "stopped"}
    research, relationships = readers({"id": "p", "title": "Current edit", "analysis_plan_id": "a"})
    relationships.jobs.return_value = [
        {
            "kind": "run",
            "status": run_status,
            "result_handle": "handle",
            "input_id": "input",
            "content_result_id": "result",
            "predictive": {
                "prior": prediction_state,
                "posterior": prediction_state,
                "errors": {"prior": "检查的实际失败原因"} if prediction_state == "failed" else {},
            },
        },
        {"kind": "run", "status": "failed", "error": "Not completed"},
    ]
    example = json.loads(
        (
            Path(__file__).parents[1] / "fixtures/modeling/additive-contract-examples.json"
        ).read_text()
    )
    value = ResultView.model_validate(example["result_view"]).model_dump(mode="json")
    posterior = {"mean": 0.12, "sd": 0.05, "median": 0.12345, "q025": 0.01, "q975": 0.25}
    value["category_probabilities"] = {
        "status": "complete",
        "reason": None,
        "result": {
            "input_id": value["input"]["input_id"],
            "result_id": value["result_id"],
            "draws": 12,
            "seed": 123,
            "categories": [{"variable_id": "X1", "code_id": "a", "posterior": posterior}],
            "differences": [
                {
                    "variable_id": "X1",
                    "from_code_id": "a",
                    "to_code_id": "b",
                    "posterior": posterior,
                }
            ],
            "continuous": [
                {
                    "variable_id": "X2",
                    "unit": "years",
                    "observed_min": 1,
                    "observed_max": 10,
                    "q25": 2,
                    "q75": 8,
                    "points": [
                        {"value": 2, "posterior": posterior},
                        {"value": 8, "posterior": posterior},
                    ],
                    "difference": posterior,
                    "difference_reason": None,
                }
            ],
            "provenance": {"synthetic": "saved joint draws"},
            "limitations": ["Synthetic probability limitation"],
        },
    }
    value = ResultView.model_validate(value).model_dump(mode="json")
    relationships.result.return_value = {
        "id": "handle",
        "run_id": "run",
        "input_job_id": "input-job",
        "plan": {
            "id": "a",
            "research_id": "r",
            "revision": 1,
            "research_version": 1,
            "created_at": "now",
            "updated_at": "now",
            "reason": "Original adopted analysis",
            "workspace_plan": WorkspacePlan(
                id="p", version=1, title="Frozen title", question="Frozen question", scope=None
            ).model_dump(mode="json"),
            "preparation": {
                "preparation_job_id": "prep-job",
                "preparation_id": "prep",
                "source_preparation_id": "source",
                "catalog_context_id": "context",
            },
            "specification": example["specification"],
        },
        "value": value,
        "current_specification_matches": False,
    }

    def predictive(
        owner,
        research_id,
        input_job_id,
        input_id,
        kind,
        result_handle=None,
        content_result_id=None,
        *,
        verified_result,
    ):
        assert verified_result is relationships.result.return_value
        return OwnedPredictiveReview(
            input_job_id=input_job_id,
            input_id=input_id,
            kind=kind,
            result_handle=result_handle,
            content_result_id=content_result_id,
            status="complete" if predictive_available else "not_performed",
            value=predictive_example(kind=kind, input_id=input_id, result_id=content_result_id)
            if predictive_available
            else None,
        )

    relationships.predictive_review = Mock(side_effect=predictive)
    report = render_fixture(research, relationships, "owner", "r", "p")
    assert report.materials.result_views[0].model_dump(mode="json") == value
    assert "事件概率（%）" in report.html
    assert "12.345" in report.html
    assert "a → b" in report.html
    assert "Q25 → Q75：2 → 8 years" in report.html
    assert "2 → 8" in report.html
    assert "Synthetic probability limitation" in report.html
    if unfinished:
        relationships.predictive_review.assert_not_called()
        label = {"running": "执行中", "failed": "失败", "stopped": "已停止"}[prediction_state]
        assert f"先验预测检查：{label}" in report.html
        assert f"后验预测检查：{label}" in report.html
        if prediction_state == "failed":
            assert "检查的实际失败原因" in report.html
    else:
        assert relationships.predictive_review.call_count == 2
        relationships.predictive_review.assert_any_call(
            "owner",
            "r",
            "input-job",
            "input",
            "prior",
            verified_result=relationships.result.return_value,
        )
        relationships.predictive_review.assert_any_call(
            "owner",
            "r",
            "input-job",
            "input",
            "posterior",
            "handle",
            "result",
            verified_result=relationships.result.return_value,
        )
    if predictive_available:
        assert "后验预测检查：包含复制数据检查" in report.html
        assert "先验预测检查：包含复制数据检查" in report.html
        assert "总体事件比例" in report.html
    elif not unfinished:
        assert "后验预测检查：无已保存检查" in report.html
        assert "先验预测检查：无已保存检查" in report.html
    assert "本结果摘要未完成后验预测检查" not in report.html
    assert "未经模型验证" not in report.html
    assert "研究笔记" not in report.html  # Empty notes do not take up a reading section.
    relationships.result.assert_called_once_with("owner", "r", "handle", "input", "result")
    assert "最终纳入 2 种语言、6 条社会贡献记录" in report.html
    assert "非空社会对应的贡献为 6 条" in report.html
    assert "该字段统计贡献记录，独立社会数需按社会身份去重统计，两者可能相等。" in report.html
    assert "此项不是不同社会的数量" not in report.html
    assert "b → a" in report.html
    assert "优势比 OR" in report.html
    assert "逐项95%等尾后验区间" in report.html
    assert "synthetic-input" not in report.html
    assert "对称中心化高斯" in report.html
    assert "不是概率差" in report.html
    assert 'role="img"' in report.html
    assert "不是 MCMC ESS" not in report.html
    assert "未提供已完成的近似 ESS" in report.html
    assert "完整原输入、结果与来源定位" not in report.html
    assert "原执行任务身份" not in report.html
    assert "研究身份与当前变量背包" not in report.html
    assert "Current edit" in report.html
    assert "Frozen title · 原修订 1：已保存拟合" in report.html
    assert "原分析问题：Frozen question" in report.html
    assert "当前方案已修改。此拟合使用原修订的设置和材料。" in report.html
    assert [item.result_handle for item in report.materials.results] == ["handle"]
    if unfinished:
        assert f"拟合已保存，后处理：{label}" in report.html
    assert "1 份实际完成" in report.html


def test_progress_report_reads_stopped_fit_and_original_revision_once(owned, monkeypatch):
    from grammosaic.app.storage import RelationshipJobRow, RelationshipPlanRow
    from grammosaic.modeling.methods import additive_service

    o = owned
    frozen = WorkspacePlan(
        id="workspace-plan", version=1, title="Old scope", question="Old question", scope=None
    ).model_dump(mode="json")
    with o.service.database.session() as session:
        plan = session.get(RelationshipPlanRow, o.plan["id"])
        plan.revision = 2
        plan.payload = {
            **plan.payload,
            "revision": 2,
            "workspace_plan": {**frozen, "title": "New scope", "question": "New question"},
        }
        run = session.get(RelationshipJobRow, "saved-run")
        run.status = "stopped"
        run.payload = {**run.payload, "status": "stopped", "postprocessing_stage": "ess"}
        run.binding = {**run.binding, "plan": {**run.binding["plan"], "workspace_plan": frozen}}
        session.commit()

    input_reader = Mock(wraps=additive_service.read_input)
    result_reader = Mock(wraps=additive_service.read_result)
    monkeypatch.setattr(additive_service, "read_input", input_reader)
    monkeypatch.setattr(additive_service, "read_result", result_reader)
    response = o.a.post(f"/api/researches/{o.research['id']}/report", json={})
    assert response.status_code == 200, response.text
    html = response.json()["html"]
    assert "已保存分析：New scope" in html
    assert "Old scope · 原修订 1：已保存拟合" in html
    assert "原分析问题：Old question" in html
    assert "原分析问题：New question" not in html
    assert "拟合已保存，后处理：已停止。" in html
    input_reader.assert_called_once()
    result_reader.assert_called_once()


@pytest.mark.parametrize("prediction_state", ["available", "running", "failed", "stopped"])
def test_partial_report_includes_saved_prior_for_ready_input(prediction_state):
    research, relationships = readers({"id": "p", "title": "Prepared", "analysis_plan_id": "a"})
    relationships.jobs.return_value = [
        {"id": "ready-input-job", "kind": "input", "status": "ready", "input_id": "original-input"},
        {
            "kind": "run",
            "status": "running" if prediction_state == "running" else "stopped",
            "input_job_id": "ready-input-job",
            "predictive": {"prior": prediction_state, "posterior": "not_computed", "errors": {}},
        },
    ]
    relationships.predictive_review = Mock(
        return_value=OwnedPredictiveReview(
            input_job_id="ready-input-job",
            input_id="original-input",
            kind="prior",
            status="complete",
            value=predictive_example(kind="prior", input_id="original-input", result_id=None),
        )
    )
    report = render_fixture(research, relationships, "owner", "r", "p")
    relationships.result.assert_not_called()
    if prediction_state == "available":
        relationships.predictive_review.assert_called_once_with(
            "owner", "r", "ready-input-job", "original-input", "prior"
        )
        assert "先验预测检查：包含复制数据检查" in report.html
    else:
        relationships.predictive_review.assert_not_called()
        label = {"running": "执行中", "failed": "失败", "stopped": "已停止"}[prediction_state]
        assert f"先验预测检查：{label}" in report.html
    assert "部分进度报告" in report.html


def test_report_record_keeps_hypothesis_and_proposed_check_distinct_from_results():
    entry = MemoryEntry(
        id="candidate",
        kind="suggestion",
        record_type="finding",
        judgment_kind="hypothesis",
        research_question="Does the relationship hold within families?",
        text="The pooled pattern may reflect family composition.",
        concern={
            "question": "Is there enough within-family support?",
            "why_it_matters": "The pooled pattern alone does not answer the conditional question.",
            "status": "open",
            "conclusion_impact": "Within-family interpretation remains unresolved.",
            "next_step_or_reason": "Inspect contrasting observations within each family.",
            "expected_answer_change": (
                "Sparse support would narrow the answer to the pooled sample."
            ),
        },
    )
    rendered = render_records([entry])
    assert "待检验解释" in rendered
    assert entry.research_question in rendered
    assert entry.concern.expected_answer_change in rendered
    assert "研究疑点 · 待处理" in rendered
    assert "资料／计算发现" not in rendered


def test_report_records_preserve_review_reason_and_original_conditions():
    entry = MemoryEntry(
        id="review",
        kind="evidence",
        text="原判断",
        status="needs_review",
        applicability="unknown",
        review_reasons=["Explicit supporting record prior-record is unavailable or needs review."],
        qualification="只适用于原样本",
        limitations=["不能推断因果"],
        reconsider_when="新增组内对照或测量定义改变时",
    )
    rendered = render_records([entry])
    assert "待核实" in rendered
    assert "原判断明确依赖的记录无法读取或仍待核实，需要重新检查。" in rendered
    assert "只适用于原样本" in rendered
    assert "不能推断因果" in rendered
    assert "何时重新评估：新增组内对照或测量定义改变时" in rendered


def test_authored_report_excludes_invalid_judgments_but_preserves_record_snapshot():
    from grammosaic.app.report_narrative import ReportDraft

    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        plans=[],
        analyses=[],
        delegations=[],
        records=[
            MemoryEntry(
                id="review",
                kind="evidence",
                text="原解释",
                status="needs_review",
                qualification="仅限原语言样本",
                limitations=["依据已被修正"],
                applicability="unknown",
                review_reasons=["Original frozen scope unknown: analysis_input_id"],
            ),
            MemoryEntry(
                id="retired",
                kind="evidence",
                text="Obsolete wording must stay in history",
                status="superseded",
                action="retire",
            ),
        ],
        narrative=ReportDraft(
            title="研究报告",
            answer=dict(text="当前答复", basis="inference", qualification="", evidence_refs=[]),
        ),
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials, None, "owner")
    html = report.html
    assert "待核实的研究判断" not in html
    assert "原解释" not in html
    assert "原判断的依据或适用条件记录不完整，需要核实。" not in html
    assert "analysis_input_id" not in html
    assert "仅限原语言样本" not in html
    assert "依据已被修正" not in html
    assert "Obsolete wording must stay in history" not in html
    assert materials.model_dump(mode="json") == before
    assert report.materials.records == materials.records


@pytest.mark.parametrize("authored", [False, True])
def test_report_retains_current_scientific_uncertainties_without_repeating_closure(authored):
    from grammosaic.app.report_narrative import ReportDraft

    concern = dict(
        question="Unquantified sensitivity",
        why_it_matters="May change the answer",
        status="unavailable",
        conclusion_impact="Current estimate is conditional",
        next_step_or_reason="New sensitivity calculation requires authorization",
    )
    entries = [
        MemoryEntry(
            id="closure",
            kind="decision",
            text="Closure record body",
            closure_review=dict(
                outcome="evidence_limited",
                answer="Closure answer only for the record",
                stop_reason="Administrative stopping rationale",
                remaining_uncertainties=["Unmeasured confounding remains"],
            ),
        ),
        MemoryEntry(id="concern", kind="open_question", text="Concern body", concern=concern),
    ]
    for state in ("addressed", "not_applicable"):
        entries.append(
            MemoryEntry(
                id=state,
                kind="open_question",
                text=state,
                concern={**concern, "question": f"Resolved {state}", "status": state},
            )
        )
    for state in ("needs_review", "superseded"):
        entries.append(
            MemoryEntry(
                id=state,
                kind="open_question",
                text=state,
                status=state,
                concern={**concern, "question": f"Invalid {state}"},
            )
        )
    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        plans=[],
        analyses=[],
        delegations=[],
        records=entries,
        closure_record_id="closure",
        narrative=ReportDraft(
            title="Current report",
            answer=dict(
                text="Authored answer",
                basis="inference",
                qualification="Original scope",
                evidence_refs=[],
            ),
            limitations=[
                dict(
                    text="Authored limitation",
                    basis="inference",
                    qualification="",
                    evidence_refs=[],
                )
            ],
        )
        if authored
        else None,
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials, None, "owner")
    assert "Unmeasured confounding remains" in report.html
    assert "Unquantified sensitivity" in report.html
    assert "Current estimate is conditional" in report.html
    assert "New sensitivity calculation requires authorization" in report.html
    if authored:
        assert "Authored answer" in report.html and "Authored limitation" in report.html
        assert "Original scope" in report.html
        assert "Closure answer only for the record" not in report.html
        assert "Administrative stopping rationale" not in report.html
        assert "Resolved addressed" not in report.html
        assert "Resolved not_applicable" not in report.html
        assert "Invalid needs_review" in report.html
        assert "Invalid superseded" not in report.html
        assert report.html.index("Unmeasured confounding remains") < report.html.index("</body>")
    else:
        assert "Closure answer only for the record" in report.html
        assert "Administrative stopping rationale" in report.html
        assert "Resolved addressed" in report.html
    assert materials.model_dump(mode="json") == before
    assert report.materials.records == materials.records


@pytest.mark.parametrize("state", ["active", "needs_review"])
def test_narrative_does_not_present_incomplete_or_invalid_closure_as_finished(state):
    from grammosaic.app.report_narrative import ReportDraft

    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        plans=[],
        analyses=[],
        delegations=[],
        records=[
            MemoryEntry(
                id="closure",
                kind="decision",
                text="Stale closure body",
                status=state,
                closure_review=dict(
                    outcome="incomplete",
                    answer="Closure answer",
                    stop_reason="Stop reason",
                    remaining_uncertainties=["Original closure uncertainty"],
                ),
            )
        ],
        closure_record_id="closure",
        narrative=ReportDraft(
            title="Report",
            answer=dict(
                text="Authored answer", basis="inference", qualification="", evidence_refs=[]
            ),
        ),
    )
    html = render_report(materials, None, "owner").html
    if state == "active":
        assert "本次研究尚未完成；本报告为阶段性报告。" in html
        assert "Original closure uncertainty" in html
    else:
        assert "原结束判断需要重新审视" in html
        assert "Original closure uncertainty" not in html
    assert "Stale closure body" not in html
    assert "Closure answer" not in html and "Stop reason" not in html


def test_result_overview_keeps_scientific_warnings_and_folds_variable_details():
    from html.parser import HTMLParser

    from grammosaic.app.report_rendering import render_result

    example = json.loads(
        (
            Path(__file__).parents[1] / "fixtures/modeling/additive-contract-examples.json"
        ).read_text()
    )
    value = ResultView.model_validate(example["result_view"]).model_dump(mode="json")
    value["diagnostics"]["warnings"] = ["Actual numerical warning"]
    definition = value["contrasts"][0]["definition"]
    value["ess"] = dict(
        version="conditional-local-contrast-ess-v1",
        estimates=[
            dict(
                definition=definition,
                status="unavailable",
                ess=None,
                reason=dict(message="No observed variation"),
            )
        ],
        limitations=["Conditional approximation"],
    )
    html = render_result(dict(id="original-handle", value=value), ["<p>Saved PPC check</p>"])
    authored_details = render_result(
        dict(id="original-handle", value=value),
        ["<p>Saved PPC check</p>"],
        include_probability_overview=False,
    )
    assert "样本参照概率与概率差" not in authored_details
    assert "Saved PPC check" in authored_details
    assert "Actual numerical warning" in authored_details
    assert "No observed variation" in authored_details

    class Overview(HTMLParser):
        def __init__(self):
            super().__init__()
            self.depth = 0
            self.visible = []
            self.default_tables = 0

        def handle_starttag(self, tag, attrs):
            if tag == "details":
                self.depth += 1
            if tag == "table" and not self.depth:
                self.default_tables += 1

        def handle_endtag(self, tag):
            if tag == "details":
                self.depth -= 1

        def handle_data(self, text):
            if not self.depth:
                self.visible.append(text)

    overview = Overview()
    overview.feed(html)
    visible = "".join(overview.visible)
    assert "最终纳入 2 种语言、6 条社会贡献记录" in visible
    assert "Actual numerical warning" in visible and "Saved PPC check" in visible
    assert "每语言一次二值观察" in visible
    assert overview.default_tables == 0
    assert html.count('class="result-variable"') == len(value["input"]["terms"])
    assert "No observed variation" in html and "Conditional approximation" in visible
    assert "No observed variation" not in visible
    assert "不是 MCMC ESS" in visible
    assert "原计划对比" not in html
    assert 'viewBox="0 0 620 ' not in html
    assert "行：参照类别；列：比较类别" in html
    assert "对称中心化高斯" in html and "对称中心化高斯" not in visible


def test_authored_report_does_not_append_current_or_pending_records():
    from grammosaic.app.report_narrative import ReportDraft

    review = dict(
        reviewed_record_id="old",
        trigger_record_ids=["guidance:scope"],
        outcome="revise",
        reason="Saved pooled results cannot establish within-family relationships.",
    )
    current = MemoryEntry(
        id="current",
        kind="evidence",
        record_type="finding",
        judgment_kind="interpretation",
        text="The saved estimate describes the pooled sample.",
        summary="Saved pooled association with limited scope.",
        supersedes="old",
        action="correct",
        qualification="Within-family relationships remain unanswered.",
        judgment_review=review,
        judgment_checks=[dict(record_id="current", judgment_review=review)],
        status="needs_review",
        review_reasons=[
            "An independent objection remains unresolved.",
            "Changed basis requires judgment check: new-material-change",
        ],
        pending_impacts=[
            dict(
                trigger_record_id="new-material-change",
                kind="material_adoption",
                reason="Saved adopted reading exported to code code-run-private-id",
            )
        ],
    )
    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        plans=[],
        analyses=[],
        delegations=[],
        records=[
            MemoryEntry(
                id="old", kind="evidence", record_type="finding",
                text="Every family has the same relationship.", status="superseded",
            ),
            current,
        ],
        narrative=ReportDraft(
            title="Interim report",
            answer=dict(text="Current limited answer", basis="inference", qualification="",
                        evidence_refs=[]),
        ),
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials, None, "owner")
    assert current.summary not in report.html
    assert current.text not in report.html
    assert 'class="current-judgments"' not in report.html
    assert 'class="pending-judgments"' not in report.html
    assert "An independent objection remains unresolved." not in report.html
    assert "Every family has the same relationship." not in report.html
    assert report.materials.model_dump(mode="json") == before
    assert current.text in render_records([current])
    assert current.summary not in render_records([current])


def test_report_pending_check_shows_human_rationale_without_raw_trigger():
    review = dict(
        reviewed_record_id="finding",
        trigger_record_ids=["trigger-private-id"],
        outcome="pending",
        reason="A within-family contrast is still unavailable.",
    )
    entry = MemoryEntry(
        id="finding", kind="evidence", record_type="finding", text="Limited pooled result",
        status="needs_review",
        review_reasons=["Judgment check pending for record trigger-private-id."],
        judgment_checks=[dict(record_id="check-private-id", judgment_review=review)],
    )
    html = render_records([entry])
    assert "检查处置：仍待检查" in html
    assert html.count(review["reason"]) == 1
    assert "trigger-private-id" not in html
    assert "check-private-id" not in html
    assert "Judgment check pending" not in html


def test_pending_closure_can_accompany_interim_report_but_cannot_complete_research():
    from grammosaic.app.reports import closure_record
    from grammosaic.errors import InvalidInputError

    entry = MemoryEntry(
        id="closure", kind="decision", text="Limited current answer", status="needs_review",
        closure_review=dict(outcome="evidence_limited", answer="Limited answer",
                            stop_reason="Awaiting decisive information"),
    )
    assert closure_record([entry], "closure", complete=False) == entry
    with pytest.raises(InvalidInputError, match="need review"):
        closure_record([entry], "closure", complete=True)


def test_report_hides_objection_only_when_all_challenged_findings_are_checked():
    from grammosaic.app.report_narrative import research_limits

    concern = dict(
        question="Does family composition explain the pooled relationship?",
        why_it_matters="Two findings use the same pooled sample.",
        status="open",
        conclusion_impact="Within-family interpretation remains unanswered.",
        next_step_or_reason="Check the scope of both findings.",
    )
    objection = MemoryEntry(
        id="objection", kind="open_question", text="Exact objection",
        concern=concern, challenges_record_ids=["first", "second"],
    )
    standalone = MemoryEntry(
        id="standalone", kind="open_question", text="Question",
        concern={**concern, "question": "An independent research question remains."},
    )

    def finding(identity, *, checked, outcome="retain"):
        return MemoryEntry(
            id=identity, kind="evidence", text="Conditional finding", record_type="finding",
            judgment_checks=[dict(
                record_id="check-" + identity,
                judgment_review=dict(
                    reviewed_record_id=identity, trigger_record_ids=["objection"],
                    outcome=outcome, reason="The wording is limited to the pooled sample.",
                ),
            )] if checked else [],
        )

    first = finding("first", checked=True)
    second = finding("second", checked=False)
    materials = SimpleNamespace(records=[objection, standalone, first, second])
    assert concern["question"] in research_limits(materials)
    materials.records[-1] = finding("second", checked=True, outcome="pending")
    assert concern["question"] in research_limits(materials)
    materials.records[-1] = finding("second", checked=True)
    assert concern["question"] not in research_limits(materials)
    assert standalone.concern.question in research_limits(materials)
    assert objection.concern.status == "open"


def test_report_full_records_embed_routine_check_once_but_keep_substantive_reason():
    review = dict(
        reviewed_record_id="finding", trigger_record_ids=["objection"],
        outcome="retain", reason="The pooled estimate retains its original scope.",
    )
    finding = MemoryEntry(
        id="finding", kind="evidence", record_type="finding", text="Pooled finding",
        judgment_checks=[dict(record_id="check", judgment_review=review)],
    )
    reason = MemoryEntry(
        id="check", kind="decision", record_type="reason", text="Routine check body",
        judgment_review=review,
    )
    before = reason.model_dump(mode="json")
    html = render_records([finding, reason])
    assert html.count(review["reason"]) == 1
    assert "Routine check body" not in html
    assert reason.model_dump(mode="json") == before
    for extra in [
        dict(motivates=[dict(kind="plan", id="next-plan")]),
        dict(closure_review=dict(outcome="evidence_limited", answer="Conditional answer",
                                 stop_reason="No further information available")),
        dict(concern=dict(question="Remaining question", why_it_matters="May change scope",
                          status="open", conclusion_impact="Answer remains conditional",
                          next_step_or_reason="Read a decisive contrast")),
    ]:
        substantive = MemoryEntry.model_validate({**before, **extra})
        assert "Routine check body" in render_records([finding, substantive])
