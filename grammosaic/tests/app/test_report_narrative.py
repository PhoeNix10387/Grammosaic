"""Narrative sections preserve claim order and explicit saved-result figure choices."""

import pytest
from pydantic import ValidationError

from grammosaic.app.report_narrative import ReportDraft, ReportFigure, ReportFinding
from grammosaic.assistant.tools.handlers.workspace import ReportGenerate
from grammosaic.research.claims import Claim


def claim(text):
    return Claim(
        text=text,
        basis="inference",
        evidence_refs=["read#/data/value"],
        qualification="Synthetic evidence boundary.",
    )


def test_claims_include_every_scientific_narrative_section_in_order():
    answer, introduction, process, finding, limit = map(
        claim, ("Answer", "Why this question", "Method purpose", "Finding", "Limit")
    )
    draft = ReportDraft(
        title="Question answer",
        answer=answer,
        introduction=[introduction],
        process=[process],
        findings=[ReportFinding(title="Main finding", claim=finding)],
        limitations=[limit],
    )
    assert [item.model_dump(include=set(Claim.model_fields)) for item in draft.claims()] == [
        item.model_dump() for item in (answer, introduction, process, finding, limit)
    ]
    assert draft.findings[0].figures == []


@pytest.mark.parametrize(
    "markdown,last_block",
    [
        ("First paragraph.\n\nLast <unsafe> paragraph.", "paragraph"),
        ("- First item\n- Last item", "</ul>"),
        ("| Column |\n| --- |\n| Value |", "</table>"),
    ],
)
def test_claim_result_citations_share_the_last_paragraph_and_preserve_other_blocks(
    markdown,
    last_block,
):
    from grammosaic.app.report_narrative import claim_html

    html = claim_html(claim(markdown), {"read#/data/value": ("report-result-1", "分析 1")})
    assert '<a href="#report-result-1"' in html
    assert ">分析 1</a>" in html
    if last_block == "paragraph":
        assert '<p>Last &lt;unsafe&gt; paragraph. <span class="evidence-links">' in html
        assert "</a></span></p>" in html
        assert '<p class="evidence-links">' not in html
    else:
        assert last_block + '\n<p class="evidence-links">' in html
    assert '<p class="qualification">Synthetic evidence boundary.</p>' in html


def test_new_report_requires_prose_while_finalization_accepts_saved_identity(monkeypatch):
    from types import SimpleNamespace

    from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools
    from grammosaic.assistant.tools.types import ToolFailure

    # The shared schema also serves finalization of an already saved document.
    assert ReportGenerate(complete=True, report_id="saved-report").report is None
    monkeypatch.setattr("grammosaic.assistant.tasks.autoresearch.current", lambda *a: None)
    with pytest.raises(ToolFailure, match="Saving a report requires report prose"):
        WorkspaceTools().workspace_generate_report(SimpleNamespace(), ReportGenerate())


def test_native_delivery_rejects_retired_findings_and_incomplete_prose():
    with pytest.raises(ValidationError):
        ReportGenerate(findings=[claim("Retired flat finding")])
    with pytest.raises(ValidationError):
        ReportGenerate(report={"title": "Missing answer"})


@pytest.mark.parametrize(
    "changes",
    [
        dict(kind="invented_chart"),
        dict(estimand="unsupported_quantity"),
    ],
)
def test_figures_cannot_name_unknown_scientific_products(changes):
    with pytest.raises(ValidationError):
        ReportFigure.model_validate(
            dict(result_handle="original-result", variable_id="x", kind="probability") | changes
        )


def test_model_figure_accepts_optional_presentation_labels_without_changing_estimand():
    figure = ReportFigure.model_validate(
        dict(
            result_handle="original-result",
            variable_id="x",
            kind="probability",
            title="复数标记概率",
            event_label="存在标记",
        )
    )
    assert figure.model_dump()["title"] == "复数标记概率"
    assert figure.kind == "probability" and figure.estimand == "overall"
    with pytest.raises(ValidationError, match="model estimand"):
        ReportFigure(result_handle="check", kind="predictive", event_label="事件")


