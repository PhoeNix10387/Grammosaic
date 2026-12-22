from types import SimpleNamespace
from unittest.mock import Mock

from grammosaic.assistant.tools.handlers.workspace import ReportRead, WorkspaceTools
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.assistant.workflows.report_reading import report_body


def test_saved_prose_cells_and_folded_limits_survive_without_rendering_code():
    html = """<html><head><style>.x{fill:red}</style><title>Browser title</title></head>
    <body><h1>领属与 settlement</h1><p>95% <strong>interval</strong>: −2.9–26.6.</p>
    <table><tr><th>Group</th><th>Count</th></tr><tr><td>A</td><td>528</td></tr></table>
    <figure><svg aria-label="Probability difference"><text>axis labels</text>
    <path d="M 1 2"/></svg><figcaption>Shared sample &amp; uncertainty.</figcaption></figure>
    <details><summary>Limitations</summary><p>Sparse support.</p></details>
    <script>notScientificText()</script><img alt="Saved diagnostic figure" src="data:..."/>
    </body></html>"""
    body = report_body(html)
    assert "95% interval: −2.9–26.6." in body
    assert "Group\tCount\nA\t528" in body
    assert "Probability difference\nShared sample & uncertainty." in body
    assert "Limitations" in body
    assert "Sparse support." not in body
    assert "Limitations\nSparse support." in report_body(html, include_details=True)
    assert "Saved diagnostic figure" in body
    assert all(
        text not in body
        for text in ("fill:red", "Browser title", "axis labels", "M 1 2", "notScientificText")
    )


def test_body_and_explicit_html_read_the_same_saved_document(monkeypatch):
    saved = {"id": "report", "narrative": None, "html": "<p>Original finding.</p>"}
    read = Mock(return_value=SimpleNamespace(model_dump=lambda **_: dict(saved)))
    monkeypatch.setattr("grammosaic.app.reports.read_report_preview", read)
    host = WorkspaceTools()
    host.service = object()
    ctx = SimpleNamespace(owner="owner", research_id="research", worker_scope=None)
    body = host.workspace_report_read(ctx, ReportRead(report_id="report"))
    assert body["value"]["body"] == "Original finding."
    assert "html" not in body["value"]
    html = host.workspace_report_read(ctx, ReportRead(report_id="report", reading="html"))
    assert html["value"]["html"] == saved["html"]
    receipt = {
        "tool": "workspace.report.read",
        "status": "ok",
        "result_ref": "result:html",
        "input": {"report_id": "report", "reading": "html"},
        "data": html,
    }
    assert compact(receipt) == receipt
    assert saved["html"] == "<p>Original finding.</p>"


def test_structured_report_body_does_not_duplicate_narrative_or_author_records(monkeypatch):
    saved = {
        "id": "report",
        "narrative": {"answer": {"text": "Uncertain association"}},
        "html": "<p>Uncertain association</p>",
        "records": [{"content": "Private author notes"}],
    }
    monkeypatch.setattr(
        "grammosaic.app.reports.read_report_preview",
        Mock(return_value=SimpleNamespace(model_dump=lambda **_: dict(saved))),
    )
    host = WorkspaceTools()
    host.service = object()
    ctx = SimpleNamespace(
        owner="owner", research_id="research", worker_scope={"purpose": "readability"}
    )
    value = host.workspace_report_read(ctx, ReportRead(report_id="report"))["value"]
    assert value["body"] == "Uncertain association"
    assert all(key not in value for key in ("html", "narrative", "records"))


def test_captured_report_without_body_offers_body_read_not_html_as_evidence():
    receipt = {
        "tool": "workspace.report.read",
        "status": "ok",
        "result_ref": "result:report",
        "data": {"value": {"id": "report", "narrative": None}},
    }
    value = compact(receipt)["data"]["value"]
    assert value["body_read"]["arguments"] == {"report_id": "report", "reading": "body"}
    assert value["figures_read"]["arguments"] == {"report_id": "report", "reading": "figures"}
    assert value["original_html"]["arguments"] == {"report_id": "report", "reading": "html"}


