"""Recovery drills use only synthetic catalogues, native text and local test vectors."""

import hashlib
import json
import shutil
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import pytest

from research_literature.commands import recovery_files
from research_literature.commands.empty_library import initialize
from research_literature.commands.import_wals import build_book
from research_literature.commands.recovery import MANIFEST, restore, snapshot, verify
from research_literature.preparation.append_assets import append_book
from research_literature.reading.identity import sha256
from research_literature.releases import document_path
from research_literature.search.knowledge_base import (
    LiteratureKnowledgeBase,
    catalog_content_sha256,
)
from tests.fixtures.book_embeddings import embedded_book
from tests.test_wals_import import fixture_cldf


def resource(root, *, unified=True):
    root.mkdir()
    (root / "documents").mkdir()
    (root / "parsed").mkdir()
    original = b"Synthetic original bytes; not parsed by this test."
    digest = hashlib.sha256(original).hexdigest()
    (root / "documents/source.pdf").write_bytes(original)
    (root / "parsed/source.json.gz").write_bytes(b"Preserved parsed bytes")
    (root / "vectors").mkdir()
    (root / "vectors/never-read.bin").write_bytes(b"Do not read")
    with closing(sqlite3.connect(root / "catalog.sqlite")) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE metadata(key PRIMARY KEY,value)")
        db.execute(
            "INSERT INTO metadata VALUES (?,?)",
            (
                "project_catalog_meta",
                json.dumps({"edition": "Synthetic review edition", "scope": "References"}),
            ),
        )
        db.execute("CREATE TABLE documents(sha256,source_path,parsed_path)")
        db.execute(
            "INSERT INTO documents VALUES (?,?,?)",
            (digest, "documents/source.pdf", "parsed/source.json.gz"),
        )
        if unified:
            db.execute("CREATE TABLE works(work_id,payload)")
            db.execute("INSERT INTO works VALUES (?,?)", ("work:ref", "{}"))
            db.execute("CREATE TABLE aliases(alias,work_id,payload)")
            db.execute(
                "INSERT INTO aliases VALUES (?,?,?)",
                (
                    "project:ref",
                    "work:ref",
                    json.dumps(
                        {
                            "id": "ref",
                            "title": "Synthetic",
                            "files": [{"path": "documents/source.pdf", "sha256": digest}],
                        }
                    ),
                ),
            )
    return digest


def test_matching_restore_and_independent_bytes_without_vector_access(tmp_path, monkeypatch):
    root, package, target = (tmp_path / name for name in ("source", "snapshot", "restored"))
    resource(root)
    original_open = Path.open

    def guarded_open(path, *args, **kwargs):
        if "vectors" in path.parts:
            raise AssertionError("Recovery opened vector data")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    manifest = snapshot(root, package)
    assert manifest["counts"] == {"documents": 1, "parsed_links": 1}
    export = json.loads((package / "docs/catalog.json").read_text())
    assert export["edition"] == "Synthetic review edition"
    assert export["scope"] == "References"
    assert export["records"][0]["work_id"] == "work:ref"
    assert export["records"][0]["source"] == {"work_id": "work:ref"}
    assert verify(package)["passed"]
    assert restore(package, target)["passed"]
    assert not (target / "literature/vectors").exists()
    assert not (target / "literature/search").exists()
    restored = target / "literature/documents/source.pdf"
    assert restored.stat().st_ino != (root / "documents/source.pdf").stat().st_ino
    restored.write_bytes(b"Restore drill corruption")
    assert (root / "documents/source.pdf").read_bytes().startswith(b"Synthetic")
    assert verify(package)["passed"]
    with pytest.raises(ValueError, match="checksum"):
        verify(target)


