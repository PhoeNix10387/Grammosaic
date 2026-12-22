import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from research_literature.reading.identity import sha256
from research_literature.reading.validation import (
    catalog_signature,
    validate_catalog,
    validate_file,
)

pytest_plugins = ["tests.test_literature_reading_boundaries"]


def logical_digest(path):
    with sqlite3.connect(path) as db:
        return hashlib.sha256("\n".join(db.iterdump()).encode()).hexdigest()


def test_repeated_and_concurrent_readers_reuse_validation(tmp_path):
    path = tmp_path / "shard.sqlite"
    path.write_bytes(b"chunk contents")
    digest = Mock(side_effect=sha256)
    expected = sha256(path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: validate_file(path, expected, digest), range(12)))
    assert digest.call_count == 1


def test_file_revision_and_expected_digest_are_part_of_key(tmp_path):
    path = tmp_path / "shard.sqlite"
    path.write_bytes(b"original")
    digest = Mock(side_effect=sha256)
    expected = sha256(path)
    validate_file(path, expected, digest)
    for _ in range(2):
        with pytest.raises(ValueError, match="checksum changed"):
            validate_file(path, "different expected hash", digest)
    assert digest.call_count == 3  # Failures are never cached.
    path.write_bytes(b"modified")  # Same byte count still invalidates.
    with pytest.raises(ValueError, match="checksum changed"):
        validate_file(path, expected, digest)
    validate_file(path, sha256(path), digest)
    assert digest.call_count == 5


def test_catalog_wal_changes_invalidate_with_unchanged_main_file(tmp_path):
    path = tmp_path / "catalog.sqlite"
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE items (value TEXT)")
        db.execute("INSERT INTO items VALUES ('before')")
        db.commit()
        digest = Mock(side_effect=logical_digest)
        expected = logical_digest(path)
        before = catalog_signature(path)
        validate_catalog(path, expected, digest)
        validate_catalog(path, expected, digest)
        assert digest.call_count == 1
        db.execute("UPDATE items SET value='after'")
        db.commit()
        after = catalog_signature(path)
        assert before[0] == after[0]
        assert before[1] != after[1]
        with pytest.raises(ValueError, match="checksum changed"):
            validate_catalog(path, expected, digest)
        # Reuse existing WAL allocation: truncate/reset then update in place.
        db.execute("PRAGMA wal_checkpoint(RESTART)")
        validate_catalog(path, logical_digest(path), digest)
        before = catalog_signature(path)
        db.execute("UPDATE items SET value='again'")
        db.commit()
        after = catalog_signature(path)
        assert before[0] == after[0]
        assert before[1][3] == after[1][3]
        with pytest.raises(ValueError, match="checksum changed"):
            validate_catalog(path, expected, digest)
    finally:
        db.close()


def test_mutation_during_hash_is_rejected_and_not_cached(tmp_path):
    path = tmp_path / "shard.sqlite"
    path.write_bytes(b"original")
    expected = sha256(path)

    def mutate(path):
        path.write_bytes(b"modified")
        return expected

    with pytest.raises(ValueError, match="during validation"):
        validate_file(path, expected, mutate)
    digest = Mock(side_effect=sha256)
    with pytest.raises(ValueError, match="checksum changed"):
        validate_file(path, expected, digest)
    assert digest.call_count == 1


def test_empty_wal_has_same_signature_as_absent_wal(tmp_path):
    path = tmp_path / "catalog.sqlite"
    path.write_bytes(b"database")
    before = catalog_signature(path)
    path.with_name(path.name + "-wal").touch()
    assert catalog_signature(path) == before


def test_real_constructors_and_readers_reuse_validations(installed, monkeypatch):
    from research_literature.search import knowledge_base as module

    root, _, _ = installed
    catalog_digest = Mock(wraps=module.catalog_content_sha256)
    file_digest = Mock(wraps=module.sha256)
    reader_factory = Mock(wraps=module.ChunkReader)
    monkeypatch.setattr(module, "catalog_content_sha256", catalog_digest)
    monkeypatch.setattr(module, "sha256", file_digest)
    monkeypatch.setattr(module, "ChunkReader", reader_factory)
    for _ in range(3):
        with module.LiteratureKnowledgeBase(root) as library:
            with library.reader("document") as first:
                assert first.get("units", "unit:1")["id"] == "unit:1"
            with library.reader("document") as second:
                assert first is second
        with pytest.raises(sqlite3.ProgrammingError):
            first.db.execute("SELECT 1")
    assert catalog_digest.call_count == 1
    assert reader_factory.call_count == 3
    assert sum(call.args[0].name == "content.sqlite" for call in file_digest.call_args_list) == 1


def test_live_catalogue_accepts_checkpoint_and_rejects_wal_mutation(installed):
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    root, _, _ = installed
    writer = sqlite3.connect(root / "releases/test/catalog.sqlite")
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        # Physical page/header changes do not alter logical catalogue contents.
        with LiteratureKnowledgeBase(root) as library:
            writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            library.check()
            before = catalog_signature(root / "releases/test/catalog.sqlite")
            writer.execute("UPDATE works SET payload='{}' WHERE work_id='paper'")
            writer.commit()
            assert catalog_signature(root / "releases/test/catalog.sqlite")[0] == before[0]
            with pytest.raises(ValueError, match="catalogue changed"):
                library.check()
    finally:
        writer.close()


def test_cached_reader_rejects_changed_shard_and_closes_it(installed):
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    root, _, _ = installed
    with LiteratureKnowledgeBase(root) as library:
        with library.reader("document") as reader:
            reader.get("units", "unit:1")
        with sqlite3.connect(reader.path) as db:
            db.execute("UPDATE units SET payload='{}'")
        with pytest.raises(ValueError, match="chunk shard changed"), library.reader("document"):
            pass
        with pytest.raises(sqlite3.ProgrammingError):
            reader.db.execute("SELECT 1")


def test_reader_lru_closes_evicted_connections(installed):
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    root, _, _ = installed
    with LiteratureKnowledgeBase(root) as library:
        item = library.documents["document"]
        library.documents = {str(i): item for i in range(9)}
        readers = []
        for i in range(9):
            with library.reader(str(i)) as reader:
                readers.append(reader)
        assert len(library._readers) == 8
        with pytest.raises(sqlite3.ProgrammingError):
            readers[0].db.execute("SELECT 1")
        assert readers[-1].db.execute("SELECT 1").fetchone() == (1,)


def test_readers_share_verified_addresses_but_never_open_handles_or_changed_assets(installed):
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    root, *_ = installed
    with LiteratureKnowledgeBase(root) as a, LiteratureKnowledgeBase(root) as b:
        assert a.documents is b.documents
        assert a.catalog is not b.catalog
        with pytest.raises(TypeError):
            a.documents["document"]["work_id"] = "another"
        with pytest.raises(TypeError):
            a.release["readings"][0]["work_id"] = "another"
    manifest = root / "releases/test/manifest.json"
    manifest.write_bytes(manifest.read_bytes() + b" ")
    with pytest.raises(ValueError, match="descriptor changed"):
        LiteratureKnowledgeBase(root)