def test_report_links_distinguish_saved_analyses_and_same_named_charts_by_run():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import ReportEvidence, render_narrative
    from grammosaic.research.objects import RecordTarget

    evidence = ReportEvidence(
        reference="read#/data/value", tool="code.execute",
        workbench_objects=[
            RecordTarget(kind="code", id="one"),
            RecordTarget(kind="code", id="two"),
            RecordTarget(kind="code", id="two", artifact_name="plot.view.json"),
            RecordTarget(kind="code", id="missing", artifact_name="plot.view.json"),
        ],
    )
    draft = ReportDraft(
        title="Title", answer=claim("Answer"), process=[claim("Methods")],
        findings=[ReportFinding(title="Finding", claim=claim("Result"))],
    )
    saved = [
        dict(run_id="one", name="plot.view.json", execution={"title": "整体比较"},
             view_manifest={"title": "总体"}),
        dict(run_id="two", name="plot.view.json", execution={"title": "分组比较"},
             view_manifest={"title": "甲 < 乙"}),
    ]
    html = render_narrative(
        SimpleNamespace(narrative=draft, evidence=[evidence], analyses=[], code_artifacts=saved),
        {}, "today", "Details",
    )
    assert "查看分析《整体比较》" in html and "查看分析《分组比较》" in html
    assert "查看图表《甲 &lt; 乙》" in html and "查看图表《总体》" not in html
    assert "查看 plot.view.json" in html


def test_reader_background_and_methods_precede_findings_and_technical_readings():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative

    draft = ReportDraft(
        title="Study",
        answer=claim("Short answer"),
        introduction=[claim("Research background")],
        process=[claim("Material definition")],
        findings=[ReportFinding(title="Result", claim=claim("Main finding"))],
    )
    html = render_narrative(
        SimpleNamespace(narrative=draft, evidence=[], analyses=[], code_artifacts=[]),
        {},
        "today",
        "Exact technical readings",
        warnings=["Actual predictive warning"],
    )
    assert html.index("Main finding") < html.index("Short answer")
    assert html.index("Research background") < html.index("Material definition")
    assert html.index("Material definition") < html.index("Main finding")
    assert html.index("Actual predictive warning") < html.index("展开原分析、完整设定与诊断读数")
    assert (
        "<details><summary>展开原分析、完整设定与诊断读数</summary>Exact technical readings" in html
    )


@pytest.mark.parametrize("phylogeny,spatial", [(False, False), (True, False), (False, True)])
def test_method_prose_describes_only_components_used(phylogeny, spatial):
    from grammosaic.app.report_narrative import method_summary

    result = method_summary(
        {"parameters": {"phylogeny": {} if phylogeny else None, "spatial": {} if spatial else None}}
    )
    if phylogeny:
        assert "语言的谱系相似性" in result
    else:
        assert "语言的谱系相似性" not in result
    if spatial:
        assert "社会所在地的空间相似性" in result
    else:
        assert "社会所在地的空间相似性" not in result


def test_report_previews_whole_predictive_evidence_and_preserves_exact_fragments():
    from copy import deepcopy
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import ReportEvidence, render_narrative

    reference = "result:predictive"
    distribution = dict(median=0.47, interval=[0.42, 0.52], draws=["raw-draw-sentinel"])
    artifact = dict(
        tool="analysis.predictive",
        status="ok",
        result_ref=reference,
        data=dict(
            value=dict(
                input_id="actual-input",
                content_result_id="actual-result",
                kind="posterior",
                status="complete",
                value=dict(
                    draw_count=2000,
                    warnings=["actual-warning"],
                    joint_probability_draws=[["raw-matrix-sentinel"]],
                    groups=[dict(dimension="overall", event_fraction=distribution)],
                    extreme_probability_share=distribution,
                    probability_histogram=dict(counts_by_draw=[["raw-histogram-sentinel"]]),
                ),
            )
        ),
    )
    evidence = [
        ReportEvidence(reference=reference, tool="analysis.predictive", value=artifact),
        ReportEvidence(
            reference=reference + "#/data/value/value/groups/0/event_fraction",
            tool="analysis.predictive",
            value=distribution,
        ),
    ]
    answer = claim("Answer").model_copy(update={"evidence_refs": [reference]})
    materials = SimpleNamespace(
        narrative=ReportDraft(title="Report", answer=answer),
        evidence=evidence,
        research=SimpleNamespace(question="Question"),
        code_artifacts=[],
    )
    before = deepcopy(evidence)
    html = render_narrative(materials, {}, "today", "Appendix")
    assert "查看证据摘要" not in html and "查看原证据片段" not in html
    assert "actual-input" not in html and "actual-result" not in html
    assert "raw-matrix-sentinel" not in html and "raw-histogram-sentinel" not in html
    assert "raw-draw-sentinel" not in html
    assert reference not in html
    assert 'href="#report-evidence-' not in html
    assert evidence == before


