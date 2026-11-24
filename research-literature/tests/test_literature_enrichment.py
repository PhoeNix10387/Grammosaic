import json
import sqlite3

import pytest

from research_literature.catalog.bibliography import apply_batch, initialize_bibliography
from research_literature.catalog.enrichment import (
    assess_candidate,
    fill_missing,
    rejected_sources,
)
from research_literature.commands.enrich_metadata import fingerprint, prepare, propose
from tests.fixtures.sources import fixture

EMPTY = {"dois": [], "urls": []}
ARTICLE = {
    "title": "Social structure and language complexity",
    "authors": ["Jane Smith", "John Jones"],
    "year": 2020,
    "resource_type": "journal-article",
}
CANDIDATE = ARTICLE | {"doi": "10.1234/right", "publisher": "Publisher"}


def test_exact_match_can_fill_but_cannot_overwrite_known_facts():
    assert assess_candidate(ARTICLE, CANDIDATE, EMPTY)["accepted"]
    assert fill_missing(ARTICLE, CANDIDATE | {"title": "Another title", "year": 2021}) == {
        "doi": "10.1234/right",
        "publisher": "Publisher",
    }


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"authors": ["Jane Smith", "Another Author"]}, "contributors_not_confirmed"),
        ({"title": "Social structure and language complexity: a review"}, "title_not_exact"),
        ({"year": 2021}, "publication_year_not_confirmed"),
        ({"resource_type": "book-chapter"}, "resource_type_conflict"),
    ],
)
def test_near_matches_do_not_authorize_enrichment(change, reason):
    result = assess_candidate(ARTICLE, CANDIDATE | change, EMPTY)
    assert not result["accepted"] and reason in result["reasons"]


def test_book_edition_and_supplement_do_not_inherit_publication_metadata():
    book = ARTICLE | {"resource_type": "book", "isbn": ["978-1234567890"]}
    assert not assess_candidate(book, book | {"isbn": ["9780987654321"]}, EMPTY)["accepted"]
    assert assess_candidate(book, book | {"isbn": ["9781234567890"]}, EMPTY)["accepted"]
    supplement = ARTICLE | {"resource_type": "supplement"}
    assert not assess_candidate(supplement, supplement, EMPTY)["accepted"]
    assert not assess_candidate(ARTICLE | {"resource_type": "manuscript"}, CANDIDATE, EMPTY)[
        "accepted"
    ]


def test_editor_role_and_abstract_storage_rights():
    book = {"authors": [], "editors": ["Jane Smith"]}
    assert "authors" not in fill_missing(book, {"authors": ["Jane Smith"]})
    abstract = {"text": "Deposited text", "licenses": []}
    assert "source_abstract" not in fill_missing({}, {"source_abstract": abstract})
    abstract["licenses"] = [{"URL": "https://creativecommons.org/licenses/by/4.0/"}]
    assert fill_missing({}, {"source_abstract": abstract})["source_abstract"] == abstract


def test_rejected_doi_is_scoped_to_work_and_active_history(tmp_path):
    fixture(tmp_path)
    initialize_bibliography(tmp_path)
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        db.execute(
            'UPDATE works SET payload=? WHERE work_id="work"',
            (json.dumps(ARTICLE | {"doi": "10.1234/wrong"}),),
        )
    apply_batch(
        tmp_path,
        "correction",
        [
            {
                "work_id": "work",
                "fields": {},
                "remove_fields": ["doi"],
                "status": "partial",
                "evidence": [
                    {
                        "url": "https://example.org/correct",
                        "fetched_at": "2026-09-26",
                        "reason": "Wrong physical work",
                    }
                ],
            }
        ],
    )
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        rejected = rejected_sources(db, "work", ARTICLE)
        assert rejected == {"dois": ["10.1234/wrong"], "urls": []}
        assert rejected_sources(db, "other-work", ARTICLE) == EMPTY
    result = assess_candidate(ARTICLE, CANDIDATE | {"doi": "10.1234/wrong"}, rejected)
    assert "previously_rejected_source" in result["reasons"]


