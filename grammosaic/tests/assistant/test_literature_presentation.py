"""Compact reading keeps source qualifications and makes unread context explicit."""

import copy
import json
import sqlite3

import pytest
from research_literature.preparation.chunking import source_units
from research_literature.preparation.prose_blocks import prose_blocks
from research_literature.reading.chunks import ChunkReader
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.config import ResourceConfig


def catalogue_result(**filters):
    return {
        "tool": "literature.catalogue",
        "status": "ok",
        "result_ref": "result:catalogue",
        "input": {"query": "", "priority": None, "categories": None, "work_ids": None, **filters},
        "data": {
            "items": [
                {
                    "work_id": "work:one",
                    "metadata": {
                        "title": "Scientific title",
                        "authors": ["Author"],
                        "year": 2025,
                        "source_abstract": "Complete scientific qualification. " * 500,
                    },
                    "classification": {
                        "priority": "P1",
                        "categories": ["linguistic-concepts"],
                        "reason": "Current curation basis",
                        "prior": {"reason": "Old administrative reason" * 500},
                        "batch_id": "administrative-batch",
                    },
                    "document_id": "document:one",
                    "file_available": True,
                    "readable": True,
                    "keyword_searchable": False,
                    "semantic_searchable": False,
                },
                {
                    "work_id": "work:two",
                    "metadata": {"title": "Unavailable original"},
                    "classification": {},
                    "document_id": None,
                    "file_available": False,
                    "readable": False,
                },
            ]
        },
    }


def test_catalogue_distinguishes_file_copies_title_matches_and_authorized_pdf_reads(monkeypatch):
    from types import SimpleNamespace

    from grammosaic.assistant import literature
    from grammosaic.research import web_readings

    result = catalogue_result(query="Scientific title", include_study=True)
    result["resource_versions"] = {"literature": "release"}
    book = result["data"]["items"][0]
    book.update(file_sha256="a" * 64, source_format="pdf", readable=False)
    book["metadata"].update(edition="2", publisher="Press")
    copies = [
        {"filename": "renamed.pdf", "sha256": "a" * 64},
        {"filename": "Scientific title.pdf", "sha256": "b" * 64},
        {"filename": "another.pdf", "sha256": "c" * 64},
    ]
    monkeypatch.setattr(literature, "_upload_candidates", lambda *_: copies)
    monkeypatch.setattr(web_readings, "web_candidates", lambda *_, **kw: ())
    ctx = SimpleNamespace(owner="a", research_id="r", task_id="t", results=[])
    result["data"]["study_matches"] = list(literature.study_candidates(
        None, ctx, result["input"]["query"], web_enabled=False, library_items=[book]
    ))
    view = compact(result)["data"]
    renamed, similar = view["study_matches"]
    assert renamed["same_file_as"] == ["document:one"]
    assert renamed["matched_by"] == ["file_sha256"]
    assert similar["matched_by"] == ["filename"] and "same_file_as" not in similar
    item = view["items"][0]
    assert item["metadata"]["edition"] == "2"
    assert "read" not in item and "file_sha256" not in item
    assert item["page_source"] == {"kind": "library", "id": "document:one", "release": "release"}
    book["file_available"] = False
    assert "page_source" not in compact(result)["data"]["items"][0]


def test_readable_work_has_a_direct_reader_without_requiring_a_search_index():
    from grammosaic.assistant.tools.native_bindings import direct_readers

    original = catalogue_result(query="Scientific")
    receipt = compact(original)
    first, second = receipt["data"]["items"]
    assert first["read"] == {
        "tool": "literature.contents",
        "arguments": {"document_id": "document:one", "view": "units"},
    }
    assert "read" not in second
    assert direct_readers({"literature.contents"}, receipt) == ["literature.contents"]
    assert not direct_readers({"literature.read"}, receipt)
    assert not direct_readers({"literature.contents"}, compact(catalogue_result()))


def catalogue_reread(original, pointer):
    from grammosaic.research.evidence_readings import resolve

    root = original["result_ref"]
    reference = root + ("#" + pointer if pointer else "")
    return compact(
        {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": "result:reread",
            "input": {"result_ref": reference},
            "data": {"value": resolve({root: original}, reference)},
        },
        result_lookup=lambda ref: original,
    )["data"]["value"]


