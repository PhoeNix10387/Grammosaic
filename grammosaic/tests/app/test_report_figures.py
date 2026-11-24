# ruff: noqa: F811
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.report_figures import render_figure
from grammosaic.research.visual_style import EFFECT, PLOT, PREDICTIVE, category_color
from tests.fixtures.report_figures import posterior, result, select  # noqa: F401


@pytest.mark.parametrize("kind", ["probability", "probability_difference"])
@pytest.mark.parametrize("continuous", [False, True])
def test_product_wide_notes_match_selected_figure_without_losing_other_warnings(kind, continuous):
    from grammosaic.app.report_figures import _probability_details

    original = [
        "人工设置全部社会类别可能产生稀疏或未观察的组合；未更改默认参照。",
        "原对比ESS不适用于这些概率差；连续曲线仅限实际观察范围。",
        "区间为逐项95%等尾后验区间，含INLA联合后验近似，不是同时区间。",
        "Saved support warning for this study.",
    ]
    before = list(original)
    text = " ".join(_probability_details(original, kind=kind, continuous=continuous))
    assert ("稀疏或未观察" in text) is (not continuous)
    assert ("连续变量关系" in text) is continuous
    assert ("ESS" in text) is (kind == "probability_difference")
    assert "未更改默认参照" not in text
    assert original[2] in text and original[3] in text
    assert original == before


def test_category_export_does_not_inherit_continuous_curve_boilerplate(result):
    from grammosaic.app.report_figures import render_figure
    from grammosaic.assistant.workflows.report_reading import report_figures

    result["value"]["category_probabilities"]["result"]["limitations"] = [
        "人工设置全部社会类别可能产生稀疏或未观察的组合；未更改默认参照。",
        "原对比ESS不适用于这些概率差；连续曲线仅限实际观察范围。",
        "Custom scientific limitation remains.",
    ]
    html = render_figure(result, dict(
        result_handle="handle", variable_id="x", kind="probability", estimand="overall"
    ))
    reading = str(report_figures(html))
    assert "稀疏或未观察" in reading
    assert "Custom scientific limitation remains." in reading
    assert "连续曲线" not in reading and "未更改默认参照" not in reading
    assert "ESS" not in reading






def test_outcome_titles_source_event_definition_and_precision_preserve_saved_data(result):
    outcome = result["value"]["input"]["outcome"]
    outcome.update(variable_id="grambank:GB051", name="名词复数标记")
    outcome["event"] = dict(code_id="1", label="1", definition="存在能产的复数标记")
    result["value"]["category_probabilities"]["result"]["categories"][0]["posterior"] = posterior(
        0.123456789, 0.234567891, 0.345678912
    )
    before = deepcopy(result)
    html = render_figure(result, select())
    visible, details = html.split("<details>", 1)
    assert "<figcaption>名词复数标记 · 变量&lt;script&gt; · 整体关系" in visible
    assert "事件：名词复数标记（存在能产的复数标记）" in visible
    assert "grambank:GB051" in details and "事件原类别：1；编码：1" in details
    assert '<span title="23.4567891">23.457</span>' in details
    assert result == before


def test_authored_title_event_label_escaped_and_source_identity_kept(result):
    result["value"]["input"]["outcome"]["event"] = dict(code_id="0", label="0")
    html = render_figure(result, select())
    assert "事件：响应（源类别编码 0）" in html
    html = render_figure(result, {**select(), "title": "复数 <标记>", "event_label": "未见 <标记>"})
    assert "<figcaption>复数 &lt;标记&gt;</figcaption>" in html
    assert "事件：未见 &lt;标记&gt;。" in html
    assert "事件：响应（未见" not in html
    assert "事件原类别：0；编码：0" in html
    assert "<标记>" not in html


def test_display_precision_preserves_tiny_nonzero_and_full_numeric_input():
    from grammosaic.app.report_figures import _exact, _number

    assert _number(60.12345678) == "60.123"
    assert _number(-0.00000012345) == "-1.235e-07"
    assert _number(0) == "0"
    assert _number(123456789.123456) == "123456789.123"
    assert 'title="1.2345e-07"' in _exact(0.00000012345)