def test_modes_keep_rendered_additions_and_exclude_private_reader_notes(monkeypatch):
    saved = {
        "id": "report",
        "narrative": {"answer": {"text": "Draft answer"}},
        "html": (
            "<p>Rendered answer and generated caption.</p><details>"
            "<summary>Technical appendix</summary><p>Exact appendix.</p></details>"
        ),
        "records": [{"content": "Author notes"}],
        "results": [{"id": "saved-result"}],
    }
    monkeypatch.setattr(
        "grammosaic.app.reports.read_report_preview",
        Mock(return_value=SimpleNamespace(model_dump=lambda **_: dict(saved))),
    )
    host = WorkspaceTools()
    host.service = object()
    ctx = SimpleNamespace(owner="owner", research_id="research", worker_scope=None)
    body = host.workspace_report_read(ctx, ReportRead(report_id="report"))["value"]
    assert body["body"] == "Rendered answer and generated caption.\nTechnical appendix"
    assert not {"narrative", "records", "results", "html"}.intersection(body)
    detail = host.workspace_report_read(ctx, ReportRead(report_id="report", reading="details"))[
        "value"
    ]
    assert "Exact appendix." in detail["body"]
    assert detail["records"] == saved["records"]
    draft = host.workspace_report_read(ctx, ReportRead(report_id="report", reading="draft"))[
        "value"
    ]
    assert draft["narrative"] == saved["narrative"]
    assert not {"html", "records", "results"}.intersection(draft)
    ctx.worker_scope = {"purpose": "readability"}
    for reading in ("body", "draft", "details", "html"):
        value = host.workspace_report_read(ctx, ReportRead(report_id="report", reading=reading))[
            "value"
        ]
        assert "records" not in value and "results" not in value


def test_missing_rendered_body_does_not_use_draft_as_a_substitute():
    receipt = {
        "tool": "workspace.report.read",
        "status": "ok",
        "result_ref": "result:r",
        "data": {"value": {"id": "r", "narrative": {"answer": "draft only"}}},
    }
    value = compact(receipt)["data"]["value"]
    assert "body" not in value and "narrative" not in value
    assert value["body_read"]["arguments"] == {"report_id": "r", "reading": "body"}


def test_report_readback_supplies_rendered_source_links(monkeypatch):
    html = '''
        <p><a href="#report-source-1">Source 1</a></p>
        <section id="research-sources"><ol>
        <li id="report-source-1"><a href="https://wals.info/chapter/86">Genitive chapter</a>
          <a class="citation-return" href="#citation-1">Return</a></li>
        <li id="report-source-2">A retained citation without an external link</li>
        </ol></section>
        <p><a href="https://example.org/other">Unrelated link</a></p>
    '''
    saved = {"id": "report", "html": html}
    monkeypatch.setattr(
        "grammosaic.app.reports.read_report_preview",
        Mock(return_value=SimpleNamespace(model_dump=lambda **_: dict(saved))),
    )
    host = WorkspaceTools()
    host.service = object()
    ctx = SimpleNamespace(owner="owner", research_id="research", worker_scope=None)
    for reading in ("body", "details", "figures"):
        value = host.workspace_report_read(ctx, ReportRead(report_id="report", reading=reading))
        assert [(entry["anchor"], entry["urls"]) for entry in value["value"]["source_links"]] == [
            ("report-source-1", ["https://wals.info/chapter/86"]),
            ("report-source-2", []),
        ]
        assert value["value"]["source_links"][0]["text"] == "Genitive chapter"


def test_inline_calculations_remain_readable_without_optional_source_tables():
    html = """<details class="reading-check"><summary>核对 2 项计算</summary>
    <p>估计 0.1234567</p><details><summary>完整输入</summary>
    <p>Private raw row.</p></details></details>
    <details><summary>其他材料</summary><p>Full table.</p></details>
    <p>继续正文</p>"""
    body = report_body(html)
    assert "估计 0.1234567" in body and "继续正文" in body
    assert "Private raw row." not in body and "Full table." not in body
    assert "Private raw row." in report_body(html, include_details=True)