def test_targeting_and_network_proposals_are_read_only_and_stale_safe(tmp_path):
    root, output = tmp_path / "library", tmp_path / "batch"
    fixture(root)
    initialize_bibliography(root)
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute('UPDATE works SET payload=? WHERE work_id="work"', (json.dumps(ARTICLE),))
    before = (root / "catalog.sqlite").read_bytes()
    jobs = prepare(root, output)
    job = jobs[0]
    results = {
        "work": {
            "fingerprint": job["fingerprint"],
            "status": "ok",
            "responses": [
                {
                    "url": "https://api.crossref.org/works?query.bibliographic=test",
                    "fetched_at": "2026-09-26",
                    "candidates": [CANDIDATE],
                }
            ],
        }
    }
    (output / "results.json").write_text(json.dumps(results))
    proposals = propose(output)
    assert proposals[0]["fields"] == {"doi": "10.1234/right", "publisher": "Publisher"}
    assert proposals[0]["expected_fields"]["title"] == ARTICLE["title"]
    assert (root / "catalog.sqlite").read_bytes() == before
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute(
            'UPDATE works SET payload=? WHERE work_id="work"',
            (json.dumps(ARTICLE | {"title": "Subsequent physical correction"}),),
        )
    with pytest.raises(ValueError, match="Stale proposal"):
        apply_batch(root, "network", proposals)
    with pytest.raises(ValueError, match="Prepared inputs changed"):
        prepare(root, output)


def test_multiple_matches_and_changed_inputs_cannot_propose(tmp_path):
    job = {"work_id": "w", "current": ARTICLE, "rejected": EMPTY, "prior_review": {"issues": []}}
    job["fingerprint"] = fingerprint(job)
    (tmp_path / "jobs.json").write_text(json.dumps([job]))
    result = {
        "fingerprint": job["fingerprint"],
        "status": "ok",
        "responses": [
            {
                "url": "https://example.org",
                "fetched_at": "2026-09-26",
                "candidates": [CANDIDATE, CANDIDATE | {"doi": "10.1234/other"}],
            }
        ],
    }
    (tmp_path / "results.json").write_text(json.dumps({"w": result}))
    assert propose(tmp_path) == []
    result["fingerprint"] = "stale"
    (tmp_path / "results.json").write_text(json.dumps({"w": result}))
    with pytest.raises(ValueError, match="different job"):
        propose(tmp_path)


def test_network_resume_reuses_success_and_retries_only_errors(tmp_path, monkeypatch):
    from research_literature.commands import enrich_metadata as runner

    job = {
        "work_id": "w",
        "title_usable": True,
        "lookup_doi": None,
        "query": "Exact title",
        "fingerprint": "input-v1",
    }
    (tmp_path / "jobs.json").write_text(json.dumps([job]))
    calls = []

    class Client:
        def __init__(self, cache):
            pass

        def crossref_search(self, query, **kwargs):
            calls.append((query, kwargs))
            return {
                "url": "https://api.crossref.org/works",
                "fetched_at": "2026-09-26",
                "status": "ok",
                "message": {"items": []},
            }

    monkeypatch.setattr(runner, "MetadataClient", Client)
    runner.fetch(tmp_path)
    runner.fetch(tmp_path)
    runner.fetch(tmp_path, retry_failed=True)
    assert len(calls) == 1
    result = json.loads((tmp_path / "results.json").read_text())
    result["w"]["status"] = "error"
    (tmp_path / "results.json").write_text(json.dumps(result))
    runner.fetch(tmp_path)
    assert len(calls) == 1
    runner.fetch(tmp_path, retry_failed=True)
    assert len(calls) == 2 and calls[-1][1]["retry_failed"]


def test_same_initial_does_not_confirm_different_given_name():
    candidate = CANDIDATE | {"authors": ["Janet Smith", "John Jones"]}
    assert not assess_candidate(ARTICLE, candidate, EMPTY)["accepted"]
