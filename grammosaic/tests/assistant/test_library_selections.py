"""Cross-check the work, the selected passage and eligibility for citation on every surface."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.report_narrative import (
    literature_sources,
    report_evidence,
    report_source_reading,
)
from grammosaic.assistant.tasks.object_readings import literature_selection
from grammosaic.assistant.tasks.writing_sources import located_writing_source, source_entries
from grammosaic.assistant.tools.contracts import PassageLookup
from grammosaic.assistant.workflows.evidence_directory import evidence_reading
from grammosaic.assistant.workflows.literature_feedback import (
    literature_catalogue_view,
    literature_reading,
    literature_search_view,
)
from grammosaic.assistant.workflows.search_feedback import SearchOverlap
from grammosaic.research import evidence_readings as references
from grammosaic.research.library_readings import library_reading
from grammosaic.research.passages import locate
from grammosaic.research.source_locations import located_source


def source(**fields):
    return {
        "work_id": "one",
        "document_id": "D",
        "file_sha256": "a" * 64,
        "title": "Book",
        "release": "R",
        "reading_id": "b" * 64,
        **fields,
    }


def receipt(tool, **data):
    return {"tool": tool, "status": "ok", "data": data, "result_ref": "L"}


def test_catalogue_metadata_identifies_one_work_without_authorizing_a_passage():
    from grammosaic.app.report_narrative import report_source_issues
    from grammosaic.research.report_content import ReportDraft

    first = {
        "work_id": "W", "metadata": {
            "title": "First article", "pages": "43–88", "doi": "10.1234/book",
            "bibliographic_url": "https://doi.org/10.1234/book",
            "source_abstract": "Unexamined abstract",
        },
        "classification": {"priority": "P1"},
    }
    other = {**first, "work_id": "B", "metadata": {"title": "Other article"}}
    entry = receipt("literature.catalogue", items=[first, other])
    entry["input"] = {"query": "First article"}
    ref = literature_catalogue_view(entry)["items"][0]["metadata_read"]
    assert ref == "L#/data/items/0/metadata"
    evidence = report_evidence(ref, entry, references.resolve({"L": entry}, ref))
    assert evidence.reading_scope == "catalogue" and not report_source_reading(evidence)
    assert evidence.value["source"]["work_id"] == "W"
    assert "Unexamined" not in str(evidence.value) and "Other article" not in str(evidence.value)
    assert literature_sources([evidence])[0][1] == [
        "First article", "出版页码：43–88", "10.1234/book",
    ]
    for use in ("lead", "bibliography", "empirical", "passage", "author_view"):
        draft = ReportDraft(
            title="Identification",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        {
                            "text": "Source attribution.",
                            "basis": "source",
                            "source_use": use,
                            "evidence_refs": [ref],
                            "source_refs": [ref],
                            "qualification": "",
                        }
                    ],
                }
            ],
        )
        issues = report_source_issues(draft, [evidence])
        assert bool(issues) == (use not in {"lead", "bibliography"})
    for pointer in (
        "", "/data/items", "/data/items/0/classification", "/data/items/0/metadata/missing"
    ):
        assert not references.selected_source_observation(entry, pointer)
        assert not literature_sources([report_evidence("L#" + pointer, entry, None)])


def test_file_pages_survive_reopening_without_extending_a_selected_passage():
    units = [
        {"id": f"unit:{i}", "text": "Quoted book, p. 40", "page": number, "section_path": ["I"]}
        for i, number in enumerate((2, 2, 5))
    ]
    page = {"source": source(pages="43–88"), "offset": 11, "units": units}
    direct = receipt("literature.contents", value=page)
    opened = receipt("literature.read", value={"source": page["source"], "content": page})
    for entry, path in [(direct, "/data/value"), (opened, "/data/value/content")]:
        selected = library_reading(entry, path)
        position = literature_reading(selected, "L")["reading"]["location"]
        assert position == {"pages": [2, 5], "sections": [["I"]], "offset": 11, "count": 3}
        whole = report_evidence("L#" + path, entry, page)
        assert whole.value["location"]["pages"] == [2, 5]
        assert "文件页：2、5" in literature_sources([whole])[0][1]
        text = report_evidence("L#" + path + "/units/1/text", entry, units[1]["text"])
        assert text.value["location"] == {"id": "unit:1", "page": 2}
        assert literature_sources([text])[0][1] == ["Book", "出版页码：43–88", "文件页：2"]
        text.value["work"] = {
            "work_id": "paper", "title": "Paper", "pages": "43–88", "locator": {"page_label": "44"},
        }
        assert literature_sources([text])[0][1] == [
            "Paper", "出版页码：43–88", "印刷页：44", "文件页：2",
        ]


def test_chapter_credit_matches_the_selected_unit_even_when_only_its_title_is_cited():
    from grammosaic.assistant.tools.handlers.literature import _received

    units = [
        {
            "id": f"unit:{n}", "chapter": {"id": str(n), "title": f"Chapter {n}",
                                          "citation": f"Author {n}"},
            "section_path": [f"Chapter {n}", "Methods"], "page": n, "text": "A passage.",
        }
        for n in (1, 2)
    ]
    book = source(location_kind="chapter", authors=["Editor"])
    for selected in (units, units[1:]):
        page = {"source": book, "units": selected}
        result = receipt("literature.contents", **_received("literature.contents", page))
        saved = result["data"]["value"]
        projected = literature_reading(saved, "L")
        whole = report_evidence("L", result, result)
        if len(selected) == 1:
            assert projected["source"]["chapter"]["citation"] == "Author 2"
            assert whole.value["location"]["section"] == "Methods"
            assert "pages" not in whole.value["location"]
        else:
            assert "chapter" not in projected["source"]
            assert not report_source_reading(whole)
        for suffix in ("chapter", "chapter/title", "text"):
            ref = f"L#/data/value/units/{len(selected)-1}/{suffix}"
            value = report_evidence(ref, result, references.resolve({"L": result}, ref))
            assert report_source_reading(value) == (suffix == "text")
            assert literature_sources([value]) == [([ref], ["Author 2"])]
    assert "chapter" not in book


def search(navigation=None):
    main = {"id": "unit:1", "page": 28, "text": "First unit"}
    if navigation:
        main["navigation"] = navigation
    return receipt(
        "literature.keyword",
        items=[
            {
                "source": source(),
                "hit": {"unit_id": main["id"], "text": "Book" if navigation else main["text"]},
                "context": {
                    "hit": main,
                    "adjacent_blocks": [
                        {"id": "chunk:2", "pages": [29, 30], "source_text": "Other lines"}
                    ],
                    "related_units": [
                        {"id": "unit:2", "page": 29, "text": "Table with exceptions"}
                    ],
                },
            }
        ],
    )


def reread(original, pointer):
    ref = "L#" + pointer
    return {
        "result_ref": "R",
        "tool": "evidence.result",
        "status": "ok",
        "object_ref": ref,
        "data": {"value": references.resolve({"L": original}, ref)},
    }


@pytest.mark.parametrize("route", ["", "/hit/text", "/context", "/context/hit/text"])
@pytest.mark.parametrize("navigation", ["work", "chapter", "heading", "marginal"])
def test_navigation_stays_openable_without_credit_for_neighboring_body(route, navigation):
    original = search(navigation)
    pointer = "/data/items/0" + route
    ref = "L#" + pointer
    opened = reread(original, pointer)
    results = {"L": original, "R": opened}
    assert located_source(original, ref)["identity"] == "unit:1"
    assert evidence_reading(opened, results)["reading_kind"] == "source_metadata"
    assert not located_writing_source(ref, results.get)
    assert not located_writing_source("R", results.get)
    assert not source_entries(results)
    assert not report_source_reading(report_evidence(ref, original, opened["data"]["value"]))


@pytest.mark.parametrize("tool", ["literature.keyword", "literature.hybrid", "literature.read"])
@pytest.mark.parametrize(
    ("path", "unit", "page", "text"),
    [
        ("related_units/0/text", "unit:2", 29, "Table with exceptions"),
        # A multi-page block has no verified single page. Keep both in its bibliography.
        ("adjacent_blocks/0/source_text", "chunk:2", None, "Other lines"),
    ],
)
def test_explicit_neighbor_controls_history_reopen_character_ranges_and_report(
    monkeypatch, tool, path, unit, page, text
):
    original = search("work")
    original["tool"] = tool
    base = "/data/items/0/context/"
    if tool == "literature.read":
        item = original["data"]["items"][0]
        original = receipt(
            tool,
            value={
                "source": item["source"],
                "content": item["context"],
                "reading": {"scope": "citation_only", "location": {"id": "unit:1", "page": 28}},
            },
        )
        original["input"] = {"source_ref": "parent#/data/items/0"}
        original["object_ref"] = original["input"]["source_ref"]
        base = "/data/value/content/"
    before = deepcopy(original)
    monkeypatch.setattr(references, "read_saved_evidence", lambda *a: original)
    pointer = base + path
    ref = "L#" + pointer
    read = reread(original, pointer)
    results = {"L": original, "R": read}
    location = located_source(original, ref)
    assert (location["identity"], location["page"]) == (unit, page)
    opened = references.saved_literature_context(None, "user", "study", ref)[1].value
    assert list(opened["content"].values()) == [text]
    assert located_source(receipt("literature.read", value=opened))["identity"] == unit
    report = located_writing_source("R", results.get)["citation"]
    assert report["source_ref"] == ref and report["location"]["id"] == unit
    expected = "文件页：29、30" if path.startswith("adjacent_blocks/") else "文件页：29"
    assert [s for s in report["bibliography"] if s.startswith("文件页：")] == [expected]
    for row in (source_entries(results)[ref], evidence_reading(read, results), opened):
        assert row["reading"]["location"]["id"] == unit
        assert row["reading"]["scope"] != "citation_only"
    found = locate(
        original, PassageLookup(result_ref=ref, text=text, include_text=True), within=pointer
    )
    assert list(found["original_text"].values()) == [text]
    assert references.resolve(results, ref + "/@1:4") == text[1:4]
    sliced = located_writing_source(ref + "/@1:4", results.get)["citation"]
    assert sliced["location"]["id"] == unit and sliced["location"]["character_end"] == 4
    assert original == before


def test_explicit_selection_from_mixed_page_survives_storage_and_reopening():
    units = [
        {"id": "unit:a", "chapter": {"id": "a"}, "text": "Chapter A", "navigation": "heading"},
        {"id": "unit:b", "chapter": {"id": "b"}, "text": "Second chapter's body."},
    ]
    page = receipt("literature.contents", value={"source": source(), "units": units})
    page["data"]["value"]["reading"] = library_reading(page, "")["reading"]
    assert not source_entries({"L": page})
    pointer = "/data/value/units/1"
    selected = reread(page, pointer)
    stored = references.storable_selection(selected, {"L": page})
    assert stored["data"] == {"document_selection": "L#" + pointer}
    for item in [selected, stored]:
        entries = source_entries({"L": page, "R": item})
        assert entries["L#" + pointer]["reading"]["location"]["id"] == "unit:b"
    opened = receipt(
        "literature.read",
        value={
            "source": source(),
            "content": {"units": units},
            "reading": page["data"]["value"]["reading"],
        },
    )
    assert library_reading(opened, "")["reading"]["scope"] == "citation_only"
    piece = "/data/value/content/units/1/text"
    body = library_reading(opened, piece)
    assert body["reading"]["scope"] == "selected_source_unit"
    assert body["source"]["chapter"]["id"] == "b"
    assert body["reading"]["location"]["id"] == "unit:b"
    assert library_reading(opened, piece + "/@0:6")["content"] == {"text": "Second"}


@pytest.mark.parametrize("fragment", ["-1", "01", "3", "x", "0/no_such_child"])
def test_invalid_neighbor_does_not_revert_to_the_hit(monkeypatch, fragment):
    original = search()
    ref = "L#/data/items/0/context/related_units/" + fragment
    monkeypatch.setattr(references, "read_saved_evidence", lambda *a: original)
    assert located_source(original, ref) is None
    assert not located_writing_source(ref, {"L": original}.get)
    projected = report_evidence(ref, original, None)
    assert projected.value is None and not report_source_reading(projected)
    with pytest.raises(ValueError):
        references.saved_literature_context(None, "user", "study", ref)


def test_search_reuse_does_not_promote_a_book_address_into_a_body_read():
    overlap = SearchOverlap()
    entry = search("work")
    projected = overlap.project({**entry, "data": literature_search_view(entry)})
    assert projected["data"]["items"][0]["excerpt"] == "Book"
    read = receipt("literature.read", value=library_reading(entry, "/data/items/0"))
    overlap.project(read)
    other = search()
    other["result_ref"] = "B"
    row = overlap.project({**other, "data": literature_search_view(other)})["data"]["items"][0]
    assert row["source_ref"] == "B#/data/items/0" and not row.get("passage_previously_read")


@pytest.mark.parametrize("navigation", ["work", "chapter"])
def test_assistant_focus_does_not_borrow_opening_prose(monkeypatch, navigation):
    original = search(navigation)
    original["data"]["items"][0]["source"]["chapter"] = {"id": "1", "title": "Introduction"}
    monkeypatch.setattr(references, "read_saved_evidence", lambda *a: original)
    ctx = SimpleNamespace(owner="user", research_id="study", research={})
    item = literature_selection(None, ctx, "L#/data/items/0")
    assert item["text"] == ("Book" if navigation == "work" else "Introduction")
    assert item["scope"] == "citation_only"


def test_specific_table_keeps_measurement_when_chapter_or_adjacent_table_differs():
    chapter = {"id": "90", "authors": "Author", "title": "Chapter"}
    scope = {
        "database": "wals",
        "version": "edition",
        "scope": "measurement",
        "variable_ids": ["90B"],
    }
    unit = {"id": "unit:b", "text": "Map B", "publication": scope, "chapter": chapter}
    header = source(
        location_kind="chapter",
        chapter=chapter,
        publication={
            **scope,
            "variable_ids": [],
            "scope": "chapter",
            "measurements": [{"variable_id": "90B"}],
        },
    )
    page = receipt("literature.contents", value={"source": header, "units": [unit]})
    root = "/data/value/units/0"
    unit_reading = references.saved_library_unit(page, root)
    assert unit_reading["source"]["publication"]["variable_ids"] == ["90B"]
    assert header["publication"]["variable_ids"] == []
    quote = receipt(
        "literature.quote",
        value={
            **unit,
            "source": header,
            "id": None,
            "unit_id": "unit:b",
            "start": 2,
            "end": 4,
            "text": "p ",
        },
    )
    adjacent = receipt(
        "literature.read",
        value={
            "source": {**header, "publication": {**scope, "variable_ids": ["90C"]}},
            "content": {"hit": {"id": "unit:c", "text": "Map C"}, "related_units": [unit]},
        },
    )
    for original, path in [
        (page, root + "/text"),
        (quote, "/data/value/text"),
        (receipt("literature.read", value=unit_reading), ""),
        (adjacent, "/data/value/content/related_units/0"),
    ]:
        chosen = library_reading(original, path)
        assert chosen["source"]["publication"]["variable_ids"] == ["90B"]
        ref = "L#" + path if path else "L"
        position = located_writing_source(ref, {"L": original}.get)["citation"]["location"]
        assert position["publication"] == scope and position["id"] == "unit:b"
        assert located_source(original, ref)["page"] is None
        if original is quote:
            assert (position["start"], position["end"]) == (2, 4)


def test_report_keeps_unrelated_works_even_when_doi_collides():
    papers = []
    for name in ["Conference", "Journal"]:
        book = source(work_id=name, title=name, doi="10.1234/collision", doi_conflict=True)
        artifact = receipt("literature.read", value={"source": book, "content": {"text": "Body"}})
        field = report_evidence(name + "#/data/value/source/doi", artifact, book["doi"])
        assert "doi" not in field.value["source"]
        assert not report_source_reading(field)
        papers.append(report_evidence(name, artifact, artifact))
    for entries in (papers, papers[::-1]):
        rows = literature_sources(entries)
        assert len(rows) == 2
        assert "10.1234/collision" not in str(rows)
        assert [row[1] for row in rows] == [[entry.reference] for entry in entries]
