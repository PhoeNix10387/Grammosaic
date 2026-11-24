import sqlite3

from grammosaic.assistant.variables.search import VariableSearch, build_foundation_lexical
from tests.fixtures.assistant.discovery import Catalog as BaseCatalog


class Catalog(BaseCatalog):
    """Basic definitions plus explicitly separate chapter background."""

    def discovery_records(self, kind):
        records = list(super().discovery_records(kind))
        if kind == "sections":
            records.extend(
                [
                    {
                        "section_id": "gb-summary",
                        "text": (
                            "Possessive construction distinction. Present inalienable possession"
                        ),
                        "content_role": "definition",
                        "heading_path": ["Summary"],
                    },
                    {
                        "section_id": "wals-definition",
                        "text": "Gender classification.",
                        "content_role": "definition",
                        "heading_path": ["Definition"],
                    },
                ]
            )
        if kind == "links":
            records.extend(
                [
                    {
                        "section_id": sid,
                        "measurement_id": mid,
                        "relation": "direct_description",
                        "scope": "measurement",
                    }
                    for sid, mid in [
                        ("gb-summary", "grambank:variable:GB059"),
                        ("wals-definition", "wals:variable:59"),
                    ]
                ]
            )
        return records


def test_excerpt_preserves_unpunctuated_code_labels_and_raw_offsets():
    from grammosaic.assistant.variables.index import match

    entry = {
        "id": "section",
        "channel": "definition",
        "text": "Heading\nLabel: inalienable\nMeaning: possession",
        "read": {},
        "source_start": 42,
    }
    found = match(entry, "direct_description", query="inalienable")
    assert found["excerpt"] == "Label: inalienable"
    span = found["span"]
    assert entry["text"][span["start"] : span["end"]] == found["excerpt"]
    assert span["source_start"] == 42 + span["start"]
    del entry["source_start"]
    assert "source_start" not in match(entry, "codes", query="inalienable")["span"]


def test_representation_policy_change_rejects_same_schema_index(tmp_path, monkeypatch):
    from grammosaic.assistant.variables import search

    path = tmp_path / "lexical.sqlite"
    build_foundation_lexical(Catalog(), path)
    old = search.foundation_lexical_path(tmp_path, Catalog())
    monkeypatch.setattr(search, "REPRESENTATION_POLICY", "changed-basic-definitions")
    assert search.foundation_lexical_path(tmp_path, Catalog()) != old
    import pytest

    with pytest.raises(ValueError, match="Structured discovery"):
        VariableSearch(path).lexical("background")


def test_basic_and_full_source_search_are_explicitly_separate(tmp_path):
    path = tmp_path / "lexical.sqlite"
    build_foundation_lexical(Catalog(), path)
    search = VariableSearch(path)
    assert search.lexical("GB059")[0]["method"] == "exact"
    hit = search.lexical("inalienable")[0]
    assert hit["card"]["id"] == "grambank:GB059"
    assert hit["matches"][0]["channel"] == "definition"
    assert hit["scope"] == "definitions"
    assert search.lexical("background") == []
    hits = search.lexical("background", scope="sources")
    assert len(hits) == 2
    assert all(h["matches"][0]["relation"] == "shared_context" for h in hits)
    assert all(h["scope"] == "sources" for h in hits)
    assert (
        search.lexical("background", scope="sources", database="wals")[0]["card"]["database"]
        == "wals"
    )
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM entries").fetchone()[0] == 2
        assert (
            db.execute("SELECT count(*) FROM source_entries WHERE id='shared'").fetchone()[0] == 1
        )
    import pytest

    with pytest.raises(ValueError, match="scope"):
        search.lexical("anything", scope="mixed")


def test_lexical_loads_only_returned_bodies(tmp_path, monkeypatch):
    from grammosaic.assistant.variables import index

    path = tmp_path / "lexical.sqlite"
    build_foundation_lexical(Catalog(), path)
    monkeypatch.setattr(index, "load_records", lambda *a: (_ for _ in ()).throw(AssertionError()))
    statements = []
    original = sqlite3.connect

    def traced(*a, **kw):
        db = original(*a, **kw)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", traced)
    hit = VariableSearch(path).lexical("inalienable", limit=1)[0]
    assert hit["card"]["database"] == "grambank"
    assert len([s for s in statements if "text FROM entries" in s]) == 1
    statements.clear()
    VariableSearch(path).lexical("inalienable", materialize=False)
    VariableSearch(path).lexical("GB059")
    assert not any("text FROM entries" in s for s in statements)


def test_source_filter_precedes_candidate_limit(tmp_path):
    import json

    path = tmp_path / "lexical.sqlite"
    build_foundation_lexical(Catalog(), path)
    with sqlite3.connect(path) as db:
        for i in range(110):
            mid = f"grambank:variable:fake{i}"
            db.execute(
                "INSERT INTO measurements VALUES (?,?)", (mid, json.dumps({"database": "grambank"}))
            )
            db.execute("INSERT INTO source_links VALUES (?,?,?)", ("shared", mid, "shared_context"))
    hits = VariableSearch(path).lexical("background", scope="sources", database="wals", limit=1)
    assert len(hits) == 1 and hits[0]["card"]["database"] == "wals"
