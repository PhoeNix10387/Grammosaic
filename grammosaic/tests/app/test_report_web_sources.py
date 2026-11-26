"""Normalized native web receipts use the report's ordinary source navigation."""

from hashlib import sha256
from types import SimpleNamespace

import pytest

from grammosaic.app.report_narrative import (
    ReportDraft,
    literature_sources,
    render_narrative,
    report_evidence,
    report_source_reading,
)
from grammosaic.research.claims import Claim


def web_receipt(url, *, scope="search_snippet", title="Typology overview"):
    # Minimal faithful normalized receipt: provider transport fields stay outside source.
    return {
        "tool": "literature.web",
        "input": {"url": url},
        "data": {
            "value": {
                "source": {
                    "kind": "web",
                    "work_id": "web:" + sha256(url.encode()).hexdigest(),
                    "title": title,
                    "url": url,
                    "authors": [],
                },
                "reading": {"scope": scope},
                "content": {"snippet": "Observed search excerpt"}
                if scope == "search_snippet"
                else {},
                "signature": "private-provider-signature",
                "private_reasoning": "private-provider-reasoning",
            }
        },
    }


@pytest.mark.parametrize(
    "scope, pointer",
    [
        ("search_snippet", "/data/value/content/snippet"),
        ("page_read", "/data/value/source/title"),
        ("citation_only", "/data/value"),
    ],
)
def test_web_receipt_descendants_retain_only_actual_bibliography(scope, pointer):
    artifact = web_receipt("https://example.org/typology", scope=scope)
    resolved = artifact
    for token in pointer[1:].split("/"):
        resolved = resolved[token]
    reference = "web-receipt#" + pointer
    evidence = report_evidence(reference, artifact, resolved)
    assert report_source_reading(evidence) == (scope != "citation_only")
    assert literature_sources([evidence]) == [
        ([reference], ["Typology overview", "https://example.org/typology"])
    ]
    projected = evidence.model_dump_json()
    assert "private-provider" not in projected
    assert "Observed search excerpt" not in projected
    assert "page" not in evidence.value
    assert "year" not in evidence.value["source"]
    assert "authors" not in evidence.value["source"]


def test_web_sources_group_receipts_by_url_and_keep_distinct_pages():
    receipts = [
        web_receipt(url)
        for url in [
            "https://example.org/Page",
            "https://example.org/Page",
            "https://example.org/page",
        ]
    ]
    evidence = [report_evidence(str(i), receipt, receipt) for i, receipt in enumerate(receipts)]
    assert [refs for refs, _ in literature_sources(evidence)] == [["0", "1"], ["2"]]
    assert all(
        text == ["Typology overview", receipts[int(refs[0])]["input"]["url"]]
        for refs, text in literature_sources(evidence)
    )
    # Legacy metadata without an assigned web work_id must also preserve page identity.
    for receipt in receipts:
        del receipt["data"]["value"]["source"]["work_id"]
    evidence = [report_evidence(str(i), receipt, receipt) for i, receipt in enumerate(receipts)]
    assert [refs for refs, _ in literature_sources(evidence)] == [["0", "1"], ["2"]]


def test_web_report_lists_only_cited_sources_with_native_return_links():
    cited = web_receipt("https://example.org/cited")
    unused = web_receipt("https://example.org/unused", title="Unused source")
    reference = "saved-web#/data/value/content/snippet"
    evidence = [
        report_evidence(reference, cited, "Observed search excerpt"),
        report_evidence("unused-web", unused, unused),
    ]
    answer = Claim(
        text="A sourced observation.", basis="source", evidence_refs=[reference], qualification=""
    )
    materials = SimpleNamespace(
        narrative=ReportDraft(title="Web report", answer=answer),
        evidence=evidence,
        research=SimpleNamespace(question="Question"),
        code_artifacts=[],
    )
    html = render_narrative(materials, {}, "today", "Appendix")
    assert 'href="https://example.org/cited"' in html
    assert 'id="report-source-1"' in html
    assert 'href="#report-citation-1"' in html
    assert "Unused source" not in html and "https://example.org/unused" not in html
    assert "private-provider" not in html and "Observed search excerpt" not in html
    assert "saved-web" not in html


def test_page_range_keeps_its_meaning_in_report_bibliography():
    from types import SimpleNamespace
    evidence = SimpleNamespace(tool="literature.read", reference="source", value={
        "source": {"title": "Example", "authors": "Author", "year": 2025},
        "page_start": 3, "page_end": 7,
    })
    entries = literature_sources([evidence])[0][1]
    assert "页码：3–7" in entries
    assert "3" not in entries and "7" not in entries
