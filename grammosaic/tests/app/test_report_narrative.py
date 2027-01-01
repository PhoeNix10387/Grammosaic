"""Narrative sections preserve claim order and explicit saved-result figure choices."""

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tools.handlers.workspace import ReportGenerate
from grammosaic.research.claims import Claim
from grammosaic.research.report_content import ReportDraft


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
        blocks=[
            {"kind": "paragraph", "claims": [answer]},
            {"kind": "paragraph", "claims": [introduction]},
            {"kind": "paragraph", "claims": [process]},
            {"kind": "heading", "title": "Main finding"},
            {"kind": "paragraph", "claims": [finding]},
            {"kind": "paragraph", "claims": [limit]},
        ],
    )
    assert [item.model_dump(include=set(Claim.model_fields)) for item in draft.claims()] == [
        item.model_dump() for item in (answer, introduction, process, finding, limit)
    ]
    assert not any(block.kind == "artifact" for block in draft.blocks)


@pytest.mark.parametrize(
    "markdown,expected",
    [
        ("First paragraph.\n\nLast <unsafe> paragraph.", "Last &lt;unsafe&gt; paragraph."),
        ("- First item\n- Last item", "Last item"),
        ("| Column |\n| --- |\n| Value |", "Value"),
    ],
)
def test_claim_citations_follow_inline_text_without_inserting_nested_blocks(markdown, expected):
    from grammosaic.app.report_narrative import claim_html

    html = claim_html(claim(markdown), {"read#/data/value": ("report-result-1", "分析 1")})
    assert '<a href="#report-result-1"' in html
    assert ">分析 1</a>" in html
    assert "<p" not in html and "<table" not in html and "<ul" not in html
    assert "</p>" not in html and "</table>" not in html and "</ul>" not in html
    assert html.index(expected) < html.index('<span class="evidence-links">')
    assert "</a></span>" in html
    assert '<span class="qualification">Synthetic evidence boundary.</span>' in html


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
        ReportGenerate(report={"title": "Missing blocks"})


def test_report_links_distinguish_saved_analyses_and_same_named_charts_by_run():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.research.objects import RecordTarget
    from grammosaic.research.report_content import ReportEvidence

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
        title="Title",
        blocks=[
            {"kind": "paragraph", "claims": [claim("Answer")]},
            {"kind": "paragraph", "claims": [claim("Methods")]},
            {"kind": "heading", "title": "Finding"},
            {"kind": "paragraph", "claims": [claim("Result")]},
        ],
    )
    saved = [
        dict(run_id="one", name="plot.view.json", execution={"title": "整体比较"},
             view_manifest={"title": "总体"}),
        dict(run_id="two", name="plot.view.json", execution={"title": "分组比较"},
             view_manifest={"title": "甲 < 乙"}),
    ]
    html = render_narrative(
        SimpleNamespace(narrative=draft, evidence=[evidence], code_artifacts=saved),
        "today",
    )
    assert "查看分析《整体比较》" in html and "查看分析《分组比较》" in html
    assert "查看图表《甲 &lt; 乙》" in html and "查看图表《总体》" not in html
    assert "查看 plot.view.json" in html


def test_reader_background_and_methods_precede_findings_and_technical_readings():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative

    draft = ReportDraft(
        title="Study",
        blocks=[
            {"kind": "paragraph", "claims": [claim("Research background")]},
            {"kind": "paragraph", "claims": [claim("Material definition")]},
            {"kind": "heading", "title": "Result"},
            {"kind": "paragraph", "claims": [claim("Main finding")]},
            {"kind": "paragraph", "claims": [claim("Short answer")]},
        ],
    )
    html = render_narrative(
        SimpleNamespace(narrative=draft, evidence=[], code_artifacts=[]),
        "today",
    )
    assert html.index("Main finding") < html.index("Short answer")
    assert html.index("Research background") < html.index("Material definition")
    assert html.index("Material definition") < html.index("Main finding")