@pytest.mark.parametrize("with_narrative", [False, True])
def test_narrative_uses_current_answer_without_repeating_request_or_old_records(with_narrative):
    from grammosaic.app.report_contracts import ReportMaterials
    from grammosaic.app.report_rendering import render_report
    from grammosaic.research.memory_contracts import MemoryEntry

    answer = claim("Current reviewed scientific answer").model_copy(update={"evidence_refs": []})
    materials = ReportMaterials(
        research=dict(
            id="research",
            title="Study",
            question="Delegation request with embedded draft JSON",
            notes="",
            version=1,
            bag=[],
        ),
        plans=[],
        analyses=[],
        records=[
            MemoryEntry(
                id="old-record",
                kind="researcher_note",
                text="Superseded interpretation",
                content="Superseded interpretation",
            )
        ],
        delegations=[],
        narrative=(
            ReportDraft(title="Scientific question", answer=answer) if with_narrative else None
        ),
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials, None, "owner")
    if with_narrative:
        assert "Scientific question" in report.html
        assert "Current reviewed scientific answer" in report.html
        assert "Delegation request with embedded draft JSON" not in report.html
        assert "Superseded interpretation" not in report.html
    else:
        assert "Delegation request with embedded draft JSON" in report.html
        assert "Superseded interpretation" in report.html
    assert materials.model_dump(mode="json") == before
    assert report.materials.records == materials.records
    assert report.materials.research.question == materials.research.question


def test_report_keeps_bibliography_and_real_result_targets_without_storage_dump():
    import re
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import ReportEvidence, render_narrative

    answer = claim("Saved scientific interpretation").model_copy(
        update={"evidence_refs": ["result:one", "paper:one", "unresolved#/field"]}
    )
    materials = SimpleNamespace(
        narrative=ReportDraft(title="Study", answer=answer),
        evidence=[
            ReportEvidence(
                reference="result:one",
                tool="analysis.result",
                binding={"analysis_result": "handle"},
            ),
            ReportEvidence(
                reference="paper:one",
                tool="literature.read",
                value={
                    "source": {
                        "authors": ["Researcher A"],
                        "title": "Original paper",
                        "year": 2024,
                        "doi": "10.1234/example",
                        "pdf_path": "/private/paper.pdf",
                        "sha256": "secret-hash",
                    },
                    "content": {"page_label": "17"},
                },
            ),
        ],
        analyses=[],
    )
    result = {
        "id": "handle",
        "value": {
            "input": {
                "sample": {"languages": 2, "societies": 3, "contributions": 3},
                "outcome": {"name": "Outcome", "event": {"label": "Present", "code_id": "1"}},
                "terms": [],
                "measurements": [],
                "specification": {"parameters": {"phylogeny": None, "spatial": None}},
            },
            "diagnostics": {"ok": True, "warnings": []},
            "loo": {"status": "uncomputed"},
        },
    }
    html = render_narrative(
        materials, {"handle": result}, "today", '<h3 id="report-result-1">Saved numbers</h3>'
    )
    for href in re.findall(r'href="#([^"]+)"', html):
        assert f'id="{href}"' in html
    assert "Researcher A" in html and "Original paper" in html and "2024" in html and "17" in html
    assert 'href="https://doi.org/10.1234/example"' in html
    assert "secret-hash" not in html and "/private/" not in html and "result:one" not in html
    assert "Synthetic evidence boundary." in html
    assert ">分析 1</a>" in html
    assert ">分析结果</a>" not in html
    assert 'aria-label="分析 1"' in html


