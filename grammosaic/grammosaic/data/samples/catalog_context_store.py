"""Freeze and read the unified directory context independently of sources and accounts."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic.data.samples.catalog_context import CATALOG_CONTEXT_VERSION
from grammosaic.data.sources.frozen import FrozenFiles


class CatalogContextReader:
    """Verify saved bytes once, then page or locate only requested original objects."""

    def __init__(self, directory: Path, *, expected_id=None):
        self.directory = Path(directory)
        if self.directory.is_file():
            pointer = json.loads(self.directory.read_text())
            if (
                pointer.get("version") != CATALOG_CONTEXT_VERSION
                or not isinstance(pointer.get("directory"), str)
                or Path(pointer["directory"]).name != pointer["directory"]
            ):
                raise ValueError("Invalid catalog context pointer")
            if expected_id is not None and pointer["id"] != expected_id:
                raise ValueError("Catalog context version changed")
            expected_id = pointer["id"]
            self.directory = self.directory.parent / pointer["directory"]
        manifest_path = self.directory / "manifest.json"
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
        if manifest.get("version") != CATALOG_CONTEXT_VERSION:
            raise ValueError("Unsupported catalog context version")
        if expected_id is not None and manifest["id"] != expected_id:
            raise ValueError("Catalog context version changed")
        if set(manifest.get("files", {})) != {"catalog.json", "objects.sqlite"}:
            raise ValueError("Catalog context file inventory mismatch")
        self._guard = FrozenFiles(
            {
                manifest_path: hashlib.sha256(manifest_bytes).hexdigest(),
                **{self.directory / name: digest for name, digest in manifest["files"].items()},
            }
        )
        self.manifest = manifest
        with self._connect() as database:
            self.header = json.loads(
                database.execute("SELECT payload FROM metadata WHERE key='catalog'").fetchone()[0]
            )
            count = database.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
        if self.header["id"] != manifest["id"] or count != manifest["objects"]:
            raise ValueError("Catalog context store identity/count mismatch")

    @contextmanager
    def _connect(self):
        self.check()
        database = sqlite3.connect(
            (self.directory / "objects.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
        try:
            yield database
        finally:
            database.close()
            self.check()

    def check(self):
        """Revoke changed releases using file facts; never silently re-bless a handle."""
        self._guard.check()

    @property
    def id(self):
        return self.manifest["id"]

    def object(self, source, object_id):
        with self._connect() as database:
            rows = database.execute(
                "SELECT payload FROM objects WHERE source=? AND object_id=?", (source, object_id)
            ).fetchall()
        if len(rows) != 1:
            raise KeyError((source, object_id))
        return json.loads(rows[0][0])

    def by_key(self, object_key):
        with self._connect() as database:
            row = database.execute(
                "SELECT payload FROM objects WHERE object_key=?", (object_key,)
            ).fetchone()
        if row is None:
            raise KeyError(object_key)
        return json.loads(row[0])

    def select(self, object_keys):
        """Read requested identities in batches; missing keys are never silently omitted."""
        keys = sorted(set(object_keys))
        result = {}
        with self._connect() as database:
            for start in range(0, len(keys), 400):
                batch = keys[start : start + 400]
                placeholders = ",".join("?" for _ in batch)
                for identifier, payload in database.execute(
                    f"SELECT object_key,payload FROM objects WHERE object_key IN ({placeholders})",
                    batch,
                ):
                    result[identifier] = json.loads(payload)
        if set(result) != set(keys):
            raise KeyError("Original object is absent from frozen catalog context")
        return result

    def page(self, *, source=None, offset=0, limit=50, include_background=True):
        if (
            type(offset) is not int
            or offset < 0
            or type(limit) is not int
            or not 1 <= limit <= 1000
        ):
            raise ValueError("Invalid catalog page")
        where, values = [], []
        if source is not None:
            if source not in MEASUREMENT_SOURCES:
                raise ValueError("Unknown catalog source")
            where.append("source=?")
            values.append(source)
        if not include_background:
            where.append("background=0")
        clause = " WHERE " + " AND ".join(where) if where else ""
        with self._connect() as database:
            total = database.execute("SELECT COUNT(*) FROM objects" + clause, values).fetchone()[0]
            rows = database.execute(
                "SELECT payload FROM objects" + clause + " ORDER BY ordinal LIMIT ? OFFSET ?",
                (*values, limit, offset),
            ).fetchall()
        return dict(
            catalog_id=self.id,
            total=total,
            offset=offset,
            rows=[json.loads(row[0]) for row in rows],
        )
