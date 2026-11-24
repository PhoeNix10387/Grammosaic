import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from grammosaic.app.report_figures import render_figure
from grammosaic.assistant.tools.handlers.workspace import ReportRead, WorkspaceTools
from grammosaic.assistant.workflows.report_reading import report_body, report_figures
from tests.fixtures.report_figures import result, select  # noqa: F401


@pytest.mark.parametrize("kind", ["probability", "probability_difference"])
def test_actual_rendered_interval_retains_exact_science_without_geometry(result, kind):  # noqa: F811
    html = render_figure(result, select(kind))
    figures = report_figures(html)
    assert len(figures) == 1
    figure = figures[0]
    assert figure["captions"]
    assert figure["accessible_descriptions"]
    assert figure["svg_text"]
    assert "95%" in figure["text"]
    if kind == "probability_difference":
        assert "[-10, 30]" in figure["text"]
    else:
        assert "[10, 30]" in figure["text"]
    for number in re.findall(r"[−-]?\d+(?:\.\d+)?", report_body(html, include_details=True)):
        assert number in figure["text"]
    assert "<svg" not in str(figures) and "stroke-width" not in str(figures)


def test_saved_tables_references_accessibility_and_excluded_unrelated_appendix():
    html = """<details><summary>Internal materials</summary><p>Author secret 999</p></details>
    <figure id="effect"><h5>Scientific effect</h5><svg aria-label="Probability">
    <title>Saved title</title><desc>Median and 95% interval</desc>
    <g aria-label="Legend"><text>−2.9</text><text>26.6</text><text>percentage points</text></g>
    <path d="M123 456"/></svg><figcaption>Shared sample &amp; uncertainty</figcaption>
    <details id="data"><summary>Values</summary><table><tr><th>95% interval</th>
    <td>[−2.9123456789, 26.6123456789]</td></tr></table>
    <a href="data:application/octet-stream;base64,SECRET">CSV</a></details>
    <a href="#shared">Shared plotted data</a><script>hidden()</script></figure>"""
    figure = report_figures(html)[0]
    assert figure["figure_id"] == "effect"
    assert figure["captions"] == ["Shared sample & uncertainty"]
    assert "Saved title" in figure["accessible_descriptions"]
    assert "percentage points" in figure["svg_text"]
    assert "95% interval\t[−2.9123456789, 26.6123456789]" in figure["text"]
    assert figure["saved_data_references"] == ["#shared"]
    assert not any(value in str(figure) for value in ("999", "SECRET", "M123", "hidden()"))


@pytest.mark.parametrize("scope", [None, {"purpose": "readability"}])
def test_figure_read_is_same_saved_html_and_never_author_records(monkeypatch, scope):
    saved = dict(
        id="r",
        html="<figure><svg><text>528</text></svg><figcaption>Caption</figcaption></figure>",
        narrative={"private": "draft"},
        records=[{"private": "notes"}],
        results=[{}],
    )
    monkeypatch.setattr(
        "grammosaic.app.reports.read_report_preview",
        Mock(return_value=SimpleNamespace(model_dump=lambda **_: dict(saved))),
    )
    host = WorkspaceTools()
    host.service = object()
    ctx = SimpleNamespace(owner="o", research_id="r", worker_scope=scope)
    value = host.workspace_report_read(ctx, ReportRead(report_id="r", reading="figures"))["value"]
    assert value["figures"] == report_figures(saved["html"])
    assert "528" in value["figures"][0]["svg_text"]
    assert not {"html", "narrative", "records", "results"}.intersection(value)
    original = host.workspace_report_read(ctx, ReportRead(report_id="r", reading="html"))["value"]
    assert original["html"] == saved["html"]


def test_closed_report_diagnostics_are_not_figure_overview():
    html = """<figure><figcaption>Main</figcaption><svg><text>528</text></svg></figure>
    <details><summary>Diagnostics</summary><figure><figcaption>Hidden diagnostic</figcaption>
    <svg><text>private 987</text></svg></figure><details open><figure>
    <figcaption>Still hidden</figcaption>
    </figure></details></details><details open><figure><figcaption>Visible diagnostic</figcaption>
    </figure></details>"""
    figures = report_figures(html)
    assert [figure["captions"] for figure in figures] == [["Main"], ["Visible diagnostic"]]
    assert "987" not in str(figures)
