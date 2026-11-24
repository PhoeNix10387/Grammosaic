"""Recovery checks use synthetic bytes, never production resources or vector readers."""

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from research_literature.commands.recovery import MANIFEST, restore, snapshot, verify
from research_literature.reading.identity import sha256
from research_literature.search.knowledge_base import catalog_content_sha256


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
    with sqlite3.connect(root / "catalog.sqlite") as db:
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


def test_selected_release_recovery_includes_vectors_and_index(tmp_path):
    root, package, target = (tmp_path / name for name in ("source", "snapshot", "restored"))
    resource(root)

    def component(relative, payload):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload))
        return {"manifest": relative, "sha256": sha256(path)}

    chosen = "parsed/releases/p/documents/d/raw/document.json"
    parts = {
        "parsed": component(
            "parsed/releases/p/manifest.json",
            {
                "status": "complete",
                "documents": [
                    {
                        "document_id": "d",
                        "file_sha256": "a" * 64,
                        "preferred": "raw",
                        "versions": {"raw": "parsed/releases/p/documents/d/raw"},
                        "files": {chosen: {"sha256": "b" * 64}},
                    }
                ],
            },
        ),
        "chunks": component(
            "chunks/releases/c/manifest.json",
            {
                "status": "complete_not_selected",
                "documents": [
                    {
                        "document_id": "d",
                        "file_sha256": "a" * 64,
                        "preferred": "raw",
                        "parse_sha256": "b" * 64,
                    }
                ],
            },
        ),
        "embeddings": component(
            "embeddings/releases/e/manifest.json",
            {
                "status": "complete_not_selected",
                "profile": "qwen3-4b-v1",
                "documents": [{"document_id": "d", "file_sha256": "a" * 64, "row_count": 1}],
            },
        ),
    }
    parts["search"] = component(
        "search/releases/s/manifest.json",
        {
            "status": "complete_not_selected",
            "profile": "qwen3-4b-v1",
            "documents": 1,
            "rows": 1,
            "chunk_manifest_sha256": parts["chunks"]["sha256"],
            "embedding_manifest_sha256": parts["embeddings"]["sha256"],
        },
    )
    (root / "embeddings/releases/e/vectors.npy").write_bytes(b"synthetic vector asset")
    (root / "search/releases/s/index.sqlite").write_bytes(b"synthetic index asset")
    release = root / "releases/v1.json"
    component(
        "releases/v1.json",
        {
            "schema": "literature-knowledge-base-v1",
            "status": "locked",
            "id": "v1",
            "catalog_content_sha256": catalog_content_sha256(root / "catalog.sqlite"),
            **parts,
        },
    )
    (root / "current.json").write_text(
        json.dumps(
            {
                "release": "releases/v1.json",
                "sha256": sha256(release),
            }
        )
    )
    manifest = snapshot(root, package)
    assert manifest["format"] == 2
    assert verify(package)["passed"]
    assert restore(package, target)["passed"]
    assert (
        target / "literature/embeddings/releases/e/vectors.npy"
    ).read_bytes() == b"synthetic vector asset"
    assert (
        target / "literature/search/releases/s/index.sqlite"
    ).read_bytes() == b"synthetic index asset"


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