def test_category_names_directions_escape_identity_and_no_mutation(result):
    before = deepcopy(result)
    html = render_figure(result, select("probability_difference"))
    assert "甲类 → 乙类" in html and "乙类 → 甲类" in html
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "百分点" in html and "共同支持有限" in html
    assert "输入 input" not in html and "内容结果 content" not in html
    assert "<title>" in html and "<desc>" in html and "<details>" in html
    assert result == before
    html = render_figure(result, select())
    assert "<td>20</td>" in html and "<td>90</td>" not in html


def test_category_explanations_keep_original_identities_and_system_figure_meaning(result):
    before = deepcopy(result)
    html = render_figure(
        result,
        {
            **select("probability_difference"),
            "category_labels": [{"code_id": "a", "label": "甲类的中文解释"}],
        },
    )
    visible, details = html.split("<details>", 1)
    assert "甲类的中文解释 → 乙类" in html
    assert "概率差（百分点；列减行）" in visible
    assert "共同参照" in visible and "不是原属于各类别" in visible
    assert "变量&lt;script&gt; · 整体关系" in visible and "<script>" not in html
    assert "<td>甲类</td><td>a</td>" in details
    assert "<td>10</td>" in details and "[-10, 30]" in details
    assert result == before


def test_figure_reading_uses_rendered_direction_scale_and_original_result(result):
    before = deepcopy(result)
    selection = select("probability_difference")
    html = render_figure(result, selection)
    assert "概率差（百分点；列减行）" in html
    assert "概率差为列减行" in html
    assert "共同参照" in html
    assert "<td>10</td>" in html and "[-10, 30]" in html
    assert "后验中位数" in html and "逐项95%等尾后验区间" in html
    assert result == before


@pytest.mark.parametrize("codes", [["missing"], ["a", "a"]])
def test_authored_labels_reject_unknown_and_duplicate_original_codes(result, codes):
    with pytest.raises(ValueError, match="code ID"):
        render_figure(
            result,
            {
                **select(),
                "category_labels": [{"code_id": code, "label": "解释"} for code in codes],
            },
        )


def test_continuous_range_units_and_exact_level(result):
    product = result["value"]["category_probabilities"]["result"]
    curve = dict(
        variable_id="x",
        estimand="within_family",
        unit="年",
        observed_min=-5,
        observed_max=20,
        q25=1,
        q75=4,
        fixed_conditions="固定语系均值",
        reference_language_keys=["language:first", "language:second"],
        unavailable_reason=None,
        points=[
            dict(value=0, posterior=posterior(0.1, 0.2, 0.3)),
            dict(value=5, posterior=posterior(0.3, 0.4, 0.5)),
        ],
        difference=posterior(0.1, 0.2, 0.3),
        difference_reason=None,
    )
    product["continuous"] = [
        dict(curve, variable_id="other"),
        dict(curve, estimand="between_family", unit="错误单位"),
        curve,
    ]
    html = render_figure(result, select(estimand="within_family"))
    assert "观察范围 [-5, 20] 年" in html and "显示范围 [0, 5] 年" in html
    assert "固定语系均值" in html and "错误单位" not in html and "<polygon" in html
    assert 'fill="#236b66" fill-opacity="0.12"' in html
    assert 'd="M226.00,310 v5 H604.00 v-5"' in html
    assert html.count("<circle") == 2
    assert "实线为后验中位数，阴影为逐点95%等尾后验区间" in html
    assert "不是整条曲线的同时区间" in html
    assert "以此曲线保存的2种参照语言等权为参照" in html
    assert "<figcaption>响应 · 变量&lt;script&gt; · 语系内部" in html
    assert "点为后验中位数" not in html
    assert 'font-size="12">测量值（年）</text></svg>' in html
    assert '<text x="65" y="30" font-size="12">事件概率（%）</text>' in html
    html = render_figure(result, select("probability_difference", "within_family"))
    assert "Q25 → Q75：1 → 4 年" in html
    assert "固定语系均值" in html
    assert "[10, 30]" in html


