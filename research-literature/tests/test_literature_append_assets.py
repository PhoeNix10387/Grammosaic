"""Incremental installation preserves existing search identities and vector bytes."""

import numpy as np
import pytest

from research_literature.preparation.append_assets import _inside, _link, append_book
from research_literature.reading.identity import sha256


def test_append_imported_book_keeps_input_and_verifies_complete_index(tmp_path):
    from research_literature.commands.empty_library import initialize
    from research_literature.commands.import_wals import build_book
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase
    from tests.test_wals_import import fixture_cldf

    source, imported, output = (tmp_path / f for f in ("source", "worker", "publication"))
    initialize(source)
    before = sha256(source / "current.json")
    doc = build_book(fixture_cldf(tmp_path), imported, expected_chapters=2)
    rows = doc["counts"]["prose_blocks"]
    vectors = np.zeros((rows, 2560), dtype=np.float32)
    vectors[:, 0] = 1
    np.save(tmp_path / "incoming.npy", vectors)
    append_book(source, imported, tmp_path / "incoming.npy", output, "edition")
    assert sha256(source / "current.json") == before
    assert np.array_equal(np.load(output / "releases/edition/vectors.npy"), vectors)
    assert not (output / "catalog.sqlite").exists()
    assert not (output / "sources").exists()
    with LiteratureKnowledgeBase(output) as kb:
        assert len(kb.catalogue()) == 1
        assert kb.index.lexical("observations") == []
        assert kb.index.lexical("Retained")
        assert kb.index.dense(vectors[0])
        assert kb.verify_index()["rows"] == rows
    with pytest.raises(ValueError, match="already present"):
        append_book(output, imported, tmp_path / "incoming.npy", tmp_path / "duplicate", "next")


def test_immutable_copy_rejects_collisions_and_escaping_paths(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.write_text("same")
    _link(source, target)
    assert target.read_bytes() == source.read_bytes()
    other = tmp_path / "other"
    other.write_text("different")
    with pytest.raises(ValueError, match="collision"):
        _link(other, target)
    for path in ("../elsewhere", "/absolute"):
        with pytest.raises(ValueError, match="relative"):
            _inside(tmp_path, path)
