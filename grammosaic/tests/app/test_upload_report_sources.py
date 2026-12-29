"""Saved uploaded literature remains a located user-provided report source."""

from grammosaic.app.report_narrative import literature_sources, report_evidence, source_entry


def receipt(page=3, purpose="literature"):
    return {
        "tool": "research.files", "status": "ok", "research_id": "study-a",
        "data": {"value": {
            "file": {"id": "upload-a", "filename": "paper.pdf", "sha256": "hash-a",
                     "purpose": purpose},
            "source": {"title": "paper.pdf", "upload_id": "upload-a", "sha256": "hash-a",
                       "purpose": purpose,
                       "url": "/api/researches/study-a/files/upload-a/download",
                       "page_start": page, "page_end": page},
            "format": "pdf", "page": page, "text": "Whole source body must not be duplicated",
        }},
    }


def test_selected_text_preserves_file_identity_without_copying_body():
    original = receipt()
    item = report_evidence("saved#/data/value/text", original, original["data"]["value"]["text"])
    assert item.value["source"]["sha256"] == "hash-a"
    assert item.value["source"]["filename"] == "paper.pdf"
    assert item.value["source"]["citation"] == "用户提供的文献"
    assert item.value["location"] == {"page_start": 3, "page_end": 3}
    assert "Whole source body" not in str(item.value)
    assert "authors" not in item.value["source"]
    assert "doi" not in item.value["source"]


def test_two_pages_group_one_uploaded_source_with_both_locations():
    items = [report_evidence(f"saved-{page}#/data/value/text", receipt(page), "passage")
             for page in (3, 7)]
    sources = literature_sources(items)
    assert len(sources) == 1
    references, entries = sources[0]
    assert references == ["saved-3#/data/value/text", "saved-7#/data/value/text"]
    assert "文件页：3" in entries
    assert "文件页：7" in entries
    assert "用户提供的文献" in entries
    assert 'href="/api/researches/study-a/files/upload-a/original#page=3"' in source_entry(
        "/api/researches/study-a/files/upload-a/original#page=3"
    )
    assert "/api/researches/study-a/files/upload-a/original#page=7" in entries
    link = source_entry("/api/researches/study-a/files/upload-a/download")
    assert link.startswith('<a href="/api/')


def test_catalog_and_data_uploads_do_not_become_literature_readings():
    from grammosaic.assistant.tasks.writing_sources import source_entries

    catalog = {"tool": "research.files", "data": {"value": {"files": [
        {"id": "upload-a", "filename": "paper.pdf", "purpose": "literature"},
    ]}}}
    item = report_evidence("catalog", catalog, catalog["data"]["value"])
    assert item.value is None
    data = report_evidence("data-read", receipt(purpose="data"), "selected data")
    assert data.value["source"]["purpose"] == "data"
    assert literature_sources([item, data]) == []
    assert not source_entries({"D": dict(receipt(purpose="data"), result_ref="D")})


def test_text_line_range_and_original_download_url_are_preserved():
    original = receipt()
    original["data"]["value"]["source"].update(line_start=31, line_end=60)
    item = report_evidence("saved#/data/value/text", original, "passage")
    assert item.value["location"]["line_start"] == 31
    assert "行号：31–60" in literature_sources([item])[0][1]
    assert "<a " not in source_entry("javascript:alert(1)")
    assert "<a " not in source_entry("//evil.example/download")


def test_prepared_passage_materializes_metadata_and_exact_anchor():
    original = receipt(7)
    value = original["data"]["value"]
    value.update(
        view="passage", passage={"passage_id": "p7-b1"},
        metadata={"status": "matched", "fields": {"authors": ["A. Researcher"], "year": 2024}},
    )
    value["source"].update(
        passage_id="p7-b1", url="/api/researches/study-a/files/upload-a/original#page=7",
    )
    item = report_evidence("saved#/data/value/text", original, value["text"])
    assert item.value["source"]["authors"] == ["A. Researcher"]
    assert item.value["location"]["passage_id"] == "p7-b1"
    entries = literature_sources([item])[0][1]
    assert {"paper.pdf", "A. Researcher", "2024"}.issubset(entries)
    assert entries.count(value["source"]["url"]) == 1
    assert entries.count("文件页：7") == 1
    value["view"] = "search"
    assert report_evidence("search", original, value).value is None