@pytest.mark.parametrize("has_authored_limits", [False, True])
def test_structured_questions_follow_authored_limits_without_folding_numerical_warnings(
    has_authored_limits,
):
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.research.memory_contracts import MemoryEntry

    materials = SimpleNamespace(
        narrative=ReportDraft(
            title="Report",
            answer=claim("Authored answer"),
            limitations=[claim("Authored scientific discussion")] if has_authored_limits else [],
        ),
        evidence=[],
        analyses=[],
        code_artifacts=[],
        closure_record_id="closure",
        records=[
            MemoryEntry(
                id="closure",
                kind="decision",
                text="Closure body",
                closure_review=dict(
                    outcome="incomplete",
                    answer="Closure answer",
                    stop_reason="Stop reason",
                    remaining_uncertainties=["Remaining scientific uncertainty"],
                ),
            ),
            MemoryEntry(
                id="concern",
                kind="open_question",
                text="Concern body",
                concern=dict(
                    question="Scientific question",
                    why_it_matters="Scientific importance",
                    status="unavailable",
                    conclusion_impact="Conditional conclusion",
                    next_step_or_reason="Actual next step or limitation",
                ),
            ),
        ],
    )
    html = render_narrative(
        materials, {}, "today", "", warnings=["Actual numerical failure warning"]
    )
    assert "尚待处理的限制与问题（2条记录）" in html
    for field in (
        "Remaining scientific uncertainty",
        "Scientific question",
        "Scientific importance",
        "Conditional conclusion",
        "Actual next step or limitation",
        "暂无法解决",
    ):
        assert field in html
    assert "本次研究尚未完成；本报告为阶段性报告。" in html
    assert "Actual numerical failure warning" in html
    assert '<details class="research-questions"><summary>' in html
    disclosure = html.split('<details class="research-questions">', 1)[1].split("</details>")[0]
    assert "Remaining scientific uncertainty" in disclosure
    assert "Scientific question" in disclosure
    assert "Authored scientific discussion" not in disclosure
    assert "本次研究尚未完成" not in disclosure
    assert "Actual numerical failure warning" not in disclosure


def test_predictive_selection_uses_actual_saved_check_without_dummy_variable(monkeypatch):
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.app.reports import rendered_caption_delta

    monkeypatch.setattr("grammosaic.app.report_narrative.observed_limits", lambda *args: "")
    selection = ReportFigure(
        result_handle="result", kind="predictive", check_id="kind:spatial_disagreement",
        caption="Saved spatial check",
    )
    draft = ReportDraft(
        title="Study",
        answer=claim("Answer"),
        findings=[
            ReportFinding(
                title="Spatial reproduction",
                claim=claim("A spatial limitation"),
                figures=[selection],
            )
        ],
    )
    saved = dict(
        groups=[],
        checks=[
            dict(
                check_id="space:0",
                kind="spatial_disagreement",
                status="available",
                label="0–100 km",
                unit="disagreement_fraction",
                variable_id=None,
                definition="Saved weighted disagreement",
                support={"pair_weight_sum": 4},
                statistic=dict(
                    observed=0.4, median=0.2, interval=[0.1, 0.5], interval50=[0.15, 0.3]
                ),
            ),
            dict(
                check_id="category:0",
                kind="category_contrast",
                status="available",
                label="Unselected category",
                unit="rate_difference",
                variable_id="x",
                definition="Other",
                support={},
                statistic=dict(observed=0.3, median=0.1, interval=[0, 0.4], interval50=[0.05, 0.2]),
            ),
        ],
    )
    materials = SimpleNamespace(narrative=draft, evidence=[], analyses=[], code_artifacts=[])
    html = render_narrative(
        materials,
        {"result": {"id": "result"}},
        "today",
        "",
        predictive_figures={"result": {"posterior": saved}},
    )
    assert "0–100 km" in html and "Saved weighted disagreement" in html
    assert "打开原分析结果" in html
    assert "Unselected category" not in html and "[15, 30]" in html and "[10, 50]" in html
    revised_caption = "Saved spatial check for 0–100 km"
    draft.findings[0].figures[0].caption = revised_caption
    revised = render_narrative(
        materials,
        {"result": {"id": "result"}},
        "tomorrow",
        "",
        predictive_figures={"result": {"posterior": saved}},
    )
    caption_before = "Saved spatial check"
    assert '<p class="figure-caption">Saved spatial check</p>' in html
    assert rendered_caption_delta(
        html, "today", revised, "tomorrow", caption_before, revised_caption
    ) == {"rendered_before": caption_before, "rendered_after": revised_caption}
    changed_support = revised.replace("Saved weighted disagreement", "Different support")
    assert rendered_caption_delta(
        html, "today", changed_support, "tomorrow", caption_before, revised_caption
    ) is None
    saved["checks"][0].update(
        status="unavailable", statistic=None, unavailable_reason="No frozen coordinates"
    )
    html = render_narrative(
        materials,
        {"result": {"id": "result"}},
        "today",
        "",
        predictive_figures={"result": {"posterior": saved}},
    )
    assert "No frozen coordinates" in html and "未覆盖检查" in html
    with pytest.raises(ValidationError):
        ReportFigure(result_handle="result", kind="probability")