def test_unfiltered_catalogue_is_complete_holdings_overview_and_parent_reads_preserve_it():
    original = catalogue_result()
    before = copy.deepcopy(original)
    overview = compact(original)["data"]
    assert original == before
    assert overview["view"] == "holdings_overview"
    assert overview["work_count"] == 2
    assert overview["availability_counts"] == {
        "file_available": 1,
        "readable": 1,
        "keyword_searchable": 0,
        "semantic_searchable": 0,
    }
    assert overview["categories"][0] == {
        "category": "linguistic-concepts",
        "work_count": 1,
        "read": {
            "tool": "literature.catalogue",
            "arguments": {"categories": ["linguistic-concepts"]},
        },
    }
    assert {item["priority"]: item["work_count"] for item in overview["priorities"]} == {
        "P1": 1,
        "unclassified": 1,
    }
    assert "source_abstract" not in json.dumps(overview)
    assert "administrative" not in json.dumps(overview)
    assert catalogue_reread(original, "")["data"] == overview
    for pointer in ("/data", "/data/items"):
        assert catalogue_reread(original, pointer) == overview


@pytest.mark.parametrize(
    "filters", [{"query": "title"}, {"categories": ["linguistic-concepts"]}, {"priority": "P1"}]
)
def test_filtered_catalogue_keeps_every_identity_and_exact_metadata_access(filters):
    original = catalogue_result(**filters)
    view = compact(original)["data"]
    assert view["work_count"] == len(original["data"]["items"])
    assert [row["work_id"] for row in view["items"]] == ["work:one", "work:two"]
    assert "source_abstract" not in view["items"][0]["metadata"]
    assert view["items"][0]["classification"] == {
        "priority": "P1",
        "categories": ["linguistic-concepts"],
    }
    assert catalogue_reread(original, "/data/items") == view["items"]
    assert (
        catalogue_reread(original, view["items"][0]["metadata_read"].split("#")[1])
        == original["data"]["items"][0]["metadata"]
    )
    assert (
        catalogue_reread(original, view["items"][0]["classification_read"].split("#")[1])
        == original["data"]["items"][0]["classification"]
    )


def broad_catalogue(term):
    result = catalogue_result(query=term, include_study=True)
    base = result["data"]["items"][0]
    result["data"]["items"] = [
        {
            **base, "work_id": f"work:{i}", "document_id": f"document:{i}",
            "metadata": {"title": f"{term} in context {i}", "year": 2000 + i},
        }
        for i in range(25)
    ]
    result["data"]["study_matches"] = [{"title": term, "kind": "upload"}]
    return result


def test_broad_catalogue_exact_titles_keep_original_paths_and_explicit_full_read():
    original = broad_catalogue("Contact")
    rows = original["data"]["items"]
    rows[16]["metadata"]["title"] = "CONTACT"
    rows[19]["metadata"]["title"] = "Contact"
    rows[19]["readable"] = False
    rows[20]["matched_chapters"] = [{
        "chapter_id": "ch-one", "chapter": {"title": "Contact"}
    }]
    before = copy.deepcopy(original)
    view = compact(original)["data"]
    assert original == before
    assert view["items_shown"] == "exact_title_or_doi"
    assert view["work_count"] == 25 and view["remaining_work_count"] == 22
    assert view["study_match_count"] == 1
    first, second, volume = view["items"]
    assert first["read"]["arguments"]["document_id"] == "document:16"
    assert "read" not in second and second["work_id"] == "work:19"
    assert volume["matched_chapters"][0]["read"]["arguments"]["chapter_id"] == "ch-one"
    assert first["metadata_read"] == "result:catalogue#/data/items/16/metadata"
    assert catalogue_reread(original, "/data/items/16/metadata") == rows[16]["metadata"]
    assert catalogue_reread(original, "")["data"] == catalogue_reread(original, "/data") == view
    read = view["all_items_read"]
    assert read["tool"] == "evidence.result"
    complete = catalogue_reread(original, read["arguments"]["result_ref"].split("#")[1])
    assert [row["work_id"] for row in complete] == [row["work_id"] for row in rows]
    assert complete[16] == first and complete[19] == second and complete[20] == volume


