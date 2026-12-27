"""Relocation must preserve meaning, including code order and binary sources."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from threading import Barrier

import pytest
from research_data.access import open_database
from research_data.linking import (
    open_geographic_areas,
    open_language_references,
    open_language_society,
)
from research_data.snapshot import prepared_digest
from research_data.source_catalog import (
    OBJECT_SOURCES,
    PUBLIC_SOURCES,
    SOURCE_FORMATS,
    pinned_sources,
)
from snapshot_paths import DATA_ROOT


def prepare(path, *, archive="abc", rule="nearest", first="A", second="B", binary=b"tree"):
    source = {"provenance": {"commit": "same", "archive_sha256": archive,
                             "retrieved_at": path.name}}
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        metadata = {
            "source": source, "rule": rule,
            "inputs": {"source": {"path": str(path), "source": source}},
            "root": str(path.parent),
        }
        for k, v in metadata.items():
            db.execute("INSERT INTO metadata VALUES(?,?)", (k, json.dumps(v)))
        db.execute("CREATE TABLE objects (value TEXT, attachment BLOB)")
        db.executemany("INSERT INTO objects VALUES(?,?)", [(first, binary), (second, None)])
        db.commit()
    return prepared_digest(path)


def test_portable_digest_covers_sources_rules_and_ordered_values(tmp_path):
    a = prepare(tmp_path / "original")
    assert prepare(tmp_path / "different-download") == a
    assert prepare(tmp_path / "other-release", archive="abd") != a
    assert prepare(tmp_path / "other-policy", rule="random") != a
    assert prepare(tmp_path / "reversed", first="B", second="A") != a
    assert prepare(tmp_path / "binary", binary=b"TREE") != a
    assert prepare(tmp_path / "missing", second=None) != a


def test_declared_view_follows_public_rows_and_columns_across_installations(tmp_path):
    def projection(name, expression, extra="", order=""):
        path = tmp_path / name
        metadata = {
            "format": SOURCE_FORMATS["autotyp"],
            "source": {},
            "tables": {"languages": {"columns": {"language_id": {}}}},
        }
        with closing(sqlite3.connect(path)) as db:
            db.executescript(f"""
                CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE register (LID TEXT, _source_row INTEGER);
                INSERT INTO register VALUES ('example', 2), (NULL, 1);
                CREATE VIEW languages AS
                    SELECT {expression} AS language_id, _source_row {extra} FROM register {order};
            """)
            db.executemany("INSERT INTO metadata VALUES (?,?)", [
                (key, json.dumps(value)) for key, value in metadata.items()
            ])
            db.commit()
        with open_database("autotyp", path=path) as reader:
            return [row["language_id"] for row in reader.languages()], prepared_digest(path)

    # Both expressions below have the same SQLite column declaration.
    rows, digest = projection("original", "NULLIF(LID, '')")
    assert rows == [None, "example"]
    # The adapter orders by the source locator, irrespective of view syntax.
    assert projection("equivalent", "NULLIF(LID, '')", order="ORDER BY LID DESC") == (rows, digest)
    changed, changed_digest = projection("changed", "upper(LID)")
    assert changed == [None, "EXAMPLE"] and changed_digest != digest
    assert projection("extra", "NULLIF(LID, '')", extra=", LID AS alternative")[1] != digest


def test_installed_sources_and_association_inputs_match_their_manifests():
    connections = {
        "geographic-areas": (open_geographic_areas, set(OBJECT_SOURCES)),
        "language-references": (open_language_references, set(PUBLIC_SOURCES)),
        "language-society": (open_language_society, {"grambank", "wals", "dplace", "glottolog"}),
    }
    readers = {name: partial(open_database, name) for name in PUBLIC_SOURCES}
    readers.update({name: opener for name, (opener, _) in connections.items()})

    def identity(info):
        return info["archive_sha256"], info.get("commit"), info.get("version")

    for name in readers:
        group = "associations" if name in connections else "databases"
        if not (DATA_ROOT / group / name / "prepared/data.sqlite").is_file():
            pytest.skip("Requires the full prepared installation")
    sources = {}
    for name, opener in readers.items():
        with opener(root=DATA_ROOT) as reader:
            metadata = reader.metadata
            if name in connections:
                assert set(metadata["inputs"]) == connections[name][1]
                for key, value in metadata["inputs"].items():
                    assert identity(value["source"]["provenance"]) == sources[key]
            else:
                manifest = json.loads(reader.path.with_name("manifest.json").read_text())
                assert metadata["format"] == manifest["format"] == SOURCE_FORMATS[name]
                assert metadata["source"] == manifest["source"]
                sources[name] = identity(metadata["source"]["provenance"])
                assert sources[name] == identity(pinned_sources()[name])
                for table in metadata["tables"]:
                    count = reader.connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
                    assert count[0] == (
                        manifest["counts"][table] if "counts" in manifest
                        else manifest["tables"][table]["row_count"]
                    )
        for other, wrong_reader in readers.items():
            if other != name:
                with pytest.raises(ValueError):
                    wrong_reader(path=reader.path)


def test_concurrent_activation_hashes_changed_content_once(tmp_path, monkeypatch):
    from research_data import snapshot

    path = tmp_path / "prepared"
    previous = prepare(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE objects SET value = 'C' WHERE rowid=1")
        db.commit()
    reads = 0
    metadata = snapshot._metadata

    def count(db):
        nonlocal reads
        reads += 1
        return metadata(db)

    monkeypatch.setattr(snapshot, "_metadata", count)
    ready = Barrier(4)

    def open_again():
        ready.wait(timeout=5)
        return prepared_digest(path)

    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(open_again) for _ in range(4)]
    updated = {job.result() for job in jobs}
    assert previous not in updated and len(updated) == 1
    assert reads == 1
