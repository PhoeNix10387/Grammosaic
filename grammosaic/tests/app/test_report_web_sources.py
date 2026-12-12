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


def test_method_citation_cannot_substitute_for_reading_an_empirical_source():
    from research_methods.method_references import method_references

    from grammosaic.app.report_narrative import cited_method_evidence, report_source_issues

    url = method_references("blocked-validation")[0]["url"]
    draft = ReportDraft(title="Source scope", answer={
        "text": "The article reports a result.", "basis": "source", "qualification": "",
        "method_references": [url], "evidence_refs": ["calculation"],
    })
    evidence = list(cited_method_evidence(draft))
    assert not report_source_reading(evidence[0])
    assert report_source_issues(draft, evidence)[0]["claim_path"] == "answer"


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
    assert report_source_reading(evidence) == (scope == "search_snippet")
    if pointer.endswith("/source/title"):
        assert evidence.reading_scope == "citation_only"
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
    assert "文献 1（检索所得）" in html


def test_page_range_keeps_its_meaning_in_report_bibliography():
    from types import SimpleNamespace
    evidence = SimpleNamespace(tool="literature.read", reference="source", value={
        "source": {"title": "Example", "authors": "Author", "year": 2025},
        "page_start": 3, "page_end": 7,
    })
    entries = literature_sources([evidence])[0][1]
    assert "页码：3–7" in entries
    assert "3" not in entries and "7" not in entries

@pytest.mark.parametrize("tool", ["web.search", "literature.read"])
def test_search_service_wording_remains_attributed_after_freezing_and_rendering(tool):
    url = "https://example.org/identified"
    if tool == "web.search":
        artifact = {"tool": tool, "status": "ok", "data": {"items": [{
            "url": url, "title": "Identified work", "summary": "Search service wording",
            "snippet": "A distinct excerpt",
        }]}}
        ref = "saved#/data/items/0/summary"
    else:
        artifact = web_receipt(url)
        artifact["tool"] = tool
        artifact["data"]["value"]["content"]["summary"] = "Search service wording"
        artifact["data"]["value"]["reading"]["text_origins"] = {
            "summary": "search_service_summary", "snippet": "search_result_excerpt",
        }
        ref = "saved#/data/value/content/summary"
    evidence = report_evidence(ref, artifact, "Search service wording")
    assert evidence.reading_scope == "search_snippet"
    assert evidence.value["text_origins"] == {"summary": "search_service_summary"}
    draft = ReportDraft(title="Report", answer=Claim(
        text="This search identifies a possible source.", basis="source", evidence_refs=[ref], qualification="",
    ))
    materials = SimpleNamespace(narrative=draft, evidence=[evidence], code_artifacts=[],
                                research=SimpleNamespace(question="Question"))
    html = render_narrative(materials, {}, "today", "")
    assert "文献 1（检索服务概述）" in html
    assert f'href="{url}"' in html


@pytest.mark.parametrize(("pointer", "expected"), [
    ("", "located_source_text"), ("/data/value/content/hit", "located_source_text"),
    ("/data/value/content/hit/source_text", "located_source_text"),
    ("/data/value/content/hit/id", "citation_only"), ("/data/value/source/title", "citation_only"),
])
def test_cited_part_has_the_same_scope_in_memory_directory_and_report(pointer, expected):
    from grammosaic.app.evidence.references import resolve, selected_source_observation
    from grammosaic.assistant.workflows.evidence_directory import evidence_reading

    artifact = {"tool": "literature.read", "status": "ok", "result_ref": "source", "data": {
        "value": {"source": {"title": "Book", "work_id": "book"},
                  "content": {"hit": {"source_text": "An attested construction.", "id": "block-1"}}}}}
    ref = "source#" + pointer if pointer else "source"
    resolved = resolve({"source": artifact}, ref)
    wrapper = {"tool": "evidence.result", "result_ref": "selection", "status": "ok",
               "input": {"result_ref": ref}, "data": {"value": resolved}}
    directory = evidence_reading(wrapper, {"source": artifact})
    assert directory["reading"]["scope"] == expected
    assert selected_source_observation(artifact, pointer)["scope"] == expected
    evidence = report_evidence(ref, artifact, resolved)
    assert evidence.reading_scope == expected
    assert report_source_reading(evidence) == (expected == "located_source_text")


def test_unrecorded_web_acquisition_cannot_establish_a_page_read():
    from grammosaic.app.evidence.references import selected_source_observation, web_reading_purpose
    artifact = web_receipt("https://example.org/source")
    reading = artifact["data"]["value"]
    reading.pop("reading")
    assert web_reading_purpose(reading)[0] == "located_receipt"
    assert selected_source_observation(artifact, "") == {"scope": "undetermined_source_text"}


@pytest.mark.parametrize("field,origin", [
    ("summary", "search_service_summary"), ("snippet", "search_result_excerpt"),
])
def test_adopted_web_lead_keeps_its_text_origin_when_used_for_writing(field, origin):
    from grammosaic.assistant.tasks.writing_sources import located_writing_source

    artifact = {"tool": "web.search", "status": "ok", "result_ref": "W", "data": {"items": [{
        "url": "https://example.org/work", "title": "Paper",
        "summary": "Service summary", "snippet": "Search excerpt",
    }]}}
    ref = f"W#/data/items/0/{field}"
    entry = located_writing_source(ref, {"W": artifact}.get)
    assert entry["reading_kind"] == "web_discovery"
    assert entry["citation"]["text_origins"] == {field: origin}
    assert entry["citation"]["scope"] == "search_snippet"
    assert entry["citation"]["source_ref"] == ref


def test_reopening_a_page_does_not_promote_a_selected_heading_to_body_text():
    from grammosaic.app.evidence.references import standalone_web_reading
    from grammosaic.assistant.tasks.writing_sources import located_writing_source

    page = {"tool": "web.fetch", "status": "ok", "data": {"value": {
        "title": "Paper", "url": "https://example.org/work", "passages": ["# Paper", "Body text."],
        "reading_scope": "returned_page_text",
    }}}
    read = {"tool": "literature.read", "result_ref": "R", "status": "ok",
            "data": {"value": standalone_web_reading(page, "")}}
    for i, scope in enumerate(("title_only", "page_read")):
        direct = report_evidence(f"P#/data/value/passages/{i}", page, None)
        ref = f"R#/data/value/content/passages/{i}"
        reopened = report_evidence(ref, read, None)
        assert direct.reading_scope == reopened.reading_scope == scope
        assert report_source_reading(reopened) == bool(i)
        entry = located_writing_source(ref, {"R": read}.get)
        assert (entry or {}).get("reading_kind") == ("web_source" if i else None)
