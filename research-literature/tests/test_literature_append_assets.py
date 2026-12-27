"""Incremental installation preserves existing search identities and vector bytes."""

import json
import shutil
import sqlite3
from contextlib import closing

import numpy as np
import pytest

from research_literature.commands import import_wals
from research_literature.commands.empty_library import initialize
from research_literature.commands.import_wals import build_book
from research_literature.preparation import append_assets
from research_literature.preparation.append_assets import _inside, _link, append_book, encode_book
from research_literature.reading.identity import sha256, text_hash
from research_literature.search.knowledge_base import LiteratureKnowledgeBase
from tests.fixtures.book_embeddings import BookEncoder, embedded_book
from tests.test_wals_import import fixture_cldf


@pytest.fixture(scope="module")
def native_book(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("book")
    source, imported = tmp_path / "source", tmp_path / "worker"
    initialize(source)
    doc = build_book(fixture_cldf(tmp_path), imported, expected_chapters=2)
    shard = imported / "chunks" / doc["chunk"]["relative_path"]
    with closing(sqlite3.connect(shard.as_uri() + "?mode=ro", uri=True)) as db:
        blocks = [json.loads(r[0]) for r in db.execute("SELECT payload FROM chunks ORDER BY id")]
    prose = [b for b in blocks if b["searchable"]]
    assert len(prose) == 3 and len(blocks) > len(prose)
    return source, imported, prose


def test_append_imported_book_keeps_input_and_verifies_complete_index(
    tmp_path, native_book, monkeypatch
):
    source, imported, prose = native_book
    output = tmp_path / "publication"
    before = sha256(source / "current.json")
    encoder = BookEncoder()
    monkeypatch.setitem(encoder.profile, "batch_size", 2)
    embeddings = encode_book(imported, tmp_path / "encoded", encoder)
    assert encoder.texts == [b["semantic_text"] for b in prose]
    rows = next(embeddings.glob("documents/*/rows.jsonl")).read_text().splitlines()
    assert [json.loads(row) for row in rows] == [
        {"ordinal": i, "chunk_id": b["id"], "text_sha256": text_hash(b["semantic_text"])}
        for i, b in enumerate(prose)
    ]
    vectors = np.eye(len(prose), 2560, dtype=np.float32)
    append_book(source, imported, embeddings, output, "edition")
    assert sha256(source / "current.json") == before
    assert np.array_equal(np.load(output / "releases/edition/vectors.npy"), vectors)
    assert not (output / "catalog.sqlite").exists()
    assert not (output / "sources").exists()
    with LiteratureKnowledgeBase(output) as kb:
        assert len(kb.catalogue()) == 1
        assert kb.index.lexical("observations") == []
        assert kb.index.lexical("Retained")
        for query, block in zip(vectors, prose, strict=True):
            ordinal, _ = kb.index.dense(query, 1)[0]
            hit = kb.index.get(ordinal)
            assert hit["chunk_id"] == block["id"] and hit["text"] == block["search_text"]
        assert kb.verify_index()["rows"] == len(prose)
    with pytest.raises(ValueError, match="already present"):
        append_book(output, imported, embeddings, tmp_path / "duplicate", "next")


def test_append_rejects_a_bare_reversed_matrix_and_changed_worker_vectors(tmp_path, native_book):
    source, imported, prose = native_book
    output = tmp_path / "candidate"
    reversed_vectors = np.eye(len(prose), 2560, dtype=np.float32)[::-1]
    np.save(tmp_path / "reverse.npy", reversed_vectors)
    with pytest.raises(ValueError, match="embedding manifest"):
        append_book(source, imported, tmp_path / "reverse.npy", output, "reversed")
    embeddings = embedded_book(imported, tmp_path / "encoded")
    vectors = next(embeddings.glob("documents/*/vectors.npy"))
    np.save(vectors, reversed_vectors)
    with pytest.raises(ValueError, match="checksum"):
        append_book(source, imported, embeddings, output, "reversed")
    # Replacing the digest in the record cannot change the completed encoding manifest.
    path = vectors.with_name("record.json")
    path.write_text(json.dumps(json.loads(path.read_bytes()) | {"vectors_sha256": sha256(vectors)}))
    with pytest.raises(ValueError, match="manifest differs"):
        append_book(source, imported, embeddings, output, "reversed")
    assert not output.exists()


def test_second_book_uses_local_rows_without_reencoding_the_first(
    tmp_path, native_book, monkeypatch
):
    source, imported, prose = native_book
    encoder = BookEncoder()
    first = tmp_path / "first"
    encoded = encode_book(imported, tmp_path / "encoded", encoder)
    release = append_book(source, imported, encoded, first, "one")
    before = sha256(first / "current.json")

    monkeypatch.setattr(import_wals, "WORK_ID", "second-work")
    monkeypatch.setattr(import_wals, "DOCUMENT_ID", "second-document")
    monkeypatch.setattr(import_wals, "TITLE", "Second synthetic book")
    another = tmp_path / "another"
    build_book(fixture_cldf(tmp_path), another, expected_chapters=2)
    second = encode_book(another, tmp_path / "second", encoder)
    combined = tmp_path / "combined"
    selected = append_book(first, another, second, combined, "both")
    assert sha256(first / "current.json") == before
    assert selected["readings"][:1] == release["readings"]
    assert len(encoder.texts) == 2 * len(prose)
    queries = np.eye(len(encoder.texts), 2560, dtype=np.float32)
    with LiteratureKnowledgeBase(combined) as kb:
        for i, query in enumerate(queries):
            ordinal, _ = kb.index.dense(query, 1)[0]
            assert ordinal == i
            assert kb.index.get(ordinal)["document_id"] == (
                "second-document" if i >= len(prose) else prose[0]["document_id"]
            )


@pytest.mark.parametrize(
    "field", ["order", "ordinal", "text_sha256", "source_sha256", "model", "plan_sha256"]
)
def test_append_checks_worker_mapping_against_book_even_when_checksums_agree(
    tmp_path, native_book, field
):
    source, imported, _ = native_book
    before = sha256(source / "current.json")
    embeddings = embedded_book(imported, tmp_path / "encoded")
    path = next(embeddings.glob("documents/*/record.json"))
    record = json.loads(path.read_bytes())
    mapping = path.with_name("rows.jsonl")
    rows = [json.loads(line) for line in mapping.read_text().splitlines()]
    if field == "order":
        # Even a self-consistent permutation of rows and vectors is not the source order.
        vectors = path.with_name("vectors.npy")
        np.save(vectors, np.load(vectors)[::-1])
        record["vectors_sha256"] = sha256(vectors)
        rows.reverse()
        for i, row in enumerate(rows):
            row["ordinal"] = i
    elif field in ("ordinal", "text_sha256"):
        rows[0][field] = 1 if field == "ordinal" else "0" * 64
    elif field == "model":
        record["model"]["revision"] = "another-model"
    else:
        record[field] = "0" * 64
    mapping.write_text("".join(json.dumps(row) + "\n" for row in rows))
    record["rows_sha256"] = sha256(mapping)
    path.write_text(json.dumps(record))
    manifest = embeddings / "manifest.json"
    value = json.loads(manifest.read_bytes())
    value["documents"][0]["record_sha256"] = sha256(path)
    manifest.write_text(json.dumps(value))

    output = tmp_path / "candidate"
    with pytest.raises(ValueError, match="row mapping differs|identity differs"):
        append_book(source, imported, embeddings, output, "mismatched")
    assert not output.exists()
    assert sha256(source / "current.json") == before


def test_encode_book_rejects_incompatible_or_partial_encoder_output(tmp_path, native_book):
    _, imported, _ = native_book
    output = tmp_path / "encoded"
    encoder = BookEncoder()
    encoder.profile = encoder.profile | {"max_tokens": 1}
    with pytest.raises(ValueError, match="profile differs"):
        encode_book(imported, output, encoder)
    assert not encoder.texts
    encoder = BookEncoder()
    encoder.documents = lambda texts: np.eye(1, 2560, dtype=np.float32)
    with pytest.raises(ValueError, match="shape or dtype"):
        encode_book(imported, output, encoder)
    assert not output.exists()


def test_changed_source_shard_rejected_before_encoding_or_installation(tmp_path, native_book):
    source, imported, _ = native_book
    embeddings = embedded_book(imported, tmp_path / "encoded")
    changed = shutil.copytree(imported, tmp_path / "changed")
    next(changed.glob("chunks/documents/*/chunks.sqlite")).write_bytes(b"wrong edition")
    encoder = BookEncoder()
    with pytest.raises(ValueError, match="Source shard changed"):
        encode_book(changed, tmp_path / "wrong", encoder)
    assert not encoder.texts
    with pytest.raises(ValueError, match="checksum differs"):
        append_book(source, changed, embeddings, tmp_path / "out", "changed")
    assert not (tmp_path / "out").exists()


def test_vectors_replaced_after_worker_check_cannot_enter_the_candidate(
    tmp_path, native_book, monkeypatch
):
    source, imported, _ = native_book
    embeddings = embedded_book(imported, tmp_path / "encoded")
    vectors = next(embeddings.glob("documents/*/vectors.npy"))
    original = append_assets.add_reading

    def replace_before_copy(*args, **kwargs):
        np.save(vectors, np.load(vectors)[::-1])
        return original(*args, **kwargs)

    monkeypatch.setattr(append_assets, "add_reading", replace_before_copy)
    with pytest.raises(ValueError, match="checksum differs"):
        append_book(source, imported, embeddings, tmp_path / "out", "replaced")
    assert not (tmp_path / "out").exists()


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