def test_catalogue_broad_matches_and_selected_works_preserve_access_without_false_identity():
    original = broad_catalogue("Contact")
    view = compact(original)["data"]
    assert view["items_shown"] == "first_matches"
    assert len(view["items"]) == 12 and view["remaining_work_count"] == 13
    assert len(catalogue_reread(original, "/data/items")) == 25
    original["input"]["work_ids"] = [item["work_id"] for item in original["data"]["items"]]
    selected = compact(original)["data"]
    assert "items_shown" not in selected and len(selected["items"]) == 25


def test_catalogue_broad_doi_matches_ignore_longer_identifiers_and_preserve_conflicts():
    original = broad_catalogue("https://doi.org/10.1234/Book")
    rows = original["data"]["items"]
    rows[0]["metadata"]["doi"] = "10.1234/book5"
    rows[20]["metadata"]["doi"] = "10.1234/book"
    rows[21]["metadata"]["bibliographic_url"] = "https://doi.org/10.1234/book"
    rows[21]["doi_conflict"] = True
    view = compact(original)["data"]
    assert [row["work_id"] for row in view["items"]] == ["work:20", "work:21"]
    assert view["items"][1]["doi_conflict"] is True


@pytest.mark.parametrize("separator", [": ", "：", " — "])
def test_subtitle_search_offers_scoped_main_title_despite_an_unrelated_substring(separator):
    from grammosaic.assistant.tools.contracts import CatalogueQuery

    title = f"Voice and focus{separator}An introduction"
    original = catalogue_result(
        query=title, include_study=True, priority="P2", categories=["linguistic-concepts"]
    )
    rows = original["data"]["items"]
    rows[0]["metadata"]["title"] = f"Field methods in {title} to this issue"
    rows[1]["metadata"]["title"] = "Voice and focus"
    rows[1]["matched_by"] = ["source_abstract"]
    original["data"]["study_matches"] = []
    before = copy.deepcopy(original)
    view = compact(original)["data"]
    assert before == original
    assert [row["title_match"] for row in view["items"]] == ["substring", "main_title_candidate"]
    action = view["main_title_candidates"]
    assert action["tool"] == "literature.catalogue"
    assert CatalogueQuery.model_validate(action["arguments"]).model_dump() == {
        **original["input"], "query": "Voice and focus",
    }
    assert catalogue_reread(original, "/data/items") == view["items"]
    rows.clear()
    assert compact(original)["data"]["main_title_candidates"] == action
    original["data"]["library_status"] = "unavailable"
    assert "main_title_candidates" not in compact(original)["data"]


def test_same_title_chapter_is_distinct_from_the_work_and_preserves_original_locations():
    original = broad_catalogue("Voice: An Introduction")
    rows = original["data"]["items"]
    rows[18]["matched_chapters"] = [{
        "chapter_id": "ch-two", "chapter": {"title": "Voice:  An introduction"},
    }]
    view = compact(original)["data"]
    volume, = view["items"]
    assert volume["title_match"] == "substring"
    assert volume["matched_chapters"][0]["title_match"] == "exact"
    assert volume["metadata_read"] == "result:catalogue#/data/items/18/metadata"
    assert view["main_title_candidates"]["arguments"]["query"] == "Voice"
    rows[24]["metadata"]["title"] = "VOICE: an introduction"
    view = compact(original)["data"]
    assert view["items"][1]["title_match"] == "exact"
    assert "main_title_candidates" not in view


def test_main_title_is_only_a_candidate_for_an_edition_with_a_subtitle():
    original = catalogue_result(query="Voice")
    rows = original["data"]["items"]
    rows[0]["metadata"]["title"] = "VOICE: New perspectives"
    rows[1]["metadata"]["title"] = "Voice"
    view = compact(original)["data"]
    assert [r["title_match"] for r in view["items"]] == ["main_title_candidate", "exact"]
    assert "main_title_candidates" not in view


@pytest.mark.parametrize("query", ["doi:10.1234/book:part", "https://doi.org/10.1234/book", "https://example.org/book"])
def test_identifier_and_url_lookups_do_not_offer_a_title_search(query):
    original = catalogue_result(query=query)
    original["data"]["items"] = []
    assert "main_title_candidates" not in compact(original)["data"]


