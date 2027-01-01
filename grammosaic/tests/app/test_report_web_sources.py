"""Normalized native web receipts use the report's ordinary source navigation."""

from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from grammosaic.app.report_narrative import (
    literature_sources,
    render_narrative,
    report_evidence,
    report_source_reading,
)
from grammosaic.research.claims import Claim
from grammosaic.research.report_content import ReportClaim, ReportDraft, ReportEvidence
from tests.fixtures.assistant.source_receipts import web_receipt


def test_method_citation_cannot_substitute_for_reading_an_empirical_source():
    from research_methods.method_references import method_references

    from grammosaic.app.report_narrative import cited_method_evidence, report_source_issues

    url = method_references("blocked-validation")[0]["url"]
    draft = ReportDraft(
        title="Source scope",
        blocks=[
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "The article reports a result.",
                        "basis": "source",
                        "qualification": "",
                        "method_references": [url],
                        "evidence_refs": ["calculation"],
                    }
                ],
            }
        ],
    )
    evidence = list(cited_method_evidence(draft))
    assert not report_source_reading(evidence[0])
    assert report_source_issues(draft, evidence)[0]["claim_path"] == draft.blocks[0].claims[0].id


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
        narrative=ReportDraft(
            title="Web report", blocks=[{"kind": "paragraph", "claims": [answer]}]
        ),
        evidence=evidence,
        research=SimpleNamespace(question="Question"),
        code_artifacts=[],
    )
    html = render_narrative(materials, "today")
    assert 'href="https://example.org/cited"' in html
    assert 'id="report-source-1"' in html
    assert 'href="#report-citation-1"' in html
    assert "Unused source" not in html and "https://example.org/unused" not in html
    assert "private-provider" not in html and "Observed search excerpt" not in html
    assert "saved-web" not in html
    assert "文献 1（检索所得）" in html


def _web_report(*uses, pointer="/data/value"):
    address = "https://example.org/article"
    item = ReportEvidence(
        reference=f"saved#{pointer}",
        tool="web.fetch",
        access="web",
        reading_scope="page_read",
        value={"source": {"kind": "web", "url": address, "title": "An article"}},
        workbench_objects=[{"kind": "passage", "id": "saved", "pointer": pointer}],
    )
    claims = [
        ReportClaim(
            text=use, basis="inference", qualification="", source_use=use,
            evidence_refs=[], source_refs=[item.reference],
        )
        for use in uses
    ]
    materials = SimpleNamespace(
        narrative=ReportDraft(
            title="Study", blocks=[{"kind": "paragraph", "claims": [item]} for item in claims]
        ),
        evidence=[item],
        code_artifacts=[],
    )
    doc = BeautifulSoup(render_narrative(materials, "today"), "html.parser")
    assert len(doc.select(f'#research-sources a[href="{address}"]')) == 1
    return doc


@pytest.mark.parametrize("use", ["lead", "bibliography"])
def test_identifying_a_work_does_not_claim_a_saved_quotation(use):
    doc = _web_report(use)
    assert doc.select_one(".report-claim a")["data-report-target"] == "report-source-1"
    assert not doc.select(".source-position, [data-workbench-object]")
    assert "引文" not in doc.get_text()


def test_one_reference_can_locate_a_work_and_support_a_separate_passage():
    doc = _web_report("bibliography", "passage", pointer="/data/value/passages/0")
    links = doc.select(".report-claim a")
    assert [link["data-report-target"] for link in links] == [
        "report-source-1", "report-source-1-reading-1",
    ]
    for link in links:
        target = doc.find(id=link["data-report-target"])
        assert target.find("a", href="#" + link["id"])
    assert len(doc.select(".source-position [data-workbench-object]")) == 1
    assert "查看保存原文" in doc.get_text()


def test_whole_web_reading_is_not_presented_as_a_located_quotation():
    doc = _web_report("passage")
    assert "引文" not in doc.get_text()
    link = doc.select_one(".source-position [data-workbench-object]")
    assert link.get_text() == "查看保存的网页内容"


def test_page_range_keeps_its_meaning_in_report_bibliography():
    from types import SimpleNamespace
    evidence = SimpleNamespace(tool="literature.read", reference="source", value={
        "source": {"title": "Example", "authors": "Author", "year": 2025},
        "location": {"page_start": 3, "page_end": 7},
    })
    entries = literature_sources([evidence])[0][1]
    assert "文件页：3–7" in entries
    assert "3" not in entries and "7" not in entries