def test_saved_relationship_and_missing_design_support(result):
    result["value"]["family_decomposition"] = dict(
        focal_variable_id="x",
        conditioning="冻结条件",
        contrasts=[
            dict(
                estimand="between_minus_within",
                from_code_id="a",
                to_code_id="b",
                odds_ratio=posterior(0.5, 1, 2),
                identified_by_design=False,
                has_focal_direction_support=False,
                information_reason="无组内变化",
            )
        ],
    )
    html = render_figure(result, select("relationship", "between_minus_within"))
    assert "OR 之比" in html and "无组内变化" in html and "不是具体语系差或概率" in html
    assert "<td>1</td>" in html and "[0.5, 2]" in html


@pytest.mark.parametrize("change", ["level", "identity", "missing", "nonfinite"])
def test_unsupported_and_incomplete_fail_explicitly(result, change):
    selection = select()
    if change == "level":
        selection["estimand"] = "within_family"
    elif change == "identity":
        result["value"]["category_probabilities"]["result"]["result_id"] = "wrong"
    elif change == "missing":
        result["value"]["category_probabilities"]["result"]["categories"] = []
    else:
        result["value"]["category_probabilities"]["result"]["categories"][0]["posterior"][
            "median"
        ] = float("nan")
    with pytest.raises(ValueError):
        render_figure(result, selection)


def test_overall_relationship_uses_saved_or_and_direction(result):
    result["value"]["contrasts"] = [
        dict(
            definition=dict(
                variable_id="x",
                kind="category_comparison",
                denominator_code_id="b",
                numerator_code_id="a",
                identified_by_fixed_design=False,
            ),
            odds_ratio=posterior(0.2, 0.7, 1.3),
        )
    ]
    html = render_figure(result, select("relationship"))
    assert "乙类 → 甲类" in html and "无关联 = 1" in html
    assert "<td>0.7</td>" in html and "缺少固定设计观察支持" in html


def test_readable_caption_details_axis_and_wrapped_labels(result):
    from xml.etree import ElementTree as ET

    result["value"]["input"]["terms"][0]["levels"][0]["label"] = "长类别名称" * 15
    html = render_figure(result, select())
    visible, folded = html.split("<details>", 1)
    assert "同一批纳入语言" in visible and "其他变量与原背景条件" in visible
    assert "logistic" not in visible and "logistic" in folded
    assert "原结果 handle" not in visible and "内容结果 content" not in folded
    assert "谱系／社会空间背景" not in html
    assert '<tspan x="20"' in html and html.count("<tspan") >= 3
    assert ">100</text>" in html
    assert html.count(">0</text>") == 1
    svg = ET.fromstring(html[html.index("<svg") : html.index("</svg>") + len("</svg>")])
    ns = "{http://www.w3.org/2000/svg}"
    ticks = [
        e
        for e in svg.iter(ns + "text")
        if e.get("y") == str(int(svg.get("viewBox").split()[-1]) - 25)
    ]
    assert [tick.text for tick in ticks] == ["0", "25", "50", "75", "100"]
    guides = [e for e in svg.iter(ns + "line") if e.get("stroke") == PLOT["grid"]]
    assert [guide.get("x1") for guide in guides] == [tick.get("x") for tick in ticks]
    assert [guide.get("x1") for guide in guides] == [
        "300.00",
        "407.50",
        "515.00",
        "622.50",
        "730.00",
    ]
    assert 'viewBox="0 0 800 138"' not in html
    assert "共同支持有限" not in visible and "共同支持有限" in folded


def test_detailed_conditions_are_folded(result):
    result["value"]["family_decomposition"] = dict(
        focal_variable_id="x",
        conditioning="Frozen detailed background conditions",
        contrasts=[
            dict(
                estimand="within_family",
                from_code_id="a",
                to_code_id="b",
                odds_ratio=posterior(0.5, 1, 2),
                identified_by_design=True,
                has_focal_direction_support=True,
            )
        ],
    )
    html = render_figure(result, select("relationship", "within_family"))
    visible, folded = html.split("<details>", 1)
    assert "Frozen detailed" not in visible and "Frozen detailed" in folded
    assert "优势比 OR" in visible