@pytest.fixture(scope="module")
def publication(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("published")
    empty, imported, root = (tmp / name for name in ("empty", "book", "library"))
    initialize(empty)
    build_book(fixture_cldf(tmp), imported, expected_chapters=2)
    append_book(empty, imported, embedded_book(imported, tmp / "vectors"), root, "edition")
    return root


def test_selected_release_recovers_exact_dependencies_and_readable_prose(
    publication, tmp_path, monkeypatch
):
    root, package, target = (tmp_path / name for name in ("source", "snapshot", "restored"))
    shutil.copytree(publication, root)
    expected = {
        p.relative_to(root) for p in root.rglob("*") if p.is_file() and p.name != "README.md"
    }
    for directory in [
        root / "documents",
        next((root / "readings").rglob("content.sqlite")).parent,
        next((root / "embeddings").rglob("vectors.npy")).parent,
        root / "releases/edition",
    ]:
        (directory / "unregistered.txt").write_bytes(b"never copy")
    (root / "releases/obsolete").mkdir()
    (root / "releases/obsolete/manifest.json").write_bytes(b"never copy")
    before = {p: (p.stat().st_mtime_ns, sha256(p)) for p in root.rglob("*") if p.is_file()}
    calls = Counter()
    file_digest = hashlib.file_digest

    def measured(stream, *args, **kwargs):
        path = Path(stream.name)
        # Resolving the small release descriptor is also part of opening the catalogue.
        if not (path.name == "manifest.json" and path.parent.parent.name == "releases"):
            calls[path] += 1
        return file_digest(stream, *args, **kwargs)

    def checked_once():
        assert len(calls) == len(manifest["files"]) - 1 and max(calls.values()) == 1
        calls.clear()

    monkeypatch.setattr(hashlib, "file_digest", measured)
    manifest = snapshot(root, package)
    assert manifest["format"] == 3
    checked_once()
    assert {p: (p.stat().st_mtime_ns, sha256(p)) for p in root.rglob("*") if p.is_file()} == before
    calls.clear()
    assert verify(package)["passed"]
    checked_once()
    assert restore(package, target)["passed"]
    checked_once()
    restored = target / "literature"
    for folder in (package / "literature", restored):
        assert {p.relative_to(folder) for p in folder.rglob("*") if p.is_file()} == expected
        assert all(sha256(folder / p) == sha256(root / p) for p in expected)
    with LiteratureKnowledgeBase(restored) as library:
        result = library.lexical("Preserve inline words")[0]
        assert "Preserve inline words and IPA /tʃ/" in result["context"]["hit"]["search_text"]
        assert Path(result["source"]["source_path"]).is_relative_to(restored)
        assert result["hit"]["chunk_id"] == result["context"]["hit"]["id"]


@pytest.mark.parametrize(
    "pattern",
    [
        "documents/**/*.html",
        "readings/**/manifest.json",
        "readings/**/content.sqlite",
        "readings/**/document.json",
        "embeddings/**/manifest.json",
        "embeddings/**/vectors.npy",
        "releases/*/manifest.json",
        "releases/*/catalog.sqlite",
        "releases/*/search.sqlite",
        "releases/*/vectors.npy",
    ],
)
def test_damage_before_snapshot_fails_without_publishing(publication, tmp_path, pattern):
    root = shutil.copytree(publication, tmp_path / "library")
    broken = next(root.glob(pattern))
    broken.write_bytes(b"Damage before backup")
    with pytest.raises(ValueError, match=broken.name):
        snapshot(root, tmp_path / "failed")
    assert not (tmp_path / "failed").exists()
    assert not list(tmp_path.glob(".recovery-*"))


def test_registered_original_without_reading_is_preserved(publication, tmp_path):
    root = shutil.copytree(publication, tmp_path / "library")
    extra = b"Registered, waiting for parsing"
    digest = hashlib.sha256(extra).hexdigest()
    relative = document_path(digest, ".pdf")
    (root / relative).parent.mkdir(exist_ok=True)
    (root / relative).write_bytes(extra)
    catalogue = root / "releases/edition/catalog.sqlite"
    with closing(sqlite3.connect(catalogue)) as db, db:
        db.execute(
            "INSERT INTO documents (sha256,document_id,work_id,canonical_document_id,status,"
            "title,authors,document_type,source_path,metadata_json,created_at,updated_at) "
            "SELECT ?,'extra',work_id,'extra','pending_parse',title,authors,document_type,"
            "?,'{}',created_at,updated_at FROM documents",
            (digest, str(relative)),
        )
    release = catalogue.parent / "manifest.json"
    spec = json.loads(release.read_bytes())
    spec["catalog_content_sha256"] = catalog_content_sha256(catalogue)
    release.write_text(json.dumps(spec))
    pointer = root / "current.json"
    pointer.write_text(json.dumps(json.loads(pointer.read_bytes()) | {"sha256": sha256(release)}))
    package = tmp_path / "package"
    assert snapshot(root, package)["counts"]["documents"] == 2
    assert (package / "literature" / relative).read_bytes() == extra


@pytest.mark.parametrize(
    "change", ["rehashed_shard", "extra_original", "missing_embedded", "downgrade"]
)
def test_recovery_manifest_cannot_override_publication(publication, tmp_path, change):
    package, target = tmp_path / "package", tmp_path / "restored"
    manifest = snapshot(publication, package)
    entries = manifest["files"]
    if change == "downgrade":
        manifest["format"] = 1
        message = "publication pointer"
    elif change == "missing_embedded":
        entries.remove(next(item for item in entries if "embeddings/" in item["path"]))
        message = "missing from manifest"
    else:
        if change == "extra_original":
            entry = {"path": "literature/documents/extra.pdf"}
            entries.append(entry)
            message = "Unsupported recovery asset"
        else:
            entry = next(item for item in entries if item["path"].endswith("/content.sqlite"))
            message = "content.sqlite"
        path = package / entry["path"]
        path.write_bytes(b"New checksum in backup manifest only")
        entry.update(bytes=path.stat().st_size, sha256=sha256(path))
    (package / MANIFEST).write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match=message):
        verify(package)
    with pytest.raises(ValueError, match=message):
        restore(package, target)
    assert not target.exists()
    assert not list(tmp_path.glob(".restore-*"))