def test_exact_work_catalogue_preserves_full_abstract_and_defers_curation_history():
    original = catalogue_result(work_ids=["work:one", "work:two"])
    view = compact(original)["data"]
    assert view["view"] == "selected_work_metadata"
    assert view["items"][0]["metadata"] == original["data"]["items"][0]["metadata"]
    assert view["items"][0]["classification"]["reason"] == "Current curation basis"
    assert "prior" not in view["items"][0]["classification"]
    assert catalogue_reread(original, "/data/items/0") == original["data"]["items"][0]


def test_empty_explicit_catalogue_scope_remains_no_matches_not_global_overview():
    original = catalogue_result(work_ids=[])
    original["data"]["items"] = []
    assert compact(original)["data"]["items"] == []
    assert compact(original)["data"]["work_count"] == 0


def sample(blocks):
    parsed = {
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {
                        "type": kind,
                        "index": index,
                        "bbox": [0, 0, 1, 1],
                        "content": [{"type": "text", "content": text}],
                    }
                    for index, (kind, text) in enumerate(blocks)
                ],
            }
        ]
    }
    record = {
        "document_id": "doc",
        "work_id": "work",
        "file_sha256": "a" * 64,
        "preferred": "raw",
        "limitations": [{"kind": "known_limit"}],
    }
    return source_units(parsed, record, "b" * 64, [])[0]


def presented(content):
    result = {
        "tool": "literature.read",
        "result_ref": "result:read",
        "data": {"value": {"source": {"document_id": "doc"}, "content": content}},
    }
    original = copy.deepcopy(result)
    view = compact(result)
    assert result == original
    assert view["expand"] == {
        "tool": "evidence.result",
        "arguments": {"result_ref": "result:read"},
    }
    return view["data"]["content"]


def reader_for(tmp_path, units, parents, chunks):
    path = tmp_path / "reading.sqlite"
    with sqlite3.connect(path) as db:
        for table, records in (("units", units), ("parents", parents), ("chunks", chunks)):
            db.execute(f"CREATE TABLE {table}(id TEXT PRIMARY KEY,payload TEXT)")
            db.executemany(
                f"INSERT INTO {table} VALUES (?,?)",
                [(r["id"], json.dumps(r)) for r in records],
            )
    return ChunkReader(path)


def test_related_units_and_deferred_context_remain_distinct_from_support(tmp_path):
    units = sample(
        [
            ("paragraph_title", "Methods"),
            ("text", "First paragraph. " * 160),
            ("code", "x = y"),
            ("text", "Second paragraph. " * 160),
            ("table", "<table><tr><td>" + "large object " * 1000 + "</td></tr></table>"),
            ("text", "Third paragraph. " * 160),
        ]
    )
    chunks = prose_blocks(units)
    reader = reader_for(tmp_path, units, [], chunks)
    try:
        hit = next(c for c in chunks if "Second paragraph" in c["source_text"])
        content = reader.context(hit["id"], adjacent=True, max_extra_budget=0)
        view = presented(content)
        assert content["related_units"] and content["deferred_context_ids"]
        assert content["deferred_neighbor_ids"] and not content["adjacent_blocks"]
        for field in ("relationship", "deferred_context_ids", "deferred_neighbor_ids"):
            assert view[field] == content[field]
        assert view["relationship"] == "same_local_section_not_verified_semantic_link"
        assert view["reading_span"] is None
        assert view["related_units"] == content["related_units"]
        assert view["related_units"][0]["kind"] == "code"
        assert view["related_units"][0]["limitations"] == [{"kind": "known_limit"}]
        adjacent = reader.context(hit["id"], adjacent=True, max_extra_budget=2000)
        adjacent_view = presented(adjacent)
        assert adjacent_view["adjacent_blocks"]
        assert [c["id"] for c in adjacent_view["adjacent_blocks"]] == [
            c["id"] for c in adjacent["adjacent_blocks"]
        ]
        unit = presented(reader.unit_context(units[2]["id"]))
        assert unit["relationship"] == "neighboring_source_units_not_verified_semantic_link"
        assert unit["hit"] == units[2]
        assert "reading_span" not in unit and "precision" not in unit["hit"]
    finally:
        reader.close()