def test_report_reuses_identical_figures_with_links_and_preserves_result_identity(result):
    from grammosaic.app.report_narrative import ReportDraft, render_narrative

    value = result["value"]
    value["input"].update(
        sample=dict(languages=10, societies=12, contributions=12),
        specification=dict(parameters=dict(phylogeny=None, spatial=None)),
    )
    value["input"]["measurements"][0]["database"] = "synthetic"
    value.update(diagnostics=dict(ok=True, warnings=[]), loo=dict(status="not_requested"))
    other = deepcopy(result)
    other["id"] = "another-handle"
    selections = [select(), select("probability_difference")]

    def claim(text):
        return dict(text=text, basis="inference", evidence_refs=[], qualification="Synthetic")

    draft = ReportDraft.model_validate(
        dict(
            title="Report",
            answer=claim("Answer"),
            findings=[
                dict(title="First", claim=claim("First"), figures=selections),
                dict(
                    title="Second",
                    claim=claim("Second"),
                    figures=[*selections, {**select(), "result_handle": "another-handle"}],
                ),
            ],
        )
    )
    materials = SimpleNamespace(
        narrative=draft, evidence=[], research=SimpleNamespace(question="Question"), analyses=[]
    )
    before = deepcopy(result)
    html = render_narrative(
        materials, {"handle": result, "another-handle": other}, "today", "Appendix"
    )
    assert html.count("<figure>") == 3
    assert html.count('id="report-figure-1"') == 1
    assert 'data-report-target="report-figure-1">图 1</a>' in html
    assert 'data-report-target="report-figure-2">图 2</a>' in html
    assert 'id="report-figure-3"' in html
    assert "原结果 another-handle" not in html
    assert "<dt>社会</dt>" not in html
    assert "实际样本：10种语言、12条社会贡献记录" in html
    assert "<p>响应：事件</p>" not in html
    assert "甲类 → 乙类" in html and "乙类 → 甲类" in html
    assert html.count("<td>20</td>") == 2
    assert result == before


def test_report_numbers_native_model_and_domain_figures_in_one_reading_order(result):
    import base64
    import re

    from grammosaic.app.report_narrative import ReportDraft, render_narrative

    result["value"]["input"].update(
        sample=dict(languages=10, societies=12, contributions=12),
        specification=dict(parameters=dict(phylogeny=None, spatial=None)),
    )
    result["value"]["input"]["measurements"][0]["database"] = "synthetic"
    result["value"].update(
        diagnostics=dict(ok=True, warnings=[]),
        loo=dict(status="not_requested"),
    )
    claim = dict(text="Saved observation", basis="inference", evidence_refs=[], qualification="")
    native = dict(run_id="saved-run", name="chart.view.json", caption="Native chart")
    domain = dict(visualization_id="saved-domain", reading="map", caption="Domain map")
    draft = ReportDraft.model_validate(
        dict(
            title="Mixed figures",
            answer=claim,
            findings=[
                dict(
                    title="Description",
                    claim=claim,
                    artifacts=[
                        dict(run_id="saved-run", name="table.csv", caption="Supporting file"),
                        native,
                    ],
                ),
                dict(
                    title="Model and geography",
                    claim=claim,
                    figures=[select()],
                    visualizations=[domain],
                ),
                dict(
                    title="Return to these figures",
                    claim=claim,
                    figures=[select(), select("probability_difference")],
                    artifacts=[native],
                    visualizations=[domain],
                ),
            ],
        )
    )
    svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"/>').decode()
    data = dict(
        run_id="saved-run",
        name="table.csv",
        columns=["category", "value"],
        row_indices=[0],
        rows=[["A", "0.125"]],
    )
    artifacts = [
        dict(
            run_id="saved-run",
            name="table.csv",
            media_type="text/csv",
            content_base64=base64.b64encode(b"category,value\nA,0.125\n").decode(),
        ),
        dict(
            run_id="saved-run",
            name="chart.view.json",
            media_type="image/svg+xml",
            content_base64=svg,
            chart_data_key="source",
            chart_data=data,
            view_manifest=dict(chart=dict(x="category", y="value", y_label="Saved probability")),
        ),
        dict(
            name="Saved domain",
            media_type="image/svg+xml",
            content_base64=svg,
            visualization_key=draft.findings[1]
            .visualizations[0]
            .model_dump_json(exclude={"caption"}),
        ),
    ]
    html = render_narrative(
        SimpleNamespace(
            narrative=draft,
            evidence=[],
            analyses=[],
            code_artifacts=artifacts,
        ),
        {"handle": result},
        "today",
        "",
    )
    assert re.findall(r'id="report-figure-(\d+)"', html) == ["1", "2", "3", "4"]
    assert html.count('<p class="figure-number">') == html.count("<figure>") == 4
    for number in (1, 2, 3):
        assert f'data-report-target="report-figure-{number}">图 {number}</a>' in html
    assert html.index("Supporting file") < html.index('id="report-figure-1"')
    assert html.index('id="report-figure-1"') < html.index("Native chart")
    assert html.index("Native chart") < html.index('id="report-figure-2"')
    assert html.index('id="report-figure-2"') < html.index('id="report-figure-3"')
    assert html.index('id="report-figure-3"') < html.index("Domain map")
    assert html.index("Domain map") < html.index('id="report-figure-4"')
    assert html.count("下载实际绘图数据 CSV</a>") == 1