@pytest.mark.parametrize("with_narrative", [False, True])
def test_narrative_uses_current_answer_without_repeating_request_or_old_records(with_narrative):
    from grammosaic.app.report_rendering import render_report
    from grammosaic.research.memory_contracts import MemoryEntry
    from grammosaic.research.report_contracts import ReportMaterials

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
            ReportDraft(
                title="Scientific question", blocks=[{"kind": "paragraph", "claims": [answer]}]
            )
            if with_narrative
            else None
        ),
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials)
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


def test_internal_evidence_without_report_representation_adds_no_reader_warning():
    from grammosaic.app.report_narrative import claim_html

    saved_claim = claim("Scientific statement").model_copy(
        update={"evidence_refs": ["memory:review", "result:observation", "code:run"]}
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

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.research.report_content import ReportEvidence

    first = dict(work_id="first", title="First paper", authors=["Author"])
    second = dict(work_id="second", title="Second paper")
    answer = claim("First passage").model_copy(update={"evidence_refs": ["read:first"]})
    introduction = claim("Second passage").model_copy(update={"evidence_refs": ["read:again"]})
    process = claim("Search context").model_copy(update={"evidence_refs": ["search"]})
    materials = SimpleNamespace(
        narrative=ReportDraft(
            title="Study",
            blocks=[
                {"kind": "paragraph", "claims": [introduction]},
                {"kind": "paragraph", "claims": [process]},
                {"kind": "paragraph", "claims": [answer]},
            ],
        ),
        evidence=[
            ReportEvidence(
                reference="read:first",
                tool="literature.read",
                value=dict(source=first, location=dict(page=17)),
            ),
            ReportEvidence(
                reference="read:again",
                tool="literature.read",
                value=dict(source=first, location=dict(page=23)),
            ),
            ReportEvidence(
                reference="search",
                tool="literature.keyword",
                value=dict(items=[dict(source=first), dict(source=second)]),
            ),
        ],
        code_artifacts=[],
    )
    before = [item.model_dump(mode="json") for item in materials.evidence]
    html = render_narrative(materials, "today")
    assert html.count('id="report-source-1"') == 1
    assert html.count('id="report-source-2"') == 1
    assert html.count('data-report-target="report-source-1"') == 3
    assert html.count('data-report-target="report-source-2"') == 1
    assert html.count("First paper") == 1
    assert html.count("Second paper") == 1
    from bs4 import BeautifulSoup

    doc = BeautifulSoup(html, "html.parser")
    second_claim, search_claim, first_claim = [
        doc.find(id=path).get_text() for path, _ in materials.narrative.located_claims()
    ]
    assert "First passage" in first_claim and "Second passage" in second_claim
    assert "Search context" in search_claim
    assert "文献 1（文件页：17）" in first_claim and "文件页：23" not in first_claim
    assert "文献 1（文件页：23）" in second_claim and "文件页：17" not in second_claim
    assert "文件页：" not in search_claim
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


def saved_comparison(scope, focal, reference, *, source="run", weighting=None):
    from types import SimpleNamespace

    from grammosaic.research.key_comparisons import KeyComparison, resolve_key_comparisons

    def group(label, index):
        row = dict(run_id=source, artifact_name="counts.csv", row_index=index)
        return dict(
            label=label,
            numerator=[dict(**row, column="n")],
            denominator=[dict(**row, column="total")],
        )

    item = KeyComparison(
        kind="group_contrast", scope=scope, outcome="观察比例", weighting=weighting,
        focal=group("第一组", 0), reference=group("参照组", 1),
    )
    table = SimpleNamespace(
        columns=["n", "total"], row_indices=[0, 1],
        rows=[list(map(str, group)) for group in (focal, reference)],
    )
    return resolve_key_comparisons([item], lambda *_: table)[0]


def test_weight_labels_are_compact_but_distinct_downloads_keep_each_original_cell():
    import base64
    import csv
    from decimal import Decimal
    from io import StringIO
    from types import SimpleNamespace

    from bs4 import BeautifulSoup

    from grammosaic.app.report_narrative import render_narrative

    denominator = "21.999999999999999900"
    weighting = "每组等权。"
    first = saved_comparison("全部", ("8.043956043956043876", denominator), (13, 32),
                             source="all", weighting=weighting)
    second = saved_comparison("排除单例", (3, 9), (5, 15), source="multi", weighting=weighting)
    record = SimpleNamespace(
        id="finding", status="active", action="note", concern=None, key_comparisons=[first, second],
    )

    def mention(index):
        return {
            **claim("各组的比例").model_dump(),
            "comparison_refs": [{"record_id": "finding", "comparison_index": index}],
        }

    draft = ReportDraft(
        title="研究",
        blocks=[
            {"kind": "paragraph", "claims": [mention(0)]},
            {"kind": "paragraph", "claims": [mention(1)]},
        ],
    )
    materials = SimpleNamespace(narrative=draft, evidence=[], code_artifacts=[], records=[record])
    doc = BeautifulSoup(render_narrative(materials, "today"), "html.parser")
    exports = doc.select("a[download]")
    assert len(exports) == len({a["download"].casefold() for a in exports}) == 2
    assert "≈8.04396/≈22" in first.caption
    assert "加权规则为“每组等权”。" in first.caption
    assert first.focal.denominator_weight == Decimal(denominator)
    assert denominator not in first.caption
    assert denominator in doc.select_one(".comparison-reading table").get_text()
    for link, run, total in zip(exports, ["all", "multi"], [denominator, "9"], strict=True):
        data = base64.b64decode(link["href"].split(",", 1)[1]).decode()
        cells = list(csv.DictReader(StringIO(data)))
        assert {row["run_id"] for row in cells} == {run}
        assert all(row["artifact_name"] == "counts.csv" for row in cells)
        assert cells[1]["value"] == total


def test_comparison_reading_distinguishes_no_denominator_zero_and_a_small_change():
    from grammosaic.app.report_comparisons import render_comparison
    from grammosaic.errors import InvalidInputError

    with pytest.raises(InvalidInputError, match="denominator > 0"):
        saved_comparison("没有可计数的成员", (0, 0), (1, 100000))
    comparison = saved_comparison("同一范围", (0, 14), (1, 100000))
    html = render_comparison(
        comparison,
        charts=[],
        attachments=[],
        link=lambda target, label, *, reading: reading,
    )
    assert "0.0%<small>0/14</small>" in html
    assert "0.001%<small>1/100000</small>" in html
    assert "-0.001 个百分点" in html


def test_frozen_comparisons_resolve_by_record_and_index_at_the_point_of_use():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.research.report_content import ReportContentError

    record = SimpleNamespace(
        id="finding",
        status="active", action="note", concern=None,
        key_comparisons=[
            saved_comparison("全样本", (0, 14), (4, 61)),
            saved_comparison("另一组 <后置>", (0, 14), (4, 47)),
        ],
    )
    draft = ReportDraft(
        title="研究",
        blocks=[
            {
                "kind": "paragraph",
                "claims": [
                    {
                        **claim("两组的差异需要结合样本解释。").model_dump(),
                        "comparison_refs": [{"record_id": "finding", "comparison_index": 1}],
                    }
                ],
            }
        ],
    )
    materials = SimpleNamespace(narrative=draft, evidence=[], code_artifacts=[], records=[record])
    assert draft.judgment_record_ids() == {"finding"}
    html = render_narrative(materials, "today")
    assert "另一组 &lt;后置&gt;" in html
    assert "<small>0/14</small>" in html and "<small>4/47</small>" in html
    assert "-8.5 个百分点" in html
    assert "4/61" not in html
    record.key_comparisons.pop()
    with pytest.raises(ReportContentError, match=r"finding\[1\]"):
        render_narrative(materials, "today")


def test_only_equivalent_local_comparison_replaces_a_plot_formula():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.assistant.workflows.report_reading import report_body, report_figures

    comparison = saved_comparison("有效记录", (9, 12), (4, 13))
    record = SimpleNamespace(
        id="finding", status="active", action="note", concern=None, key_comparisons=[comparison]
    )
    fig = dict(
        run_id="plot", name="f.view.json", media_type="image/svg+xml", content_base64="PHN2Zy8+",
        chart_marks={"left": [0], "right": [1]},
        view_manifest={"chart": {"source": {"run_id": "run", "artifact_name": "counts.csv"}}},
        chart_comparisons=[{**comparison.model_dump(), "caption": "A different rendering."}],
    )
    draft = ReportDraft(
        title="两组的比较",
        blocks=[
            {"kind": "paragraph", "claims": [claim("Answer")]},
            {"kind": "heading", "title": "Main finding"},
            {
                "kind": "paragraph",
                "claims": [
                    {
                        **claim("Result").model_dump(),
                        "comparison_refs": [{"record_id": "finding", "comparison_index": 0}],
                    }
                ],
            },
            dict(kind="artifact", run_id="plot", name="f.view.json", caption="读图"),
        ],
    )
    materials = SimpleNamespace(narrative=draft, evidence=[], code_artifacts=[fig], records=[record])
    html = render_narrative(materials, "today")
    assert html.count('class="comparison-reading"') == 1
    body = report_body(html)
    assert "第一组\t75.0%\t9/12" in body and "参照组\t30.8%\t4/13" in body
    assert body.count("+44.2 个百分点") == 1
    reading, = report_figures(html)
    assert "+44.2 个百分点" in reading["text"] and "9/12" in reading["text"]
    assert "第 1 条" not in body and "第 1 条" in report_body(html, include_details=True)
    assert 'selection_ids&quot;:[&quot;left&quot;,&quot;right&quot;]' in html
    for other in (
        saved_comparison("另一种抽样范围", (9, 12), (4, 13)),
        saved_comparison("有效记录", (9, 12), (4, 13), source="other-run"),
    ):
        fig["chart_comparisons"] = [other.model_dump()]
        assert render_narrative(materials, "today").count('class="comparison-reading"') == 2

    # If a combined table contains an extra outcome, reading the first plot
    # must not attribute its neighbour's result to that plot.
    second = saved_comparison("有效记录", (1, 12), (3, 13))
    second.outcome = "另一项结果"
    for group in (second.focal, second.reference):
        group.numerator[0].column = "other"
    record.key_comparisons.append(second)
    refs = draft.blocks[2].claims[0].comparison_refs
    refs.append(refs[0].model_copy(update={"comparison_index": 1}))
    fig["chart_comparisons"] = [comparison.model_dump()]
    html = render_narrative(materials, "today")
    assert 'class="comparison-results"' in html
    reading, = report_figures(html)
    assert "9/12" in reading["text"] and "另一项结果" not in reading["text"]
    fig["chart_comparisons"].append(second.model_dump())
    html = render_narrative(materials, "today")
    assert html.count('class="comparison-reading"') == 1
    reading, = report_figures(html)
    assert "9/12" in reading["text"] and "另一项结果" in reading["text"]


def test_comparison_can_only_link_a_unique_plot_of_the_exact_rows():
    from grammosaic.app.report_comparisons import _plotted_rows, _table_rows

    comparison = saved_comparison("同一项", (1, 10), (1, 10))
    table = _table_rows([comparison.focal, comparison.reference])
    assert table.row_indices == [0, 1]
    chart = dict(
        run_id="plot", name="one.view.json", chart_marks={"first": [0], "second": [1]},
        view_manifest={"chart": {"source": {"run_id": "run", "artifact_name": "counts.csv"}}},
    )
    assert _plotted_rows(table, [chart]).selection_ids == ["first", "second"]
    assert _plotted_rows(table, [chart, dict(chart, name="two.view.json")]) is None
    for marks in ({"one": [0]}, {"one": [0, 1, 2]}, {"both": [0, 1], "second": [1]}):
        assert _plotted_rows(table, [dict(chart, chart_marks=marks)]) is None
    other = saved_comparison("同一项", (1, 10), (1, 10), source="other-run")
    assert _table_rows([comparison.focal, other.reference]) is None


def test_shared_comparison_used_as_history_in_a_caption_and_current_in_the_answer():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.judgment_state import QuestionUse
    from grammosaic.research.report_judgments import bind_citations, check_current, judgment_updates

    def position(key, state):
        return QuestionUse(
            question_id=key,
            question=key,
            record_id="finding",
            status=state,
            scope_basis="frozen",
            decision_id="event-" + key,
            decision="withdraw" if state == "history" else "apply",
            origin={"actor": "user"},
            reason="撤回的是组内解释。" if state == "history" else "采用总体比较。",
        )

    finding = SimpleNamespace(
        id="finding",
        title="组间差异",
        record_type="finding",
        status="active",
        summary="两组的总体差异",
        qualification="只比较有共同记录的语言。",
        limitations=[],
        action="note",
        concern=None,
        superseded_by=None,
        closure_review=None,
        question_uses=[position("pooled", "current"), position("within", "history")],
        key_comparisons=[saved_comparison("全部配对", (19, 21), (29, 63))],
    )
    original = dict(record_id="finding", comparison_index=0)
    draft = ReportDraft(
        title="两种比较",
        blocks=[
            {
                "kind": "paragraph",
                "claims": [
                    {
                        **claim("总体有差异。").model_dump(),
                        "comparison_refs": [original],
                        "judgment_uses": [dict(record_id="finding", question_id="pooled")],
                    }
                ],
            },
            {"kind": "heading", "title": "组内解释"},
            {"kind": "paragraph", "claims": [claim("组内资料有限。").model_dump()]},
            dict(
                kind="artifact",
                run_id="run",
                name="display.svg",
                caption="早期的解释",
                comparison_refs=[original],
                judgment_uses=[dict(record_id="finding", question_id="within")],
            ),
        ],
    )
    materials = SimpleNamespace(
        narrative=draft,
        evidence=[],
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
    with pytest.raises(InvalidInputError, match=rf"{draft.blocks[3].id}.*withdrawn"):
        check_current(bind_citations(draft, materials), [finding])
    draft.blocks[3].judgment_uses[0].use = "historical"
    materials.judgment_citations = bind_citations(draft, materials)
    check_current(materials.judgment_citations, [finding])
    (note,) = judgment_updates(materials.judgment_citations, [finding]).values()
    assert note.retired and note.historical and note.claim_path == draft.blocks[3].id
    html = render_narrative(materials, "today")
    assert html.count("回顾当时的判断") == 1
    assert html.count("查看比较依据（全部配对）") == 2
    assert html.count("只比较有共同记录的语言。") == 2
    assert html.count('class="comparison-reading"') == 2
    assert f'data-citation-key="{draft.blocks[3].id}:finding"' in html
    assert f'data-citation-key="{draft.blocks[0].claims[0].id}:finding"' in html
    assert "research-limitations" not in html and "research-process" not in html
    assert html.index("回顾当时的判断") < html.index("早期的解释")
    from grammosaic.assistant.workflows.report_reading import report_figures

    figure, = report_figures(html)
    assert figure["text"].startswith("回顾当时的判断")


def test_shared_conditions_return_to_every_use_and_follow_figure_reading():
    from types import SimpleNamespace

    from bs4 import BeautifulSoup

    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.assistant.workflows.report_reading import report_body, report_figures
    from grammosaic.research.report_judgments import ReportCitation

    record = SimpleNamespace(
        id="estimate", qualification="Each language counts once.",
        limitations=["No contrast within a single family."], question_uses=[],
        fact_checks=[SimpleNamespace(reason="Check identifier changes.")],
        action="note", concern=None, title="A finding", status="active",
    )
    scope = "Only island languages."
    draft = ReportDraft(
        title="A question",
        blocks=[
            {"kind": "paragraph", "claims": [claim("Interpretation.")]},
            {"kind": "heading", "title": "First comparison"},
            {"kind": "paragraph", "claims": [claim("First result.")]},
            dict(kind="artifact", run_id="plot", name="plot.svg", caption="Island observations."),
        ],
    )
    uses = [
        ReportCitation(
            claim_path=path,
            record_id=record.id,
            question_id="q",
            decision_id="d1",
            scope_limit=scope,
        )
        for path, _ in draft.located_parts()
    ]
    materials = SimpleNamespace(
        narrative=draft, records=[record], evidence=[], judgment_citations=uses,
        code_artifacts=[
            dict(
                run_id="plot", name="plot.svg", media_type="image/svg+xml",
                content_base64="PHN2Zy8+",
            )
        ],
    )
    html = render_narrative(materials, "today")
    doc = BeautifulSoup(html, "html.parser")
    assert len(doc.select(".judgment-basis")) == 1
    assert len(doc.select("[data-cited-judgment]")) == 3
    assert doc.select_one(".report-article .judgment-basis")
    assert doc.select_one(f"#report-reading-{draft.blocks[2].claims[0].id} .basis-links")
    assert html.count(record.qualification) == html.count(record.limitations[0]) == 1
    assert html.count(scope) == html.count("待复核　Check identifier changes.") == 3
    assert html.count("Synthetic evidence boundary.") == 2
    calls = doc.select(".basis-links a")
    assert len(calls) == 2
    for link in calls:
        target = doc.find(id=link["href"][1:])
        assert target.parent["id"] == link["data-report-target"]
        assert target.find_next_sibling("a")["href"] == "#" + link["id"]
    text = report_body(html)
    assert text.count("Island observations.") == 1 and "返回正文" not in text
    figure, = report_figures(html)
    for value in [record.qualification, record.limitations[0], scope, "Check identifier changes."]:
        assert figure["text"].count(value) == 1
    assert "First result." not in figure["text"]
    for field in ("question_id", "decision_id", "scope_limit", "record_id"):
        # A matching sentence is not itself a shared condition.
        materials.judgment_citations = [uses[0].model_copy(update={field: "other"}), *uses[1:]]
        materials.records = [record, SimpleNamespace(**{**vars(record), "id": "other"})]
        changed = render_narrative(materials, "today")
        assert changed.count(record.qualification) == 2
        assert (
            "参见"
            not in BeautifulSoup(changed, "html.parser")
            .find(id=f"report-reading-{uses[0].claim_path}")
            .get_text()
        )
    record.qualification = record.fact_checks[0].reason
    assert render_narrative(materials, "today").count("待复核　Check identifier changes.") == 3


def test_plot_outcomes_share_only_their_local_heading_and_preserve_source_rows():
    from bs4 import BeautifulSoup

    from grammosaic.app.report_comparisons import render_comparisons
    from grammosaic.assistant.workflows.report_reading import report_body

    first = saved_comparison("同一范围", (0, 14), (1, 95))
    second = saved_comparison("同一范围", (6, 14), (7, 95))
    second.outcome = "另一项 <对照>"
    for group in (second.focal, second.reference):
        group.numerator[0].row_index += 2
        group.denominator[0].row_index += 2

    def read(other):
        positions = []

        def collect(target, _label, *, reading):
            positions.append(target.row_indices)
            return reading

        result = render_comparisons(
            [(first, None), (other, None)], charts=[], link=collect, attachments={},
        )
        return result, positions

    html, positions = read(second)
    assert positions == [[0], [1], [0, 1], [2], [3], [2, 3]]
    doc = BeautifulSoup(html, "html.parser")
    assert len(doc.select("table.comparison-results tr")) == 3
    assert len(doc.select(".comparison-scope")) == 1
    assert [cell.text for cell in doc.select("td small")] == ["0/14", "1/95", "6/14", "7/95"]
    assert "另一项 &lt;对照&gt;" in html
    assert "第 3 条" not in report_body(html)
    assert "第 3 条" in report_body(html, include_details=True)
    for other in [
        saved_comparison("同一范围", (6, 14), (7, 95), source="different"),
        saved_comparison("同一范围", (6, 14), (7, 96)),
        saved_comparison("不同范围", (6, 14), (7, 95)),
        second.model_copy(update={"reference": second.focal, "focal": second.reference}),
    ]:
        source, _ = read(other)
        assert source.count('class="comparison-scope"') == 2
        assert "comparison-results" not in source