def test_upload_bibliography_keeps_distinct_papers_with_the_same_filename():
    sources = []
    for name in ("Alpha", "Beta"):
        original = receipt()
        value = original["data"]["value"]
        value["file"].update(id=name, sha256="hash-" + name)
        value["source"].update(title="Paper " + name, url=f"/api/researches/study-a/files/{name}/original#page=3")
        value["metadata"] = {"fields": {"authors": [name], "year": 2025}}
        sources.append(report_evidence(name, original, value))
    first, second = literature_sources(sources)
    assert "Paper Alpha" in first[1] and "Paper Beta" not in first[1]
    assert "Paper Beta" in second[1] and "Paper Alpha" not in second[1]
    assert all(entries.count("paper.pdf") == 1 for _, entries in (first, second))


def test_source_claim_and_bibliographic_pointer_remain_distinct_on_the_same_pdf():
    from grammosaic.app.report_narrative import report_source_reading
    from grammosaic.research.evidence_readings import selected_source_observation

    original = receipt()
    for pointer, scope in (("", "uploaded_preview"), ("/data/value/text", "uploaded_preview"),
                           ("/data/value/source/title", "citation_only"), ("/data/value/page", "citation_only")):
        acquired = selected_source_observation(original, pointer)
        result = report_evidence("saved#" + pointer, original, "value")
        assert result.reading_scope == acquired["scope"] == scope
        assert report_source_reading(result) == (scope == "uploaded_preview")
        assert result.value["source"]["upload_id"] == "upload-a"
    original["data"]["value"]["text"] = ""
    assert selected_source_observation(original, "") == {"scope": "citation_only"}


def test_exact_literal_search_block_is_already_located_original_text():
    from grammosaic.app.report_narrative import report_source_reading

    original = receipt()
    value = original["data"]["value"]
    value.pop("text")
    value.update(view="search", items=[
        {"passage_id": "first", "page": 1, "text": "Another block."},
        {"passage_id": "selected", "page": 8, "text": "Observed argument."},
    ])
    selected = report_evidence("upload#/data/value/items/1/text", original, "Observed argument.")
    assert selected.reading_scope == "uploaded_passage" and report_source_reading(selected)
    assert selected.value["location"] == {"page_start": 8, "page_end": 8, "passage_id": "selected"}
    from grammosaic.assistant.tasks.writing_sources import source_entries
    wrapped = {"tool": "evidence.result", "status": "ok", "result_ref": "selection",
               "input": {"result_ref": selected.reference}, "data": {"value": "Observed argument."}}
    assert source_entries({"upload": original}) == {}
    writing = source_entries({"upload": original, "selection": wrapped})[selected.reference]
    assert writing["reading"] == {"scope": selected.reading_scope, "location": selected.value["location"]}
    for ptr in ("", "/data/value/items", "/data/value/items/0/page", "/data/value/source/title"):
        unselected = report_evidence("upload#" + ptr, original, None)
        assert not report_source_reading(unselected)

def test_saved_upload_citation_handoff_keeps_exact_page_without_duplicating_its_text():
    from grammosaic.assistant.tasks.writing_sources import located_writing_source

    root = "result:uploaded"
    source = dict(receipt(page=8), result_ref=root)
    target = root + "#/data/value/text"
    descriptor = located_writing_source(target, {root: source}.get)["citation"]
    assert descriptor["source_ref"] == target
    assert descriptor["scope"] == "uploaded_preview"
    assert descriptor["location"]["page_start"] == 8
    assert source["data"]["value"]["text"] not in str(descriptor)
    assert not located_writing_source(root + "#/data/value/source/title", {root: source}.get)


def test_writing_directory_identifies_pdf_passages_by_file_version_and_block():
    from copy import deepcopy

    from grammosaic.assistant.tasks.writing_sources import source_entries

    direct = dict(receipt(page=8), result_ref="direct")
    value = direct["data"]["value"]
    value.update(view="passage", passage={"text": value["text"]})
    value["source"]["passage_id"] = "p8.1"
    search = deepcopy(direct)
    search["result_ref"] = "search"
    search["data"]["value"].update(view="search", items=[{"passage_id": "p8.1", "page": 8, "text": value["text"]}])
    selected = "search#/data/value/items/0"
    opened = {"tool": "evidence.result", "status": "ok", "result_ref": "reopen", "object_ref": selected,
              "data": {"value": search["data"]["value"]["items"][0]}}
    next_block = deepcopy(direct)
    next_block["result_ref"] = "neighbour"
    next_block["data"]["value"]["source"]["passage_id"] = "p8.2"
    other_version = deepcopy(direct)
    other_version["result_ref"] = "other"
    other_version["data"]["value"]["source"]["sha256"] = "other-hash"
    readings = [opened, other_version, next_block, search, direct]
    for order in (readings, reversed(readings)):
        entries = source_entries({r["result_ref"]: r for r in order})
        assert set(entries) == {ref + "#/data/value" for ref in ("direct", "neighbour", "other")}