def test_matrix_preserves_independent_reverse_intervals_and_missing_cells(result):
    product = result["value"]["category_probabilities"]["result"]
    product["differences"][1]["posterior"] = posterior(-0.876543219876, -0.123456789123, -0.02)
    html = render_figure(result, select("probability_difference"))
    assert 'text-anchor="middle" font-size="11"><title>甲类</title>' in html
    assert "行：参照类别" in html and "列：比较类别" in html
    assert "分母" not in html and "分子" not in html
    assert "乙类 → 甲类：中位数 -12.3456789123" in html
    assert "95%区间 [-87.6543219876, -2.0]" in html
    assert "甲类 → 甲类：同一类别，不作类别间比较" in html
    assert "甲类 → 甲类：没有保存估计" not in html
    assert "不是显著性判决" in html
    assert "● 95%区间不包含 0" in html
    before, rest = html.split("<svg", 1)
    _, after = rest.split("</svg>", 1)
    assert "行：参照类别；列：比较类别；概率差为列减行。" in before
    assert "● 95%区间不包含 0" in before
    assert html.count("● 95%区间不包含 0") == 1
    assert "不是显著性判决" not in after
    forward = rest.split("<g><title>甲类 → 乙类：中位数", 1)[1].split("</g>", 1)[0]
    reverse = rest.split("<g><title>乙类 → 甲类：中位数", 1)[1].split("</g>", 1)[0]
    assert "<circle" not in forward
    assert "<circle" in reverse
    assert f'fill="{EFFECT["positive"]}"' in forward
    assert f'fill="{EFFECT["negative"]}"' in reverse

    product["differences"][0]["posterior"]["q025"] = 0
    product["differences"][1]["posterior"] = posterior(-0.1, 0, 0)
    html = render_figure(result, select("probability_difference"))
    reverse = html.split("<g><title>乙类 → 甲类：中位数", 1)[1].split("</g>", 1)[0]
    assert f'fill="{EFFECT["zero"]}"' in reverse
    assert "<circle" not in html


