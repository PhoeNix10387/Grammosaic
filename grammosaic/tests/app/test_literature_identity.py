"""Keep work, edition, chapter and exact receipt distinct on the research shelf."""

import pytest

from grammosaic.research import evidence_readings as references
from grammosaic.research.bibliography import (
    acquired_material,
    attribution,
    catalogue_material,
    known_doi,
    retain,
    selection_key,
    source_fields,
    withdraw_readings,
    work_summary,
)
from grammosaic.research.objects import AddLiterature
from grammosaic.research.workspace import ResearchService


def source(work, **fields):
    return {
        "work_id": work,
        "title": f"Title {work}",
        "authors": [f"Author {work}"],
        "doi": "10.1234/shared" if work == "a" else "https://doi.org/10.1234/SHARED",
        "document_id": f"doc-{work}",
        "file_sha256": work * 64,
        "reading_id": f"reading-{work}",
        **fields,
    }


def catalogue(work, **fields):
    return catalogue_material({"release": "current", "readable": True, **source(work, **fields)})


def hit(work, *, ref=None, release="current", **fields):
    selected = references.LocatedValue(
        ref or f"result:{work}-{release}#/data/items/0", {"source": source(work, **fields)}
    )
    return acquired_material(selected, release=release)


@pytest.fixture
def web():
    return acquired_material(
        references.LocatedValue(
            "result:web", {"source": {"kind": "web", "url": "https://doi.org/10.1234/shared"}}
        )
    )


def add(shelf, item, **options):
    address = (
        {"source_ref": item["source_ref"]}
        if item["source_ref"]
        else {"work_id": item["readings"][0]["library_work_id"], "release": item["release"]}
    )
    return retain(shelf, [item], AddLiterature(**address, **options), [])


@pytest.mark.parametrize("base", ["#/data/items/0/context", "#/data/value/content"])
def test_source_aliases_stop_at_the_selected_unit(base):
    path = "result:receipt" + base
    main = selection_key(path)
    assert selection_key(path + "/hit") == main
    assert selection_key(path + "/hit/text") == main
    assert selection_key(path + "/hit/source_text") == main
    for group in ("related_units", "adjacent_blocks", "chunks"):
        first = path + f"/{group}/0"
        second = path + f"/{group}/1"
        assert selection_key(first + "/text") == selection_key(first)
        assert selection_key(first + "/source_text") == selection_key(first)
        assert selection_key(first) not in {main, selection_key(second)}
    assert selection_key("result:receipt#/data/value/content/source_text") == "result:receipt"
    assert selection_key("result:receipt#/data/items/0/hit/text") == "result:receipt#/data/items/0"


@pytest.mark.parametrize("first,second", [("a", "b"), ("b", "a")])
@pytest.mark.parametrize("one", [catalogue, hit])
@pytest.mark.parametrize("two", [catalogue, hit])
def test_distinct_catalogue_works_survive_a_shared_doi_in_either_order(first, second, one, two):
    shelf, _ = add([], one(first))
    shelf, _ = add(shelf, two(second))
    assert [entry["work_id"] for entry in shelf] == [first, second]
    for work, entry in zip((first, second), shelf, strict=True):
        assert entry["title"] == f"Title {work}"
        assert entry["authors"] == [f"Author {work}"]
        assert [r["library_work_id"] for r in entry["readings"]] == [work]
    assert add(shelf, one(first))[0] == shelf


def test_corrections_and_external_copies_cannot_bridge_a_doi_collision(web):
    shelf, _ = add([], web)
    shelf, _ = add(shelf, catalogue("a"))
    shelf, _ = add(shelf, hit("b"), metadata={"doi": "10.1234/SHARED"})
    shelf, _ = add(shelf, hit("a"))
    assert [len(entry["readings"]) for entry in shelf] == [3, 1]
    assert [r["library_work_id"] for r in shelf[0]["readings"]] == [None, "a", "a"]
    independent, _ = add([], catalogue("a"))
    independent, _ = add(independent, catalogue("b"))
    independent, _ = add(independent, web)
    assert len(independent) == 3


@pytest.mark.parametrize("entry", [catalogue, hit])
@pytest.mark.parametrize("first", ["web", "library"])
def test_disputed_claim_remains_inspectable_without_matching_an_external_copy(entry, first, web):
    library = entry("a", doi_conflict=True)
    assert library["readings"][0]["received"]["doi_conflict"] is True
    assert library["doi"] == "10.1234/shared" and known_doi(library) is None
    assert source_fields(library)["doi_conflict"] and work_summary(library)["doi_conflict"]
    shelf = []
    for item in [web, library] if first == "web" else [library, web]:
        shelf, _ = add(shelf, item)
    assert len(shelf) == 2


