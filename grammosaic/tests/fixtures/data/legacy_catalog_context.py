"""Write minimal retained catalog fixtures; no public source reconstruction."""

import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path

from grammosaic.data.samples.catalog_context import CATALOG_CONTEXT_VERSION, catalog_coverage
from grammosaic.data.samples.readable_utils import key


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_catalog_context(result):
    if result.get("version") != CATALOG_CONTEXT_VERSION:
        raise ValueError("Unsupported catalog context version")
    if result.get("id") != key(
        CATALOG_CONTEXT_VERSION, {k: v for k, v in result.items() if k != "id"}
    ):
        raise ValueError("Catalog context content identity mismatch")
    rows = result["objects"]
    if len({row["object_key"] for row in rows}) != len(rows):
        raise ValueError("Repeated original catalog object")
    if len({(r["source"], r["table"], r["object_id"]) for r in rows}) != len(rows):
        raise ValueError("Repeated native catalog identity")
    if result["coverage"] != catalog_coverage(rows):
        raise ValueError("Catalog coverage differs from saved objects")
    exact = result["references"]["exact_edge_leaves"]
    for row in rows:
        point, area, phylogeny = row["analysis_point"], row["area"], row["phylogeny"]
        if area["state"] == "assigned" and point["state"] != "valid":
            raise ValueError("Assigned Area without an adopted point")
        if phylogeny.get("donor_tip_id") is not None:
            if exact.get(phylogeny["donor_glottocode"]) != phylogeny["donor_tip_id"]:
                raise ValueError("Phylogenetic reference is not an original actual leaf")
            if phylogeny["reference_id"] != "edge:" + phylogeny["donor_tip_id"]:
                raise ValueError("Phylogenetic reference identity differs from donor")


def write_catalog_context(result, directory: Path):
    """Atomic new artifact, including a read-only indexed object store; no overwrites."""
    validate_catalog_context(result)
    if directory.exists():
        raise FileExistsError(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=".catalog-context-") as temporary:
        stage = Path(temporary) / "catalog"
        stage.mkdir()
        (stage / "catalog.json").write_text(_encoded(result) + "\n", encoding="utf-8")
        header = {k: v for k, v in result.items() if k != "objects"}
        with sqlite3.connect(stage / "objects.sqlite") as database:
            database.executescript(
                "CREATE TABLE metadata(key TEXT PRIMARY KEY, payload TEXT NOT NULL);"
                "CREATE TABLE objects(ordinal INTEGER PRIMARY KEY, object_key TEXT UNIQUE NOT NULL,"
                "source TEXT NOT NULL, source_table TEXT NOT NULL, object_id TEXT NOT NULL,"
                "background INTEGER NOT NULL, payload TEXT NOT NULL,"
                "UNIQUE(source,source_table,object_id));"
                "CREATE INDEX source_objects ON objects(source,ordinal);"
            )
            database.execute("INSERT INTO metadata VALUES ('catalog',?)", (_encoded(header),))
            database.executemany(
                "INSERT INTO objects VALUES (?,?,?,?,?,?,?)",
                (
                    (
                        i,
                        row["object_key"],
                        row["source"],
                        row["table"],
                        row["object_id"],
                        int(row["catalog_background"]),
                        _encoded(row),
                    )
                    for i, row in enumerate(result["objects"])
                ),
            )
        manifest = dict(
            version=CATALOG_CONTEXT_VERSION,
            id=result["id"],
            objects=len(result["objects"]),
            files={name: _digest(stage / name) for name in ("catalog.json", "objects.sqlite")},
        )
        (stage / "manifest.json").write_text(_encoded(manifest) + "\n", encoding="utf-8")
        stage.rename(directory)
    return manifest