@pytest.mark.parametrize("tool", ["literature.web", "literature.read"])
def test_search_service_wording_remains_attributed_after_freezing_and_rendering(tool):
    url = "https://example.org/identified"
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
    draft = ReportDraft(
        title="Report",
        blocks=[
            {
                "kind": "paragraph",
                "claims": [
                    Claim(
                        text="This search identifies a possible source.",
                        basis="source",
                        evidence_refs=[ref],
                        qualification="",
                    )
                ],
            }
        ],
    )
    materials = SimpleNamespace(narrative=draft, evidence=[evidence], code_artifacts=[],
                                research=SimpleNamespace(question="Question"))
    html = render_narrative(materials, "today")
    assert "文献 1（检索服务概述）" in html
    assert f'href="{url}"' in html


@pytest.mark.parametrize(("pointer", "expected"), [
    ("", "located_source_text"), ("/data/value/content/hit", "located_source_text"),
    ("/data/value/content/hit/source_text", "located_source_text"),
    ("/data/value/content/hit/id", "citation_only"), ("/data/value/source/title", "citation_only"),
])
def test_cited_part_has_the_same_scope_in_memory_directory_and_report(pointer, expected):
    from grammosaic.assistant.workflows.evidence_directory import evidence_reading
    from grammosaic.research.evidence_readings import resolve, selected_source_observation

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
    from grammosaic.research.evidence_readings import (
        selected_source_observation,
        web_reading_purpose,
    )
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

    artifact = web_receipt("https://example.org/work")
    artifact.update(status="ok", result_ref="W")
    artifact["data"]["value"]["content"]["summary"] = "Service summary"
    artifact["data"]["value"]["reading"]["text_origins"] = {
        "summary": "search_service_summary", "snippet": "search_result_excerpt",
    }
    ref = f"W#/data/value/content/{field}"
    entry = located_writing_source(ref, {"W": artifact}.get)
    assert entry["reading_kind"] == "web_discovery"
    assert entry["citation"]["text_origins"] == {field: origin}
    assert entry["citation"]["scope"] == "search_snippet"
    assert entry["citation"]["source_ref"] == ref


def test_reopening_a_page_does_not_promote_a_selected_heading_to_body_text():
    from grammosaic.assistant.tasks.writing_sources import located_writing_source
    from grammosaic.research.evidence_readings import public_document_reading

    page = {"tool": "web.fetch", "status": "ok", "data": {"value": {
        "title": "Paper", "url": "https://example.org/work", "passages": ["# Paper", "Body text."],
        "reading_scope": "returned_page_text",
    }}}
    read = {"tool": "literature.read", "result_ref": "R", "status": "ok",
            "data": {"value": public_document_reading(page, "")}}
    for i, scope in enumerate(("title_only", "page_read")):
        direct = report_evidence(f"P#/data/value/passages/{i}", page, None)
        ref = f"R#/data/value/content/passages/{i}"
        reopened = report_evidence(ref, read, None)
        assert direct.reading_scope == reopened.reading_scope == scope
        assert report_source_reading(reopened) == bool(i)
        entry = located_writing_source(ref, {"R": read}.get)
        assert (entry or {}).get("reading_kind") == ("web_source" if i else None)


def test_reopened_web_abstract_and_body_retain_their_own_scope_in_the_report():
    from grammosaic.research.evidence_readings import public_document_reading

    page = {"tool": "web.fetch", "status": "ok", "data": {"value": {
        "title": "Article", "url": "https://example.org/article",
        "passages": ["Summary text.", "Body text."],
        "locations": [{"part": "abstract", "section_path": ["Abstract"]},
                      {"section_path": ["Results"]}],
    }}}
    read = {"tool": "literature.read", "status": "ok",
            "data": {"value": public_document_reading(page, "")}}
    for i, scope in enumerate(("abstract_only", "page_read")):
        direct = report_evidence(f"P#/data/value/passages/{i}", page, None)
        reopened = report_evidence(f"R#/data/value/content/passages/{i}", read, None)
        assert direct.reading_scope == reopened.reading_scope == scope
        assert direct.value["location"] == reopened.value["location"]
        assert "locations" not in reopened.model_dump_json()


