"""Check the text a reviewer reads against the rendered edition."""

import csv
from io import StringIO
from types import SimpleNamespace

from grammosaic.app.report_narrative import render_narrative
from grammosaic.assistant.workflows.report_reading import report_body, report_figures
from grammosaic.research.report_content import (
    ReportDraft,
    ReportExample,
    ReportQuotation,
    ReportTable,
)


def _article(*blocks):
    draft = ReportDraft(title="例证", blocks=list(blocks))
    return render_narrative(SimpleNamespace(narrative=draft, records=[], evidence=[]), "today")


def test_originals_translations_and_glosses_keep_their_spacing_and_alignment():
    example = ReportExample(
        basis="unknown",
        language="甲语",
        text="  mi   <ka>\n\n  tu  ",
        glosses=[dict(form="mi", gloss="1SG"), dict(form="tu", gloss="go  &  see")],
        translation="我  去。",
        transcription_note="空位   留白",
        locator="卡  1",
    )
    quotation = ReportQuotation(
        basis="unknown",
        text="a  b\nc\td",
        translation="两  行",
        locator="页  2",
    )
    body = report_body(_article(example, quotation))
    assert f"\n{example.text}\nmi / 1SG\ttu / go  &  see\n" in body
    assert example.transcription_note in body
    for item in (example, quotation):
        assert item.text in body
        assert item.translation in body
        assert item.locator in body


def test_authored_table_keeps_empty_columns_rows_and_literal_cell_contents():
    table = ReportTable(
        basis="unknown",
        text="分组  观察",
        columns=["甲", "乙", "丙"],
        rows=[
            ["", "b", "c"],
            ["a", "", "c"],
            ["a", "b", ""],
            ["", "", ""],
            ["a  b", "c\td", 'e\n"f"'],
        ],
    )
    body = report_body(_article(table))
    _, data = body.split(table.text + "\n")
    assert list(csv.reader(StringIO(data), delimiter="\t")) == [table.columns, *table.rows]


def test_figure_and_expanded_body_agree_on_the_same_empty_cells():
    html = """<figure><figcaption>分布</figcaption>
        <details><summary>数据</summary><table>
        <tr><th>甲</th><th>乙</th><th>丙</th></tr>
        <tr><td></td><td>0.1234567</td><td></td></tr></table></details></figure>"""
    assert "0.1234567" not in report_body(html)
    (figure,) = report_figures(html)
    for text in (figure["text"], report_body(html, include_details=True)):
        assert text.endswith("甲\t乙\t丙\n\t0.1234567\t")
