"""Recover a published library or an isolated pre-publication catalogue."""

from __future__ import annotations

import argparse
import ctypes
import errno
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from functools import partial
from pathlib import Path

from research_literature.catalog.source_store import SourceStore
from research_literature.commands.recovery_files import RecoveryFiles, resource
from research_literature.commands.recovery_files import copy_file as _copy
from research_literature.commands.verify_knowledge_base import verify as audit_publication
from research_literature.reading.validation import catalog_signature
from research_literature.releases import embedding_path, reading_path, selected

MANIFEST = "recovery-manifest.json"


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n"


def _connect(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True))


def _require_sealed_database(path: Path):
    """A sealed SQLite file must be self-contained before any reader opens it."""
    if not path.is_file():
        raise ValueError(f"Missing SQLite resource: {path}")
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.lexists(str(path) + suffix):
            raise ValueError(f"Unexpected SQLite sidecar: {path}{suffix}")
    # Even a checkpointed file in WAL mode can create sidecars on a read-only open.
    with path.open("rb") as stream:
        header = stream.read(20)
    if not header.startswith(b"SQLite format 3\0"):
        raise ValueError(f"Invalid SQLite resource: {path}")
    if header[18:20] == b"\x02\x02":
        raise ValueError(f"Published database still uses WAL: {path}")


def _publication(files, root):
    """Follow only the pinned publication, including its per-document component manifests."""
    include = partial(files.include, "literature", origin=root)
    pointer = json.loads(include("current.json").read_bytes())
    descriptor = Path(pointer["release"])
    if (
        len(descriptor.parts) != 3
        or descriptor.parts[0] != "releases"
        or descriptor.name != "manifest.json"
    ):
        raise ValueError("Unsafe knowledge-base release descriptor")
    include(pointer["release"], checksum=pointer["sha256"])
    folder, release = selected(files.library)
    directory = folder.relative_to(files.library)
    catalogue = directory / "catalog.sqlite"
    _require_sealed_database(resource(root, catalogue))
    include(catalogue)
    for item in release["readings"]:
        reading = reading_path(item)
        path = include(reading / "manifest.json", checksum=item["reading_id"])
        assets = json.loads(path.read_bytes())["files"]
        for relative, digest in assets.items():
            if relative not in {"content.sqlite", "document.json"} and not relative.startswith(
                "assets/"
            ):
                raise ValueError(f"Unsupported reading asset: {relative}")
            include(f"{reading}/{relative}", checksum=digest)
        if not {"content.sqlite", "document.json"} <= assets.keys():
            raise ValueError(f"Incomplete reading: {reading}")
        _require_sealed_database(resource(root, reading / "content.sqlite"))
        vectors = embedding_path(release["search"]["profile"], item)
        path = include(vectors / "manifest.json", checksum=item["embedding_id"])
        include(vectors / "vectors.npy", checksum=json.loads(path.read_bytes())["vectors_sha256"])
    if search := release.get("search"):
        _require_sealed_database(resource(root, directory / "search.sqlite"))
        include(directory / "search.sqlite", checksum=search["database_sha256"])
        include(directory / "vectors.npy", checksum=search["vectors_sha256"])
    return files.library / catalogue