@pytest.mark.parametrize("confirmed", ["10.1234/shared", "10.1234/corrected"])
def test_confirmed_doi_is_a_revision_and_does_not_replace_the_original_claim(confirmed):
    item = hit("a", doi_conflict=True)
    shelf, _ = add([], item)
    before = attribution(shelf, item["source_ref"])
    assert before["doi_conflict"] and "doi" not in before
    shelf, work = add(shelf, item, metadata={"doi": confirmed}, reason="Checked the publication.")
    assert work["readings"][0]["received"]["doi"] == "10.1234/shared"
    assert work["revisions"][0]["basis_refs"] == [item["source_ref"]]
    assert known_doi(work) == confirmed
    assert "doi_conflict" not in work_summary(work)
    shelf, _ = add(shelf, hit("a", ref="result:later", doi_conflict=True))
    assert attribution(shelf, "result:later")["doi"] == confirmed


def test_confirmation_is_recorded_when_linking_to_a_web_copy_with_the_same_identifier(web):
    shelf, _ = add([], web)
    shelf, work = add(shelf, hit("a", doi_conflict=True), metadata={"doi": "10.1234/shared"})
    assert len(shelf) == 1 and known_doi(work) == "10.1234/shared"
    assert work["revisions"][-1]["fields"] == {"doi": "10.1234/shared"}


@pytest.mark.parametrize("entry", [catalogue, hit])
def test_same_work_explicitly_linked_stays_linked_at_another_position(entry):
    shelf, _ = add([], entry("a"))
    shelf, _ = add(shelf, entry("b"))
    shelf, _ = add(shelf, entry("b"), same_work_as="a", reason="Checked both editions.")
    shelf, work = add(shelf, hit("b", ref="result:next"))
    assert len(shelf) == 1 and work["work_id"] == "a"
    assert [r["library_work_id"] for r in work["readings"]] == ["a", "b", "b"]
    assert work["revisions"][-1]["reason"] == "Checked both editions."


def test_version_decision_and_acquired_availability_survive_undo():
    shelf, _ = add([], hit("a", ref="result:first"))
    availability = {
        "file_available": True,
        "readable": False,
        "keyword_searchable": False,
        "semantic_searchable": False,
    }
    shelf, work = add(shelf, catalogue("b", canonical_work_id="a", doi=None, **availability))
    assert len(shelf) == 1 and work["work_id"] == "a"
    assert [r["library_work_id"] for r in work["readings"]] == ["a", "b"]
    received = work["readings"][1]["received"]
    assert {key: received[key] for key in availability} == availability
    assert "file_available" not in work
    [remaining] = withdraw_readings(shelf, {"result:first"})
    assert remaining["file_sha256"] == "b" * 64
    assert remaining["readable"] is False


def test_same_reading_across_indexes_preserves_one_chapter_and_all_receipts():
    chapter = {"id": "1", "title": "Contribution", "authors": "Writer", "doi": "10.1234/shared"}
    shelf = []
    versions = ["previous", "reindexed", "current"]
    for version in versions:
        shelf, work = add(shelf, hit("a", release=version, chapter=chapter))
    assert len(shelf) == 1
    assert [r["release"] for r in work["readings"]] == versions
    assert work["authors"] == ["Writer"]
    assert work["work_id"] != "a"
    for index, change in enumerate(
        [
            {"work_id": "another-book"},
            {"document_id": "new-edition"},
            {"file_sha256": "f" * 64},
            {"reading_id": "different-reading"},
            {"chapter": {**chapter, "id": "2"}},
            {"chapter": None},
        ]
    ):
        item = hit("a", ref=f"result:other-{index}", **{"chapter": chapter, **change})
        shelf, _ = add(shelf, item)
        assert len(shelf) == index + 2
    first = hit("a", chapter=chapter, reading_id=None, release="one")
    second = hit("a", chapter=chapter, reading_id=None, release="two")
    assert first["work_id"] != second["work_id"]


def test_book_navigation_retains_the_volume_and_opening_address_without_chapter_byline(monkeypatch):
    heading = {
        "navigation": "work",
        "id": "unit:preface",
        "chapter": {"id": "preface", "title": "Preface", "authors": "Another writer"},
        "text": "Preface",
    }
    item = {
        "source": source("a", location_kind="chapter"),
        "context": {"hit": heading},
        "hit": {"text": "Preface", "navigation": "work"},
    }
    artifact = {
        "status": "ok",
        "tool": "literature.keyword",
        "resource_versions": {"literature": "current"},
        "data": {"items": [item]},
    }
    monkeypatch.setattr(references, "read_saved_evidence", lambda *_: artifact)
    shelf = []
    for path in ("", "/hit/text", "/context/hit/text"):
        selected = ResearchService.read_literature(
            None, "owner", "study", {"source_ref": "result:book#/data/items/0" + path}
        )
        shelf, work = add(shelf, selected)
    assert len(shelf) == len(work["readings"]) == 1
    assert work["work_id"] == "a" and work["title"] == "Title a"
    assert work["authors"] == ["Author a"]
    position = work["readings"][0]["location"]
    assert position["id"] == "unit:preface" and "chapter" not in position
    assert work["reading_scope"] == "citation_only"