def test_existing_block_precision_is_retained_without_upgrade():
    unit = sample([("text", "A source qualification.")])[0]
    unit["precision"] = "block"
    assert presented(unit) == unit


def test_selected_reader_directory_and_quote_boundaries():
    # Read-only regression on the selected release: no pipeline, model or provider calls.
    with LiteratureKnowledgeBase(ResourceConfig().literature_root) as library:
        if library.release.get("empty"):
            assert not library.documents
            pytest.skip("A nonempty library is required to verify source quotation boundaries")
        document = next(iter(library.documents))
        page = library.contents(document, limit=1)
        assert len(page["units"]) == 1 and page["offset"] == 0
        assert page["next_offset"] == 1
        following = library.contents(document, offset=page["next_offset"], limit=1)
        assert following["offset"] == 1 and following["total"] == page["total"]
        assert following["units"][0]["id"] != page["units"][0]["id"]
        from grammosaic.assistant.tasks.writing_sources import source_entries
        from grammosaic.research.evidence_readings import selected_source_observation

        # Pagination includes page furniture. Select actual prose for the quotation.
        units = library.contents(document)["units"]
        unit = next(u for u in units if u["role"] == "body" and u["kind"] == "text" and u["text"])
        quote = library.quote(document, unit["id"], 0, 1, unit["text_sha256"])
        assert quote["text"] == unit["text"][:1]
        assert quote["source"]["document_id"] == document
        assert quote["source"]["work_id"] == page["source"]["work_id"]
        receipt = {"status": "ok", "tool": "literature.quote", "result_ref": "E1",
                   "data": {"value": quote}}
        assert selected_source_observation(receipt, "/data/value/text") == {"scope": "located_quotation"}
        assert selected_source_observation(receipt, "/data/value/source/title") == {"scope": "citation_only"}
        reading = source_entries({"E1": receipt})["E1"]["reading"]
        assert reading["scope"] == "located_quotation"
        assert {key: reading["location"][key] for key in ("unit_id", "start", "end")} == {
            "unit_id": unit["id"], "start": 0, "end": 1}
        assert quote["precision"] == "block"
        assert quote["limitations"] == unit["limitations"]
        assert quote["page"] == unit["page"] and quote["file_sha256"] == unit["file_sha256"]
        for margin in (u for u in units if u["role"] == "marginal" and u["text"]):
            label = library.quote(document, margin["id"], 0, 1, margin["text_sha256"])
            label_receipt = {**receipt, "data": {"value": label}}
            assert label["text"] == margin["text"][:1]
            assert selected_source_observation(label_receipt, "/data/value/text") == {"scope": "citation_only"}
            assert not source_entries({"E1": label_receipt})
        with pytest.raises(ValueError, match="checksum"):
            library.quote(document, unit["id"], 0, 1, "bad")
        for start, end in ((-1, 1), (0, 0), (0, len(unit["text"]) + 1)):
            with pytest.raises(ValueError, match="offsets"):
                library.quote(document, unit["id"], start, end, unit["text_sha256"])
        with pytest.raises(KeyError):
            library.quote("../private", unit["id"], 0, 1, unit["text_sha256"])
        other_document = next(d for d in library.documents if d != document)
        with pytest.raises(KeyError):
            library.quote(other_document, unit["id"], 0, 1, unit["text_sha256"])