def test_matching_checksums_still_require_working_postings(publication, tmp_path):
    package = tmp_path / "package"
    manifest = snapshot(publication, package)
    library = package / "literature"
    pointer = library / "current.json"
    selection = json.loads(pointer.read_bytes())
    release = library / selection["release"]
    index = release.parent / "search.sqlite"
    with closing(sqlite3.connect(index)) as db, db:
        db.execute("INSERT INTO fts_words(fts_words) VALUES ('delete-all')")
        assert db.execute("SELECT count(*) FROM fts_words").fetchone()[0] > 0
    spec = json.loads(release.read_bytes())
    spec["search"]["database_sha256"] = sha256(index)
    release.write_text(json.dumps(spec))
    pointer.write_text(json.dumps(selection | {"sha256": sha256(release)}))
    for entry in manifest["files"]:
        path = package / entry["path"]
        entry.update(bytes=path.stat().st_size, sha256=sha256(path))
    (package / MANIFEST).write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="fts_words"):
        restore(package, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_digest_cannot_be_reused_after_staged_file_changes(publication, tmp_path, monkeypatch):
    package = tmp_path / "package"
    snapshot(publication, package)

    def changed(path):
        digest = sha256(path)
        if path.name == "content.sqlite":
            assert package not in path.parents
            path.write_bytes(b"changed after initial checksum")
        return digest

    monkeypatch.setattr(recovery_files, "sha256", changed)
    with pytest.raises(ValueError, match="changed during recovery"):
        restore(package, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_snapshot_rejects_concurrent_edition_switch(publication, tmp_path, monkeypatch):
    root = shutil.copytree(publication, tmp_path / "source")

    def switch(path):
        if path.name == "search.sqlite":
            (root / "current.json").write_text("{}")
        return sha256(path)

    monkeypatch.setattr(recovery_files, "sha256", switch)
    with pytest.raises(ValueError, match="pointer changed"):
        snapshot(root, tmp_path / "snapshot")
    assert not (tmp_path / "snapshot").exists()


def test_empty_library_requires_no_index(tmp_path):
    root, package, target = (tmp_path / name for name in ("source", "snapshot", "restored"))
    initialize(root)
    snapshot(root, package)
    assert verify(package)["counts"]["documents"] == 0
    assert restore(package, target)["passed"]
    with LiteratureKnowledgeBase(target / "literature") as library:
        assert library.lexical("kinship") == []


def test_closed_workspace_snapshot_does_not_recreate_sidecars(tmp_path):
    root = tmp_path / "source"
    resource(root)
    (root / "documents/unregistered.pdf").write_bytes(b"unlisted")
    assert not list(root.glob("catalog.sqlite-*"))
    package = tmp_path / "snapshot"
    snapshot(root, package)
    assert not list(root.glob("catalog.sqlite-*"))
    assert not (package / "literature/documents/unregistered.pdf").exists()


def test_corrupt_parsed_bytes_prevent_publication(tmp_path):
    root, package, target = (tmp_path / name for name in ("source", "snapshot", "restored"))
    resource(root)
    snapshot(root, package)
    (package / "literature/parsed/source.json.gz").write_bytes(b"Changed")
    with pytest.raises(ValueError, match="checksum"):
        restore(package, target)
    assert not target.exists()


def test_existing_targets_refused_and_failed_snapshot_is_atomic(tmp_path):
    root, package = tmp_path / "source", tmp_path / "snapshot"
    resource(root)
    snapshot(root, package)
    with pytest.raises(FileExistsError):
        snapshot(root, package)
    with pytest.raises(FileExistsError):
        restore(package, root)
    (root / "documents/source.pdf").write_bytes(b"Corruption")
    with pytest.raises(ValueError, match="identity"):
        snapshot(root, tmp_path / "failed")
    assert not (tmp_path / "failed").exists()
    assert not list(tmp_path.glob(".recovery-*"))


def test_schema_three_preserves_portable_docs_and_files(tmp_path):
    root, package = tmp_path / "source", tmp_path / "snapshot"
    resource(root, unified=False)
    docs = tmp_path / "docs"
    (docs / "papers").mkdir(parents=True)
    original = b"Registered new reference, no extraction"
    (docs / "papers/new.pdf").write_bytes(original)
    catalog = docs / "catalog.json"
    record = {
        "records": [
            {
                "files": [
                    {
                        "path": "papers/new.pdf",
                        "sha256": hashlib.sha256(original).hexdigest(),
                    }
                ]
            }
        ]
    }
    catalog.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="requires --docs-catalog"):
        snapshot(root, tmp_path / "missing-docs")
    snapshot(root, package, catalog)
    assert json.loads((package / "docs/catalog.json").read_text()) == record
    assert (package / "docs/papers/new.pdf").read_bytes() == original
    assert verify(package)["passed"]


def test_unsafe_catalog_links_and_manifests_refused(tmp_path):
    root, package = tmp_path / "source", tmp_path / "snapshot"
    resource(root)
    snapshot(root, package)
    manifest = json.loads((package / MANIFEST).read_text())
    manifest["files"].append(
        {"path": "literature/vectors/never-read.bin", "bytes": 0, "sha256": "never checked"}
    )
    (package / MANIFEST).write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Unsupported"):
        verify(package)
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute("UPDATE documents SET source_path='../outside.pdf'")
    with pytest.raises(ValueError, match="outside documents"):
        snapshot(root, tmp_path / "bad-path")


def test_symlinked_resources_refused(tmp_path):
    root = tmp_path / "source"
    resource(root)
    (root / "parsed/linked.json").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="Symlink"):
        snapshot(root, tmp_path / "snapshot")