def test_predictive_series_for_two_variables_keep_distinct_figures(monkeypatch):
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative

    monkeypatch.setattr("grammosaic.app.report_narrative.observed_limits", lambda *args: "")
    figures = [
        ReportFigure(
            result_handle="result",
            kind="predictive",
            check_id="kind:continuous_bin",
            variable_id=variable,
        )
        for variable in ("Population", "Richness")
    ]
    draft = ReportDraft(
        title="Study",
        answer=claim("Answer"),
        findings=[
            ReportFinding(
                title="Two relationships", claim=claim("Different variables"), figures=figures
            )
        ],
    )
    saved = dict(
        groups=[],
        kind="posterior",
        draw_count=2000,
        checks=[
            dict(
                check_id=f"continuous_bin:{variable}:0",
                kind="continuous_bin",
                status="available",
                label=variable,
                variable_id=variable,
                unit="event_fraction",
                definition="Fixed X bins",
                support={"lower": 0, "upper": 1},
                statistic=dict(
                    observed=0.4, median=0.3, interval=[0.1, 0.6], interval50=[0.2, 0.5]
                ),
            )
            for variable in ("Population", "Richness")
        ],
    )
    html = render_narrative(
        SimpleNamespace(narrative=draft, evidence=[], analyses=[], code_artifacts=[]),
        {"result": {"id": "result"}},
        "today",
        "",
        predictive_figures={"result": {"posterior": saved}},
    )
    assert 'id="report-figure-1"' in html and 'id="report-figure-2"' in html
    assert "Population" in html and "Richness" in html


@pytest.mark.parametrize("authored", [False, True])
def test_generic_causal_notice_defers_to_authored_limitations(monkeypatch, authored):
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative

    materials = SimpleNamespace(
        narrative=ReportDraft(
            title="Report",
            answer=claim("Answer"),
            limitations=[claim("Authored scope and causal limits")] if authored else [],
        ),
        evidence=[],
        analyses=[],
        code_artifacts=[],
    )
    results = {
        "handle": {
            "value": {
                "diagnostics": {"ok": False, "warnings": ["Concrete numerical risk"]},
                "loo": {"status": "uncomputed"},
            }
        }
    }
    html = render_narrative(materials, results, "today", "")
    assert ("不能直接解释为因果关系" in html) is not authored
    assert "Concrete numerical risk" in html
    assert "存在未通过数值检查的结果" in html


def test_selected_figures_identify_analysis_and_actual_sample(monkeypatch):
    from types import SimpleNamespace as NS

    from grammosaic.app.report_narrative import render_narrative

    monkeypatch.setattr(
        "grammosaic.app.report_figures.render_figure",
        lambda *args: "<figure>Saved numbers</figure>",
    )
    results = {
        handle: dict(
            id=handle,
            value=dict(
                input=dict(sample=dict(languages=count, contributions=count + 10)),
                diagnostics=dict(ok=True, warnings=[]),
                loo=dict(status="uncomputed"),
            ),
        )
        for handle, count in (("main", 575), ("adjusted", 543))
    }
    figures = [
        ReportFigure(
            result_handle=handle,
            variable_id="same-measurement",
            kind="probability",
            caption="Author <caption>",
        )
        for handle in results
    ]
    materials = NS(
        narrative=ReportDraft(
            title="Study",
            answer=claim("Answer"),
            findings=[ReportFinding(title="Comparison", claim=claim("Finding"), figures=figures)],
        ),
        evidence=[],
        code_artifacts=[],
        records=[],
        analyses=[
            NS(plan=NS(workspace_plan=NS(title=title)), jobs=[NS(result_handle=handle)])
            for handle, title in (("main", "Main analysis"), ("adjusted", "Adjusted analysis"))
        ],
    )
    html = render_narrative(materials, results, "today", "Original technical numbers")
    assert "来源：Main analysis；实际样本：575种语言、585条社会贡献记录。" in html
    assert "来源：Adjusted analysis；实际样本：543种语言、553条社会贡献记录。" in html
    assert html.count("Author &lt;caption&gt;") == 2
    assert 'class="sample-card"' not in html
    assert "Original technical numbers" in html


def test_failed_diagnostics_are_signposted_while_warning_details_are_collapsed():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative

    materials = SimpleNamespace(
        narrative=ReportDraft(title="Study", answer=claim("Answer")),
        evidence=[],
        analyses=[],
        code_artifacts=[],
    )
    results = {
        "handle": {
            "value": {
                "diagnostics": {"ok": False, "warnings": ["Exact failed convergence"]},
                "loo": {"status": "uncomputed"},
            }
        }
    }
    html = render_narrative(materials, results, "today", "Saved numerical table")
    assert (
        '<details class="observed-limits"><summary>'
        "计算详情：存在未通过数值检查的结果，请核对后解释</summary>"
    ) in html
    warning = html.split('<details class="observed-limits">', 1)[1].split("</details>", 1)[0]
    assert "Exact failed convergence" in warning
    assert "Saved numerical table" in html


