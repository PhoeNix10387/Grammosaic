"""Relocation must preserve meaning, including code order and binary sources."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

from research_data.snapshot import prepared_digest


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