def test_manifest_cannot_omit_required_preserved_bytes(tmp_path):
    root, package = tmp_path / "source", tmp_path / "snapshot"
    resource(root)
    snapshot(root, package)
    manifest = json.loads((package / MANIFEST).read_text())
    manifest["files"] = [
        file for file in manifest["files"] if file["path"] != "literature/parsed/source.json.gz"
    ]
    (package / MANIFEST).write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="missing from manifest"):
        verify(package)


def test_snapshot_does_not_discard_signs_of_a_lost_catalogue_wal(tmp_path):
    root, package = tmp_path / "source", tmp_path / "snapshot"
    resource(root)
    (root / "catalog.sqlite-shm").write_bytes(b"original")
    with pytest.raises(ValueError, match="SQLite WAL"):
        snapshot(root, package)
    assert not package.exists()
    assert not (root / "catalog.sqlite-wal").exists()
    assert (root / "catalog.sqlite-shm").read_bytes() == b"original"


def test_snapshot_includes_committed_wal_rows(tmp_path):
    root, package = tmp_path / "source", tmp_path / "snapshot"
    resource(root)
    with sqlite3.connect(root / "catalog.sqlite") as writer:
        writer.execute("INSERT INTO works VALUES (?,?)", ("work:wal", "{}"))
        writer.execute(
            "INSERT INTO aliases VALUES (?,?,?)",
            ("project:wal", "work:wal", json.dumps({"id": "wal", "files": []})),
        )
        writer.commit()
        assert (root / "catalog.sqlite-wal").stat().st_size > 0
        snapshot(root, package)
    export = json.loads((package / "docs/catalog.json").read_text())
    assert any(record["id"] == "wal" for record in export["records"])
    assert not (package / "literature/catalog.sqlite-wal").exists()
    assert not (package / "literature/catalog.sqlite-shm").exists()


def test_optional_chunk_release_is_preserved_and_verified(tmp_path):
    root, package, target = (tmp_path / name for name in ("source", "snapshot", "restored"))
    resource(root)
    release = root / "chunks/pilot"
    release.mkdir(parents=True)
    (release / "chunks.sqlite").write_bytes(b"Frozen chunk fixture")
    (release / "manifest.json").write_text('{"status":"pilot_only"}')
    snapshot(root, package)
    assert restore(package, target)["passed"]
    restored = target / "literature/chunks/pilot/chunks.sqlite"
    assert restored.read_bytes() == b"Frozen chunk fixture"
    restored.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        verify(target)