@pytest.mark.parametrize("state", ["failed", "stopped", "running", "not_computed"])
def test_predictive_status_signposts_incomplete_checks_without_warning_text(state):
    from types import SimpleNamespace as NS

    from grammosaic.app.report_narrative import observed_limits

    materials = NS(
        analyses=[
            NS(
                jobs=[
                    NS(
                        predictive=NS(
                            prior=state,
                            posterior="available",
                            errors={"prior": "Saved failure reason"},
                        )
                    )
                ]
            )
        ]
    )
    results = {
        "result": {
            "value": {
                "diagnostics": {"ok": True, "warnings": []},
                "loo": {"status": "uncomputed"},
            }
        }
    }
    html = observed_limits(results, (), materials)
    assert "<summary>计算详情：存在失败或未完成的预测检查，请核对后解释</summary>" in html
    assert "Saved failure reason" in html


def test_figure_source_does_not_invent_a_missing_analysis_name():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import figure_source

    source = figure_source(
        SimpleNamespace(analyses=[]),
        dict(
            id="saved-result",
            value=dict(input=dict(sample=dict(languages=543, contributions=600))),
        ),
    )
    assert source == "来源：分析名称未保存；实际样本：543种语言、600条社会贡献记录。"


def test_result_figure_reuse_ignores_caption_but_retains_category_labels(monkeypatch):
    from types import SimpleNamespace as NS

    from grammosaic.app.report_narrative import render_narrative

    monkeypatch.setattr(
        "grammosaic.app.report_figures.render_figure",
        lambda *args: "<figure>Saved estimates</figure>",
    )
    base = dict(result_handle="saved", variable_id="x", kind="probability")
    selections = [
        ReportFigure(**base, caption="First explanation"),
        ReportFigure(**base, caption="Another explanation"),
        ReportFigure(**base, category_labels=[dict(code_id="A", label="Authored category")]),
    ]
    materials = NS(
        narrative=ReportDraft(
            title="Study",
            answer=claim("Answer"),
            findings=[
                ReportFinding(title="Finding", claim=claim("Finding"), figures=selections),
            ],
        ),
        evidence=[],
        analyses=[],
        code_artifacts=[],
    )
    results = {
        "saved": dict(
            id="saved",
            value=dict(
                input=dict(sample=dict(languages=10, contributions=12)),
                diagnostics=dict(ok=True, warnings=[]),
                loo=dict(status="uncomputed"),
            ),
        )
    }
    html = render_narrative(materials, results, "today", "")
    assert html.count("<figure>") == 2
    assert 'data-report-target="report-figure-1">图 1</a>' in html
    assert 'id="report-figure-2"' in html
    assert 'id="report-figure-3"' not in html


def test_internal_navigation_returns_to_each_occurrence_and_marks_missing_targets():
    import re

    from grammosaic.app.report_narrative import report_navigation

    html = report_navigation(
        '<p>First <a href="#report-result-1">分析 1</a></p>'
        '<p>Second <a href="#report-result-1">分析 1</a></p>'
        '<p><a href="#missing">Required evidence</a></p>'
        "<details><summary>Technical details</summary>"
        '<details><summary>Model</summary><h3 id="report-result-1">分析 1 · Model</h3>'
        "</details></details>"
    )
    assert 'id="report-citation-1" href="#report-location-1"' in html
    assert 'id="report-citation-2" href="#report-location-2"' in html
    assert 'href="#report-citation-1">返回正文</a>' in html
    assert 'href="#report-citation-2">返回正文</a>' in html
    assert 'href="#missing"' not in html
    assert "Required evidence（定位未收录）" in html
    for target in re.findall(r'href="#([^"]+)"', html):
        assert f'id="{target}"' in html
    assert "<details open" not in html