@pytest.mark.parametrize("pages", [(4, 25), (4, 4)])
def test_one_confirmed_work_has_separate_links_for_each_original_passage(pages):
    url = "https://example.org/grammar"
    artifact = {"tool": "web.fetch", "status": "ok", "data": {"value": {
        "title": "Grammar", "url": url, "passages": ["one", "two"],
        "locations": [{"page": page} for page in pages], "reading_scope": "returned_page_text",
    }}}
    artifact["result_ref"] = "result:grammar"
    entries = []
    for i in range(2):
        ref = f"result:grammar#/data/value/passages/{i}"
        item = report_evidence(ref, artifact, "one" if not i else "two")
        item.value["work"] = {"work_id": "book", "title": "Grammar",
                              "authors": [{"family": "Smith", "given": "A."}], "year": 2025}
        entries.append(item)
    answer = Claim(text="Two locations.", basis="source", qualification="",
                   evidence_refs=[e.reference for e in entries])
    materials = SimpleNamespace(
        narrative=ReportDraft(title="A", blocks=[{"kind": "paragraph", "claims": [answer]}]),
        evidence=entries,
        research=SimpleNamespace(question="Q"),
        code_artifacts=[],
    )
    html = render_narrative(materials, "today")
    assert html.count('id="report-source-1"') == 1
    assert html.count('href="https://example.org/grammar"') == 1
    assert 'target="_blank" rel="noopener noreferrer"' in html
    for n, page in enumerate(pages, 1):
        where = f"文件第 {page} 页" + (f"（引文 {n}）" if pages[0] == pages[1] else "")
        label = f"Smith（2025）　{where}"
        assert f'aria-label="{label}">{label}</a>' in html
        assert f"<strong>{where}</strong>" in html
        assert f'data-report-target="report-source-1-reading-{n}"' in html
        assert f'id="report-source-1-reading-{n}"' in html
        assert f'href="#report-citation-{n}"' in html
    assert html.count('data-workbench-object=') == 2
    notes = BeautifulSoup(html, "html.parser").select(".source-position small")
    assert [note.get_text(strip=True) for note in notes] == ["网页读件", "网页读件"]


def test_confirmed_printed_page_keeps_file_position_and_publication_range_separate():
    artifact = {
        "tool": "literature.contents", "status": "ok", "result_ref": "result:paper",
        "data": {"value": {
            "source": {"title": "Paper", "work_id": "paper"},
            "units": [{"id": "unit:1", "page": 2, "text": "Quoted book (2002, p. 40)."}],
        }},
    }
    ref = "result:paper#/data/value/units/0/text"
    item = report_evidence(ref, artifact, "Quoted book (2002, p. 40).")
    item.value["work"] = {
        "work_id": "paper", "title": "Paper", "pages": "43–88", "locator": {"page_label": "44"},
    }
    answer = Claim(text="An example.", basis="source", qualification="", evidence_refs=[ref])
    materials = SimpleNamespace(
        narrative=ReportDraft(title="A", blocks=[{"kind": "paragraph", "claims": [answer]}]),
        evidence=[item],
        research=SimpleNamespace(question="Q"),
        code_artifacts=[],
    )
    doc = BeautifulSoup(render_narrative(materials, "today"), "html.parser")
    record = doc.select_one("#report-source-1")
    assert "出版页码：43–88" in record.get_text()
    assert record.select_one(".source-position strong").get_text() == "印刷页 44"
    assert "文件页：2" in record.get_text() and "40" not in record.get_text()
    assert record.get_text().count("44") == 1


def test_same_author_and_year_with_identical_section_labels_certify_distinct_works():
    from grammosaic.app.report_narrative import claim_html

    claim = Claim(text="Compare.", basis="source", qualification="", evidence_refs=["one", "two"])
    html = claim_html(claim, {
        "one": ("report-source-2", "Smith（2025）　第 1 节"),
        "two": ("report-source-6", "Smith（2025）　第 1 节"),
    })
    for n in (2, 6):
        label = f"Smith（2025）　第 1 节（文献 {n}）"
        assert f'href="#report-source-{n}" aria-label="{label}">{label}</a>' in html


def test_inline_chapter_byline_does_not_credit_volume_editors():
    from grammosaic.app.report_narrative import _author_year, _reading_label

    chapter = {"title": "Contribution", "authors": "Chapter Author"}
    source = {"chapter": chapter, "authors": ["First Editor", "Second Editor"], "year": 2020}
    item = SimpleNamespace(value={"source": source, "location": {"section": "2.1. Usage"}})
    assert _author_year(item) == "Chapter Author（2020）"
    assert _reading_label(item, 4) == ("第 2.1 节", set())
    chapter.update(year=2019, authors=[{"family": "Author"}])
    assert _author_year(item) == "Author（2019）"
    chapter.pop("authors")
    assert not _author_year(item)
    item.value["work"] = {"authors": ["Confirmed"], "year": 2023, "chapter": "Contribution"}
    assert _author_year(item) == "Confirmed（2023）"


def test_pdf_producer_filename_is_not_a_work_title_when_citing_the_original():
    url = "https://example.org/article.pdf"
    title = "Microsoft Word - final manuscript.docx"
    value = {
        "source": {"kind": "web", "url": url, "title": title},
        "location": {"page": 5},
    }
    item = SimpleNamespace(reference="R", tool="web.fetch", value=value)
    assert literature_sources([item]) == [(["R"], [url, "文件页：5"])]
    assert value["source"]["title"] == title
    value["work"] = {"work_id": "W", "title": "A field study"}
    assert literature_sources([item]) == [(["R"], ["A field study", url, "文件页：5"])]