def test_saved_units_open_all_selected_wording_without_expanding_layout_records():
    from grammosaic.assistant.tools.contracts import PassageLookup
    from grammosaic.research.passages import locate

    units = [
        {
            "id": f"unit:{i}", "section_path": [f"Section {i}"], "page": 19 + i,
            "text": f"Example {i}\n" + "人称代词、格与一致。 " * 132 + "\n  end",
            "raw": {"unrelated": "LAYOUT_SENTINEL" * 200}, "segments": [i],
        }
        for i in range(22)
    ]
    root = "result:selected"
    original = {
        "tool": "literature.contents", "status": "ok", "result_ref": root,
        "data": {"value": {"source": {"title": "Collection", "document_id": "one"},
                           "offset": 41, "total": 128, "next_offset": 63, "units": units}},
    }
    view = compact(original)["data"]["value"]
    saved = catalogue_reread(original, "")
    for index in (view, saved):
        assert "人称代词" not in str(index) and "LAYOUT_SENTINEL" not in str(index)
        reader = index["text_read"]
        assert reader["tool"] == "evidence.find_passages"
        args = PassageLookup(**reader["arguments"])
        assert args.result_ref == root
        match = locate(original, args)
        assert match["next_offset"] is None and match["line_count"] == args.limit
        refs = [f"{root}#/data/value/units/{i}/text" for i in range(len(units))]
        assert match["matched_passages"] == refs
        assert [match["original_text"][ref] for ref in refs] == [u["text"] for u in units]
        assert [p["page"] for p in match["locations"]] == list(range(19, 41))
        assert catalogue_reread(original, index["full_read_ref"].split("#")[1]) == units
        assert index["offset"] == 41 and index["next_offset"] == 63


@pytest.mark.parametrize("web", [True, False])
def test_whole_saved_reading_points_to_exact_text_and_preserves_full_read(web):
    from grammosaic.research.evidence_readings import saved_library_unit
    text = "The original author's argument. " * 150
    if web:
        value = {"title": "Article", "url": "https://example.org/p", "passages": ["## Section", text]}
    else:
        value = {"source": {"title": "Book", "document_id": "one"}, "offset": 89, "total": 600,
                 "units": [{"page": 20, "section_path": ["Chapter"], "kind": "paragraph_title", "text": "Chapter"},
                           {"page": 21, "section_path": ["Chapter"], "kind": "paragraph", "text": text}]}
    original = {"tool": "web.fetch" if web else "literature.contents", "status": "ok",
                "result_ref": "result:old", "data": {"value": value}}
    index = catalogue_reread(original, "")
    assert index == catalogue_reread(original, "/data/value")
    assert text not in str(index)
    section = index["sections"][0]
    ref = section["first_text_ref"].split("#")[1]
    assert catalogue_reread(original, ref) == text
    assert catalogue_reread(original, index["full_read_ref"].split("#")[1]) == value["passages" if web else "units"]
    if not web:
        assert section["pages"] == [20, 21]
        located = saved_library_unit(original, ref)
        assert located["content"]["text"] == text and located["reading"]["location"]["page"] == 21


def test_unit_list_retains_all_text_and_distinguishes_shared_from_mixed_metadata():
    from grammosaic.research.evidence_readings import resolve
    units = [
        {"id": "a", "work_id": "work", "document_id": "doc", "file_sha256": "v1",
         "page": 2, "text": "Claim.", "raw": {"body": "Claim."}},
        {"id": "b", "work_id": "work", "document_id": "doc", "file_sha256": "v2",
         "page": 3, "text": "Qualification.", "limitations": ["uncertain"]},
    ]
    original = {"tool": "literature.contents", "status": "ok", "result_ref": "E7",
                "data": {"value": {"units": units, "total": 9, "offset": 2, "next_offset": 4}}}
    page = compact(original)["data"]["value"]
    assert page["shared_unit_metadata"] == {"document_id": "doc", "work_id": "work"}
    assert page["next_offset"] == 4
    assert [{k: v for k, v in row.items() if k not in {"text_ref", "unit_ref"}}
            for row in page["units"]] == [
                {k: v for k, v in unit.items() if k not in {"work_id", "document_id", "raw"}}
                for unit in units
            ]
    assert resolve({"E7": original}, page["full_units_ref"]) == units
    for projected, unit in zip(page["units"], units, strict=True):
        assert resolve({"E7": original}, projected["text_ref"]) == unit["text"]
        assert resolve({"E7": original}, projected["unit_ref"]) == unit