def test_missing_saved_analysis_target_is_visible_without_broken_anchor():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import ReportEvidence, render_narrative

    answer = claim("Interpretation").model_copy(update={"evidence_refs": ["saved"]})
    materials = SimpleNamespace(
        narrative=ReportDraft(title="Study", answer=answer),
        evidence=[
            ReportEvidence(
                reference="saved", tool="analysis.result", binding={"analysis_result": "result"}
            )
        ],
        analyses=[],
        code_artifacts=[],
    )
    result = dict(
        id="result",
        value=dict(diagnostics=dict(ok=True, warnings=[]), loo=dict(status="uncomputed")),
    )
    html = render_narrative(materials, {"result": result}, "today", "")
    assert 'href="#report-result-1"' not in html
    assert "分析 1（定位未收录）" in html
    assert "请核对原研究记录" not in html
    assert "Interpretation" in html


def test_internal_evidence_without_report_representation_adds_no_reader_warning():
    from grammosaic.app.report_narrative import claim_html

    saved_claim = claim("Scientific statement").model_copy(
        update={"evidence_refs": ["memory:review", "worker:observation", "code:run"]}
    )
    before = saved_claim.model_dump(mode="json")
    html = claim_html(saved_claim, {})
    assert "Scientific statement" in html
    assert "citation-unavailable" not in html
    assert "evidence-links" not in html
    assert "请核对原研究记录" not in html
    assert saved_claim.model_dump(mode="json") == before


def test_navigation_return_ids_do_not_collide_with_saved_html_ids():
    from grammosaic.app.report_narrative import report_navigation

    html = report_navigation(
        '<p id="report-citation-1">Existing saved HTML</p>'
        '<a href="#report-figure-1">图 1</a>'
        '<div data-id="report-figure-1">Unrelated metadata</div>'
        '<div id="report-figure-1">Saved figure</div>'
    )
    assert html.count(' id="report-citation-1"') == 1
    assert 'id="report-citation-2" href="#report-location-2"' in html
    assert 'href="#report-citation-2">返回正文</a>' in html
    assert '<div data-id="report-figure-1">Unrelated metadata</div>' in html


def test_literature_links_map_each_receipt_to_its_actual_distinct_works():
    import re
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import ReportEvidence, render_narrative

    first = dict(work_id="first", title="First paper", authors=["Author"])
    second = dict(work_id="second", title="Second paper")
    answer = claim("First passage").model_copy(update={"evidence_refs": ["read:first"]})
    introduction = claim("Second passage").model_copy(update={"evidence_refs": ["read:again"]})
    process = claim("Search context").model_copy(update={"evidence_refs": ["search"]})
    materials = SimpleNamespace(
        narrative=ReportDraft(
            title="Study", answer=answer, introduction=[introduction], process=[process]
        ),
        evidence=[
            ReportEvidence(
                reference="read:first",
                tool="literature.read",
                value=dict(source=first, location=dict(page_label="17")),
            ),
            ReportEvidence(
                reference="read:again",
                tool="literature.read",
                value=dict(source=first, location=dict(page_label="23")),
            ),
            ReportEvidence(
                reference="search",
                tool="literature.search",
                value=dict(items=[dict(source=first), dict(source=second)]),
            ),
        ],
        analyses=[],
        code_artifacts=[],
    )
    before = [item.model_dump(mode="json") for item in materials.evidence]
    html = render_narrative(materials, {}, "today", "")
    assert html.count('id="report-source-1"') == 1
    assert html.count('id="report-source-2"') == 1
    assert html.count('data-report-target="report-source-1"') == 3
    assert html.count('data-report-target="report-source-2"') == 1
    assert html.count("First paper") == 1
    assert html.count("Second paper") == 1
    first_claim = re.search(r"<p>First passage .*?</p>", html)[0]
    second_claim = re.search(r"<p>Second passage .*?</p>", html)[0]
    search_claim = re.search(r"<p>Search context .*?</p>", html)[0]
    assert "文献 1（页码：17）" in first_claim and "页码：23" not in first_claim
    assert "文献 1（页码：23）" in second_claim and "页码：17" not in second_claim
    assert "页码：" not in search_claim
    for target in re.findall(r'href="#([^"]+)"', html):
        assert f'id="{target}"' in html
    assert [item.model_dump(mode="json") for item in materials.evidence] == before


