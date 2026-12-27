"""Scientific identity of installed sources and associations, independent of location."""

import hashlib
import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from threading import Lock

from .discovery import signature
from .source_catalog import source_format

_reading = Lock()


def _source(source):
    provenance = source.get("provenance", {})
    if not provenance.get("archive_sha256"):
        return source
    # Download times and notes about the latest upstream release vary between
    # installations. Keep the pinned archive and its declared revision.
    pinned = {k: provenance[k] for k in ("archive_sha256", "commit", "version") if k in provenance}
    return {**source, "provenance": pinned}


def _metadata(db):
    metadata = {key: json.loads(value) for key, value in db.execute("SELECT key,value FROM metadata")}
    if "source" in metadata:
        metadata["source"] = _source(metadata["source"])
        if "tables" in metadata and metadata["source"].get("provenance", {}).get("archive_sha256"):
            metadata["format"] = source_format(metadata)
    if "inputs" in metadata:
        # These paths document the build host. The installed readers use the
        # selected root, and the snapshot includes each actual source separately.
        metadata.pop("root", None)
        for entry in metadata["inputs"].values():
            entry.pop("path", None)
            entry["source"] = _source(entry["source"])
    return metadata


def _blob(value):
    # Binary source attachments (notably trees) are not text cells.
    return {"sha256": hashlib.sha256(value).hexdigest()}


@lru_cache(maxsize=64)
def _digest(path, stamp):
    digest = hashlib.sha256(b"research-data:prepared-rows:2\n")

    def encode(value):
        return json.dumps(
            value, sort_keys=True, allow_nan=False, ensure_ascii=False,
            separators=(",", ":"), default=_blob,
        ).encode()

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        metadata = _metadata(db)
        digest.update(encode(metadata))
        relations = db.execute(
            "SELECT type,name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name <> 'metadata' AND name NOT GLOB 'sqlite_*' ORDER BY name"
        )
        for kind, name in relations:
            if kind == "view" and name not in metadata.get("tables", {}):
                continue
            quoted = '"' + name.replace('"', '""') + '"'
            columns = db.execute(f"PRAGMA table_info({quoted})").fetchall()
            digest.update(encode([kind, name, columns]))
            # Row order, duplicate observations, raw row locators and nulls
            # are significant. SQLite page layout and index order are not.
            # Public views have no rowid. Follow the reader's source order.
            if kind == "view":
                rows = db.execute(f"SELECT * FROM {quoted} ORDER BY _source_row")
            else:
                rows = db.execute(f"SELECT rowid,* FROM {quoted} ORDER BY rowid")
            # Hash one JSON array per relation, independent of the I/O batch size.
            digest.update(b"[")
            comma = b""
            while batch := rows.fetchmany(512):
                digest.update(comma)
                digest.update(encode(batch)[1:-1])
                comma = b","
            digest.update(b"]")
    if signature(path) != stamp:
        raise ValueError("Prepared data changed while computing its scientific identity")
    return digest.hexdigest()


def prepared_digest(path):
    """Hash one completed, read-only prepared store. Never cache its rows."""
    path = Path(path).resolve(strict=True)
    # Concurrent warm-up, status requests and first use share the same cold read.
    # Only opening an installation takes this lock. Row reads never acquire it.
    with _reading:
        return _digest(path, signature(path))
