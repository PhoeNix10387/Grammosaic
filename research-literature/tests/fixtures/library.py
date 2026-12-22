"""Minimal publication with independently checkable reading and embedding manifests."""

import json
import sqlite3
from contextlib import closing

from research_literature.preparation.publication import seal
from research_literature.reading.identity import sha256
from research_literature.releases import embedding_path, reading_path


def selected_fixture(root):
    catalog = root / "catalog.sqlite"
    version = root / "releases/test"
    version.mkdir(parents=True)
    with (
        closing(sqlite3.connect(catalog)) as source,
        closing(sqlite3.connect(version / "catalog.sqlite")) as db,
    ):
        source.backup(db)
        db.execute("PRAGMA journal_mode=DELETE")
    item = dict(document_id="d", work_id="w", file_sha256="a" * 64, counts={"prose_blocks": 1})
    shard = root / "content.sqlite"
    shard.write_bytes(b"synthetic reading")
    item["sqlite_sha256"] = sha256(shard)
    info = item | {"files": {"content.sqlite": item["sqlite_sha256"]}}
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(info))
    item["reading_id"] = sha256(manifest)
    folder = root / reading_path(item)
    folder.mkdir(parents=True)
    shard.rename(folder / "content.sqlite")
    manifest.rename(folder / "manifest.json")
    profile = "synthetic"
    manifest.write_text(
        json.dumps(
            dict(document_id="d", file_sha256="a" * 64, profile=profile, rows=[["chunk", "digest"]])
        )
    )
    item["embedding_id"] = sha256(manifest)
    vectors = root / embedding_path(profile, item)
    vectors.mkdir(parents=True)
    manifest.rename(vectors / "manifest.json")
    (vectors / "vectors.npy").write_bytes(b"synthetic vector asset")
    (version / "vectors.npy").write_bytes(b"synthetic vector asset")
    (version / "search.sqlite").write_bytes(b"synthetic index asset")
    seal(root, "test", [item], dict(profile=profile, documents=1, rows=1))
    return folder, vectors