def _workspace(files, root):
    """Keep the separate workspace backup, including unsealed parse and chunk outputs."""
    if files.creating:
        source = resource(root, "catalog.sqlite")
        target = files.library / "catalog.sqlite"
        # Opening even a read-only SQLite connection may create WAL/SHM in the source.
        # Let SQLite recover committed frames on an independent, stable pair of copies.
        if os.path.lexists(str(source) + "-shm") and not Path(str(source) + "-wal").is_file():
            raise ValueError("Catalogue shared memory has no matching SQLite WAL")
        before = catalog_signature(source)
        if os.path.lexists(str(source) + "-journal"):
            raise ValueError("Catalogue transaction in progress")
        _copy(source, target)
        if before[1]:
            _copy(resource(root, "catalog.sqlite-wal"), files.library / "catalog.sqlite-wal")
        if before != catalog_signature(source) or os.path.lexists(str(source) + "-journal"):
            raise ValueError("Catalogue changed during snapshot")
        with closing(sqlite3.connect(target)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
        catalogue = files.include("literature", "catalog.sqlite")
    else:
        _require_sealed_database(resource(root, "catalog.sqlite"))
        catalogue = files.include("literature", "catalog.sqlite", root)
    for directory in ("parsed", "chunks"):
        for path in resource(root, directory).rglob("*"):
            if not path.is_dir() or path.is_symlink():
                files.include("literature", path.relative_to(root), root)
    return catalogue


def _catalogue(files, root, catalogue):
    """The catalogue owns the complete set of originals, even those without readings."""
    originals = {}
    counts = {"documents": 0, "parsed_links": 0}
    with _connect(catalogue) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Catalogue integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Catalogue foreign key check failed")
        for digest, source, parsed in db.execute(
            "SELECT sha256,source_path,parsed_path FROM documents"
        ):
            if not source.startswith("documents/"):
                raise ValueError("Original document outside documents directory")
            files.include("literature", source, root, checksum=digest)
            originals[source] = digest
            counts["documents"] += 1
            if parsed:
                if not parsed.startswith("parsed/"):
                    raise ValueError(f"Unsafe parsed bundle: {parsed}")
                files.include("literature", parsed, root)
                counts["parsed_links"] += 1
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='representations'").fetchone():
            for (path,) in db.execute("SELECT path FROM representations"):
                if not path.startswith("parsed/"):
                    raise ValueError(f"Unsafe representation: {path}")
                files.include("literature", path, root)
    return counts, originals


def _references(files, catalogue, originals, base, docs):
    exported = None
    if base == "literature":
        with _connect(catalogue) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='aliases'").fetchone():
                raise ValueError("Schema 3 requires --docs-catalog for its portable references")
        exported = SourceStore(files.library).export_references()
        if docs is None:
            (files.package / "docs").mkdir()
            (files.package / "docs/catalog.json").write_text(_encoded(exported))
    if docs is not None and files.creating:
        _copy(docs, files.package / "docs/catalog.json")
    path = files.include("docs", "catalog.json", None if files.creating else docs.parent)
    document = json.loads(path.read_bytes())
    if exported is not None and document != exported:
        raise ValueError("Portable references do not match the catalogue")
    for record in document["records"]:
        for entry in record.get("files", []):
            relative = entry["path"]
            if base == "docs":
                if not relative.startswith("papers/"):
                    raise ValueError("Portable docs references must be local papers")
                files.include("docs", relative, docs.parent, checksum=entry["sha256"])
            elif relative not in originals or originals[relative] != entry["sha256"]:
                raise ValueError(f"Citation file identity mismatch: {relative}")


def _collect(files, root, published, base, docs):
    catalogue = _publication(files, root) if published else _workspace(files, root)
    counts, originals = _catalogue(files, root, catalogue)
    _references(files, catalogue, originals, base, docs)
    if published:
        # Reuse the complete publication audit, including shard, row-order and FTS checks.
        audit_publication(files.library, digest=files.digest)
    entries = files.finish()
    pointer = resource(root, "current.json")
    if pointer.exists() != published or (
        published
        and root != files.library
        and pointer.read_bytes() != (files.library / "current.json").read_bytes()
    ):
        raise ValueError("Selected knowledge-base pointer changed during recovery")
    return counts, entries


def _publish(stage, output):
    # Recheck immediately before publication; do not replace a concurrently created target.
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    # Linux RENAME_NOREPLACE closes the check/rename race without replacing any target.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(stage), -100, os.fsencode(output), 1):
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise FileExistsError(output)
        raise OSError(error, os.strerror(error), str(output))


def _fresh_directory(source, target):
    target = Path(target).absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    if target.resolve().is_relative_to(source):
        raise ValueError("Recovery target must be outside its source")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def snapshot(root: Path, output: Path, docs_catalog: Path | None = None):
    """Freeze exactly the selected library or an isolated production workspace."""
    root = Path(root).resolve()
    output = _fresh_directory(root, output)
    published = os.path.lexists(root / "current.json")
    base = "docs" if docs_catalog is not None else "literature"
    docs = Path(docs_catalog).absolute() if docs_catalog is not None else None
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".recovery-") as temporary:
        stage = Path(temporary).resolve() / "package"
        counts, files = _collect(RecoveryFiles(stage), root, published, base, docs)
        manifest = {
            "format": 3 if published else 1,
            "scope": (
                "catalogue, originals, readings, selected vectors/search, portable references"
                if published
                else "catalogue, originals, parsed bytes, optional chunks, portable references"
            ),
            "excluded": ["models", "accounts", "code"]
            if published
            else ["vectors", "search indexes", "models", "accounts", "code"],
            "docs_file_base": base,
            "counts": counts,
            "files": files,
        }
        (stage / MANIFEST).write_text(_encoded(manifest))
        _publish(stage, output)
    return manifest


def _check(package, stage):
    raw = resource(package, MANIFEST).read_bytes()
    manifest = json.loads(raw)
    base = manifest.get("docs_file_base")
    if manifest.get("format") not in {1, 3} or base not in {"docs", "literature"}:
        raise ValueError("Unsupported recovery manifest")
    source = resource(package, "literature")
    published = manifest["format"] == 3
    if published != os.path.lexists(source / "current.json"):
        raise ValueError("Recovery format does not match the publication pointer")
    files = RecoveryFiles(stage, manifest)
    counts, entries = _collect(
        files, source, published, base, resource(package, "docs/catalog.json")
    )
    if counts != manifest["counts"]:
        raise ValueError("Recovery catalogue counts mismatch")
    if stage != package:
        (stage / MANIFEST).write_bytes(raw)
    return {"passed": True, "counts": counts, "files": len(entries)}


def verify(package: Path):
    package = Path(package).resolve()
    return _check(package, package)


def restore(package: Path, target: Path):
    """Validate the actual restored bytes and search tables before exposing a new directory."""
    package = Path(package).resolve()
    target = _fresh_directory(package, target)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".restore-") as temporary:
        stage = Path(temporary).resolve() / "package"
        result = _check(package, stage)
        _publish(stage, target)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("snapshot")
    create.add_argument("root", type=Path)
    create.add_argument("output", type=Path)
    create.add_argument("--docs-catalog", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("package", type=Path)
    recover = commands.add_parser("restore")
    recover.add_argument("package", type=Path)
    recover.add_argument("target", type=Path)
    arguments = parser.parse_args()
    if arguments.action == "snapshot":
        result = snapshot(arguments.root, arguments.output, arguments.docs_catalog)
        print(_encoded({"files": len(result["files"]), "counts": result["counts"]}), end="")
    elif arguments.action == "verify":
        print(_encoded(verify(arguments.package)), end="")
    else:
        print(_encoded(restore(arguments.package, arguments.target)), end="")