def test_nine_category_matrix_remains_compact_and_keeps_long_names(result):
    import re
    from xml.etree import ElementTree as ET

    terms = result["value"]["input"]["terms"][0]
    terms["levels"] = [
        dict(code_id=str(i), label=f"Category {i} with a long original English settlement name")
        for i in range(9)
    ]
    product = result["value"]["category_probabilities"]["result"]
    product["differences"] = [
        dict(
            variable_id="x",
            from_code_id=str(i),
            to_code_id=str(j),
            posterior=posterior(-0.2, 0.01 * (j - i), 0.2),
        )
        for i in range(9)
        for j in range(9)
        if i != j
    ]
    html = render_figure(result, select("probability_difference"))
    svg = ET.fromstring(html[html.index("<svg") : html.index("</svg>") + len("</svg>")])
    ns = "{http://www.w3.org/2000/svg}"
    cells = svg.findall(f"{ns}g/{ns}rect")
    assert len(cells) == 81
    assert len({(cell.get("width"), cell.get("height")) for cell in cells}) == 1
    assert len({cell.get("x") for cell in cells}) == 9
    assert all(cell.get("width") == "110" for cell in cells)
    assert "settlement" in [span.text for span in svg.iter(ns + "tspan")]
    assert ">-8</text>" in html and ">8</text>" in html and ">0</text>" in html
    assert len(re.findall(r"<title>[^<]*：中位数", html)) == 72
    assert 'font-size="13"' in html
    assert "Category 8 with a long original English settlement name" in html


def test_matrix_relationship_null_and_reverse_are_saved_independently(result):
    result["value"]["contrasts"] = [
        dict(
            definition=dict(
                variable_id="x",
                kind="category_comparison",
                denominator_code_id=a,
                numerator_code_id=b,
                identified_by_fixed_design=True,
            ),
            odds_ratio=posterior(*values),
        )
        for a, b, values in [("a", "b", (0.2, 0.7, 1.3)), ("b", "a", (1.01, 1.234567891234, 2.8))]
    ]
    html = render_figure(result, select("relationship"))
    assert "乙类 → 甲类：中位数 1.234567891234" in html
    assert "● 95%区间不包含 1" in html
    assert "OR 为列相对行" in html
    forward = html.split("<g><title>甲类 → 乙类：中位数", 1)[1].split("</g>", 1)[0]
    reverse = html.split("<g><title>乙类 → 甲类：中位数", 1)[1].split("</g>", 1)[0]
    assert "<circle" not in forward
    assert "<circle" in reverse

    result["value"]["contrasts"][1]["odds_ratio"] = posterior(1, 1, 1.5)
    html = render_figure(result, select("relationship"))
    reverse = html.split("<g><title>乙类 → 甲类：中位数", 1)[1].split("</g>", 1)[0]
    assert f'fill="{EFFECT["zero"]}"' in reverse
    assert "<circle" not in html


def test_matrix_caption_describes_cells_and_null_markers(result):
    html = render_figure(result, select("probability_difference"))
    assert "概率差（百分点；列减行）" in html
    assert "后者减前者" not in html
    assert "格内数值及颜色表达后验中位数" in html
    assert "● 95%区间不包含 0（无差异值）" in html
    assert "点为后验中位数" not in html and "点及线" not in html
    interval = render_figure(result, select())
    assert "点为后验中位数，横线为逐项95%等尾后验区间" in interval
    assert "格内数值" not in interval


def test_probability_mark_keeps_raw_category_color_after_relabeling(result):
    selection = {**select(), "category_labels": [dict(code_id="a", label="别名")]}
    color = category_color("a", "x")
    for html in (render_figure(result, select()), render_figure(result, selection)):
        assert f'fill="{color}" stroke="{color}"' in html


def test_matrix_diagonal_is_distinct_from_missing_direction(result):
    product = result["value"]["category_probabilities"]["result"]
    product["differences"] = product["differences"][:1]
    before = deepcopy(product)
    html = render_figure(result, select("probability_difference"))
    assert "甲类 → 甲类：同一类别，不作类别间比较" in html
    assert "乙类 → 甲类：没有保存估计" in html
    assert "× 为同一类别，不作类别间比较；— 为非对角格没有保存估计" in html
    assert "甲类 → 乙类：中位数 10.0；95%区间 [-10.0, 30.0]" in html
    assert product == before