@pytest.mark.parametrize("name", ["literature.hybrid", "literature.keyword"])
def test_search_hit_reread_keeps_full_passage_and_exact_source_siblings(name):
    text = "A complete original passage. " * 200
    hit = {"id": "fragment", "section_path": ["Pronouns"], "page": 0, "source_text": text,
           "text": "indexed rendering", "quote_mode": "Resolve source spans", "spans": [{"unit": 3}]}
    item = {"source": {"work_id": "w", "title": "Original", "year": 2001, "venue": "Example Journal"}, "hit": {"text": text},
            "context": {"hit": hit, "related_units": [{"text": "Example printed in a table"}]}}
    original = {"status": "ok", "tool": name, "result_ref": "E12", "data": {"items": [item]}}
    pointer = "/data/items/0"
    view = catalogue_reread(original, pointer)
    assert view["text"] == text and str(view).count(text) == 1
    assert view["location"]["page"] == 0 and view["location"]["quote_mode"] == hit["quote_mode"]
    assert view["source"] == item["source"]
    assert view["related"] == {"related_units": 1}
    summary, = compact(original)["data"]["items"]
    assert summary["context_ref"] == view["context_ref"]
    assert catalogue_reread(original, view["context_ref"].split("#")[1]) == item["context"]
    assert catalogue_reread(original, pointer + "/hit/text") == text
    assert catalogue_reread(original, "/data") == compact(original)["data"]
    original["resource_versions"] = {"literature": "frozen-library"}
    assert compact(original)["data"]["sources"][0]["release"] == "frozen-library"
    assert catalogue_reread(original, pointer)["source"]["release"] == "frozen-library"


def test_opening_html_passage_keeps_chapter_authorship_and_true_locator():
    from grammosaic.assistant.workflows.literature_feedback import search_passage

    chapter = {"id": "2", "title": "Chapter", "authors": "Chapter author", "url": "https://example.org/2"}
    item = {"source": {"title": "Book", "authors": ["Editor"], "chapter": chapter, "location_kind": "chapter"},
            "context": {"hit": {"text": "Actual passage", "section": "p3:b4", "section_path": ["Book", "Chapter", "Examples"], "pages": [3]}}}
    result = search_passage(item, "E7#/data/items/0")
    assert result["source"]["chapter"] == chapter
    assert result["location"] == {"section": "Examples", "section_path": ["Book", "Chapter", "Examples"]}


def test_passage_identity_survives_a_different_query_and_distinguishes_reading_from_discovery():
    from grammosaic.assistant.workflows.search_feedback import SearchOverlap

    window = SearchOverlap()
    source = {"document_id": "doc", "file_sha256": "file-version"}
    def hit(ref, phrase, block="chunk:one", edition=source):
        return {"tool": "literature.keyword", "status": "ok", "result_ref": ref,
                "data": {"sources": [edition], "items": [{"source_index": 0,
                    "source_ref": ref + "#/data/items/0", "passage_id": block, "excerpt": phrase}]}}
    def item(event):
        return window.project(event)["data"]["items"][0]
    first = hit("E1", "First excerpt.")
    assert "passage_previously_read" not in item(first)
    second = item(hit("E2", "Different excerpt from the same original."))
    assert second["source_ref"] == "E1#/data/items/0"
    assert second["hit_ref"] == "E2#/data/items/0"
    assert "passage_previously_read" not in second
    read = {"tool": "evidence.result", "status": "ok", "result_ref": "E3",
            "data": {"value": {"source": source, "location": {"id": "chunk:one"}, "text": "Entire paragraph."}}}
    window.project(read)
    assert "passage_previously_read" not in item(hit("E2b", "Same shape from an unrelated table."))
    read["projection"] = "selected_search_passage"
    read["object_ref"] = "E1#/data/items/0"
    window.project(read)
    later = hit("E4", "Another excerpt.")
    assert item(later)["passage_previously_read"] is True
    assert item(later)["source_ref"] == "E1#/data/items/0"
    assert "passage_previously_read" not in item(hit("E5", "Another excerpt.", block="chunk:two"))
    assert "passage_previously_read" not in item(hit("E6", "Another excerpt.", edition={**source, "file_sha256":"revised"}))
    messages = [{"type":"function_call","call_id":"last","name":"literature__keyword"},
                {"type":"function_call_output","call_id":"last","output":json.dumps(window.project(later))}]
    rebuilt = json.loads(window.rebuild(messages)[1]["output"])
    row = rebuilt["data"]["items"][0]
    assert "passage_previously_read" not in row and "hit_ref" not in row
    assert row["source_ref"] == "E4#/data/items/0"