def test_only_targeted_citation_return_control_is_visible_by_default_css():
    from grammosaic.app.report_narrative import NARRATIVE_STYLE, report_navigation

    html = report_navigation(
        '<a href="#report-result-1">分析 1</a>'
        '<a href="#report-result-1">分析 1</a>'
        '<h3 id="report-result-1">分析 1 · Saved analysis</h3>'
    )
    assert 'id="report-location-1" class="citation-location" tabindex="-1"' in html
    assert 'id="report-location-2" class="citation-location" tabindex="-1"' in html
    assert html.count('class="citation-return"') == 2
    assert "返回引用" not in html
    assert ".citation-return{display:none;" in NARRATIVE_STYLE
    assert ".citation-location:target+.citation-return{display:inline}" in NARRATIVE_STYLE
    assert "[id]:has(>.citation-location:target)" in NARRATIVE_STYLE
    assert 'id="report-result-1"' in html


def test_frozen_comparisons_resolve_by_record_and_index_at_the_point_of_use():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import ReportContentError, render_narrative

    record = SimpleNamespace(
        id="finding",
        status="active", action="note", concern=None,
        key_comparisons=[
            SimpleNamespace(caption="全样本 · 0/14 − 4/61"),
            SimpleNamespace(caption="另一组 <后置> · 0/14 − 4/47"),
        ],
    )
    draft = ReportDraft(
        title="研究",
        answer={
            **claim("两组的差异需要结合样本解释。").model_dump(),
            "comparison_refs": [{"record_id": "finding", "comparison_index": 1}],
        },
    )
    materials = SimpleNamespace(
        narrative=draft, evidence=[], analyses=[], code_artifacts=[], records=[record]
    )
    assert draft.judgment_record_ids() == {"finding"}
    html = render_narrative(materials, {}, "today", "")
    assert "另一组 &lt;后置&gt; · 0/14 − 4/47" in html
    assert "4/61" not in html
    record.key_comparisons.pop()
    with pytest.raises(ReportContentError, match=r"finding\[1\]"):
        render_narrative(materials, {}, "today", "")


def test_shared_comparison_used_as_history_in_a_caption_and_current_in_the_answer():
    from types import SimpleNamespace

    from grammosaic.app.report_judgments import bind_citations, check_current, judgment_updates
    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.errors import InvalidInputError

    def position(key, state):
        return SimpleNamespace(
            question_id=key,
            question=key,
            status=state,
            scope_limit=None,
            decision_id="event-" + key,
            reason="撤回的是组内解释。",
            successor=None,
            causes=[],
        )

    finding = SimpleNamespace(
        id="finding",
        title="组间差异",
        record_type="finding",
        status="active",
        summary="两组的总体差异",
        action="note",
        concern=None,
        superseded_by=None,
        closure_review=None,
        question_uses=[position("pooled", "current"), position("within", "history")],
        key_comparisons=[SimpleNamespace(caption="母系组 19/21，父系组 29/63。", scope="全部配对")],
    )
    original = dict(record_id="finding", comparison_index=0)
    draft = ReportDraft(
        title="两种比较",
        answer={
            **claim("总体有差异。").model_dump(),
            "comparison_refs": [original],
            "judgment_uses": [dict(record_id="finding", question_id="pooled")],
        },
        findings=[
            dict(
                title="组内解释",
                claim=claim("组内资料有限。").model_dump(),
                artifacts=[
                    dict(
                        run_id="run",
                        name="display.svg",
                        caption="早期的解释",
                        comparison_refs=[original],
                        judgment_uses=[dict(record_id="finding", question_id="within")],
                    )
                ],
            )
        ],
    )
    materials = SimpleNamespace(
        narrative=draft,
        evidence=[],
        analyses=[],
        records=[finding],
        code_artifacts=[
            dict(
                run_id="run",
                name="display.svg",
                media_type="image/svg+xml",
                content_base64="PHN2Zy8+",
            )
        ],
    )
    with pytest.raises(InvalidInputError, match=r"findings\[0\]\.artifacts\[0\].*withdrawn"):
        check_current(bind_citations(draft, materials), [finding])
    draft.findings[0].artifacts[0].judgment_uses[0].use = "historical"
    materials.judgment_citations = bind_citations(draft, materials)
    check_current(materials.judgment_citations, [finding])
    (note,) = judgment_updates(materials.judgment_citations, [finding]).values()
    assert note.retired and note.historical and note.claim_path == "findings[0].artifacts[0]"
    html = render_narrative(materials, {}, "today", "")
    assert html.count("回顾当时的判断") == 1
    assert html.count("查看比较依据（全部配对）") == 2
    assert 'data-citation-key="findings[0].artifacts[0]:finding"' in html
    assert 'data-citation-key="answer:finding"' in html
    assert "research-limitations" not in html and "research-process" not in html
    assert html.index("回顾当时的判断") < html.index("早期的解释")