def test_native_predictive_figure_uses_saved_observed_and_both_intervals():
    from grammosaic.app.report_figures import render_predictive_figure

    saved = dict(
        groups=[],
        checks=[
            dict(
                check_id="category_contrast:x:0:1",
                kind="category_contrast",
                label="甲减乙",
                status="available",
                variable_id="x",
                unit="rate_difference",
                definition="Observed weighted rate A minus B",
                support={"language_count": 8},
                statistic=dict(
                    observed=0.25,
                    median=0.1,
                    interval=[-0.2, 0.4],
                    interval50=[0, 0.2],
                    draws=[0.1],
                ),
            )
        ],
    )
    before = deepcopy(saved)
    html = render_predictive_figure(saved, check_id="category_contrast:x:0:1")
    assert "<td>25</td><td>10</td>" in html
    assert "[0, 20]" in html and "[-20, 40]" in html
    assert "Observed weighted rate A minus B" in html and "百分点" in html
    assert 'stroke-width="8"' in html and 'stroke-width="3"' in html
    assert 'd="M0 -5 L5 0 L0 5 L-5 0 Z" transform="translate(625.000,46.0)"' in html
    assert 'cx="520.000" cy="34.0" r="4" fill="#25658f"' in html
    assert 'fill="#252b33"' in html
    assert "参数可信区间" in html and saved == before

    saved["checks"][0]["statistic"]["observed"] = None
    html = render_predictive_figure(saved, check_id="category_contrast:x:0:1")
    assert 'd="M0 -5 L5 0 L0 5 L-5 0 Z" transform=' not in html
    assert 'aria-label="预测检查图例"' in html
    assert "<td>未提供</td><td>10</td>" in html


def test_predictive_series_matrix_and_domain_curves_keep_distinct_definitions():
    from grammosaic.app.report_figures import render_predictive_figure

    distribution = dict(observed=0.4, median=0.2, interval=[0.05, 0.7], interval50=[0.1, 0.3])
    checks = [
        dict(
            check_id="category:0",
            kind="category_contrast",
            status="available",
            variable_id="x",
            label="A − B",
            unit="rate_difference",
            definition="Shared replication A minus B",
            statistic=distribution,
            support=dict(
                category_a="a",
                category_b="b",
                category_a_label="甲类",
                category_b_label="乙类",
                category_a_index=0,
                category_b_index=1,
            ),
        )
    ]
    for kind in ("continuous_bin", "phylogenetic_disagreement", "spatial_disagreement"):
        for i in range(2):
            checks.append(
                dict(
                    check_id=f"{kind}:{i}",
                    kind=kind,
                    status="available",
                    variable_id="x" if kind == "continuous_bin" else None,
                    label="Extremely long raw diagnostic label which should "
                    "not overlap plotted values",
                    unit="event_fraction" if kind == "continuous_bin" else "disagreement_fraction",
                    definition="Saved definition",
                    statistic=distribution,
                    support=dict(
                        lower=i * 100,
                        upper=(i + 1) * 100,
                        unit="years",
                        language_count=8,
                        pair_weight_sum=4,
                    ),
                )
            )
    review = dict(kind="prior", draw_count=321, groups=[], checks=checks)
    html = render_predictive_figure(review)
    assert html.count('<figure class="predictive-check">') == 4
    assert html.count("先验复制：321次") == 4
    assert "非关系效应" in html and "观察率差减复制中位数" in html and "列类别减行类别" in html
    matrix = html.split("甲类 − 乙类：观察减复制中位数 20 百分点</title>", 1)[1]
    assert matrix.startswith('<rect x="220" y="149"')
    assert f'fill="{EFFECT["positive"]}"' in matrix.split("</g>", 1)[0]
    assert "<polygon" in html and html.count("<polyline") == 3
    assert html.count('aria-label="预测检查图例"') == 3
    assert "模型谱系距离" in html and "社会位置球面距离（km）" in html
    assert "不同语言数：8" in html and "语言对权重和：4" in html
    assert "{'lower':" not in html and "Extremely long raw diagnostic label" not in html
    exact = render_predictive_figure(review, check_id="category:0")
    assert "<polygon" not in exact and 'stroke-width="8"' in exact
    assert "<td>40</td><td>20</td>" in exact
    assert f'fill="{PREDICTIVE["observed"]}"' in exact
    assert f'fill="{PREDICTIVE["predicted"]}"' in exact
    checks[0]["statistic"] = {**distribution, "interval50": None}
    exact = render_predictive_figure(review, check_id="category:0")
    assert "50%预测区间" not in exact and 'stroke-width="8"' not in exact


def test_predictive_long_matrix_labels_and_single_bin_render_without_loss():
    from grammosaic.app.report_figures import render_predictive_figure

    long_label = "Absence of dominant preference for the particular construction"
    distribution = dict(observed=0.4, median=0.2, interval=[0.05, 0.7], interval50=[0.1, 0.3])
    review = dict(
        kind="posterior",
        draw_count=70,
        groups=[],
        checks=[
            dict(
                check_id="contrast",
                kind="category_contrast",
                status="available",
                variable_id="x",
                label="Full contrast",
                unit="rate_difference",
                definition="Full English scientific definition",
                statistic=distribution,
                support=dict(
                    category_a=0,
                    category_b=1,
                    category_a_label=long_label,
                    category_b_label="B",
                    category_a_index=0,
                    category_b_index=1,
                ),
            )
        ],
    )
    html = render_predictive_figure(review)
    assert f"<title>{long_label}</title>" in html
    assert "<tspan" in html and "particular" in html and "construction" in html
    assert f'fill="{EFFECT["positive"]}"' in html and "暖色为正偏离，冷色为负偏离" in html
    caption = html.split("<figcaption>")[1].split("</figcaption>")[0]
    assert "Full English scientific definition" not in caption
    assert "Full English scientific definition" in html.split("<details>")[1]
    assert "类别率差复现偏差（后验预测检查，非关系效应）" in html
    prior_html = render_predictive_figure({**review, "kind": "prior"})
    assert "类别率差复现偏差（先验预测检查，非关系效应）" in prior_html
    assert "PPC，非关系效应" not in prior_html
    review["checks"][0].update(
        check_id="bin",
        kind="continuous_bin",
        unit="event_fraction",
        support=dict(lower=1, upper=1, unit="years"),
    )
    html = render_predictive_figure(review)
    assert "<polygon" not in html and 'x1="400" x2="400"' in html
    assert 'stroke-width="3"' in html and 'stroke-width="8"' in html
    assert "按区间顺序等间距排列" in html


def test_predictive_curve_numbers_saved_bounds_and_breaks_missing_observations():
    from grammosaic.app.report_figures import render_predictive_figure

    lower, upper = 123456789.123456, 123456790.123456
    checks = [
        dict(
            check_id=f"continuous_bin:x:{index}",
            kind="continuous_bin",
            status="available",
            variable_id="x",
            label="saved bin",
            unit="event_fraction",
            definition="Saved bin definition",
            support=dict(lower=lower + index, upper=upper + index, unit="years"),
            statistic=dict(observed=observed, median=0.2, interval=[0.05, 0.9]),
        )
        for index, observed in enumerate([0, 0.2, None, 0.8])
    ]
    review = dict(groups=[], checks=checks)
    before = deepcopy(review)
    html = render_predictive_figure(review)
    svg, details = html.split("</svg>", 1)
    assert 'font-size="12">1</text>' in svg and 'font-size="12">4</text>' in svg
    assert f"<title>1. {lower}–{upper}</title>" in svg
    assert f'<th scope="row">1. {lower}–{upper}</th>' in details
    assert f"区间下界：{lower}；区间上界：{upper}；原单位：years" in details
    assert "<td>未提供</td><td>20</td>" in details
    assert 'd="M90.000,270.000 L296.667,222.000 M710.000,78.000"' in svg
    assert svg.count('r="3"') == 4
    assert svg.count('d="M0 -5 L5 0 L0 5 L-5 0 Z" transform=') == 3
    assert review == before
