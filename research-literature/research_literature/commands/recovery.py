"""Isolated resource recovery packages for the selected literature foundation.

Version-2 packages include the selected vectors and search index, but never model weights,
accounts or code. Legacy version-1 packages remain verifiable and restorable.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from research_literature.catalog.source_store import SourceStore
from research_literature.search.knowledge_base import selected_release

MANIFEST = "recovery-manifest.json"


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n"


def _path(root, relative):
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Unsafe resource path: {relative}")
    path = root / relative
    for component in [path, *path.parents]:
        if component == root.parent:
            break
        if component.is_symlink():
            raise ValueError(f"Symlink resource: {relative}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Resource path leaves root: {relative}")
    return path


def _allowed(relative, version):
    shared = relative in {"literature/catalog.sqlite", "docs/catalog.json"} or relative.startswith(
        ("literature/documents/", "literature/parsed/", "literature/chunks/", "docs/papers/")
    )
    selected = version == 2 and (
        relative == "literature/current.json"
        or relative.startswith(
            ("literature/embeddings/", "literature/search/", "literature/releases/")
        )
    )
    return shared or selected


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _copy(source, target):
    """Independent bytes, using copy-on-write reflinks when the filesystem supports them."""
    target.parent.mkdir(parents=True, exist_ok=True)
    before = source.stat()
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"Not a regular resource: {source}")
    try:
        import fcntl

        with source.open("rb") as src, target.open("xb") as dst:
            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())  # Linux FICLONE
    except (ImportError, OSError):
        shutil.copyfile(source, target)
    after = source.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
        after.st_size,
        after.st_mtime_ns,
        after.st_ctime_ns,
    ):
        raise ValueError(f"Resource changed during snapshot: {source}")


def _connect(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def _check_catalog(root, expected=None):
    """Validate the frozen catalogue and its local original/representation file links."""
    with _connect(root / "catalog.sqlite") as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Catalogue integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Catalogue foreign key check failed")
        counts = {"documents": 0, "parsed_links": 0}
        for digest, source, parsed in db.execute(
            "SELECT sha256,source_path,parsed_path FROM documents"
        ):
            if not source.startswith("documents/"):
                raise ValueError("Original document outside documents directory")
            if expected is not None and "literature/" + source not in expected:
                raise ValueError(f"Original document missing from manifest: {source}")
            if _digest(_path(root, source)) != digest:
                raise ValueError(f"Original document identity mismatch: {source}")
            counts["documents"] += 1
            if parsed:
                if expected is not None and "literature/" + parsed not in expected:
                    raise ValueError(f"Parsed bundle missing from manifest: {parsed}")
                if not parsed.startswith("parsed/") or not _path(root, parsed).is_file():
                    raise ValueError(f"Missing or unsafe parsed bundle: {parsed}")
                counts["parsed_links"] += 1
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='representations'").fetchone():
            for (path,) in db.execute("SELECT path FROM representations"):
                if expected is not None and "literature/" + path not in expected:
                    raise ValueError(f"Representation missing from manifest: {path}")
                if not path.startswith("parsed/") or not _path(root, path).is_file():
                    raise ValueError(f"Missing or unsafe representation: {path}")
        return counts


def _export(catalog):
    with _connect(catalog) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='aliases'").fetchone():
            raise ValueError("Schema 3 requires --docs-catalog for its portable references")
    return SourceStore(catalog.parent).export_references()


def _references(package, document, base, expected=None):
    for record in document["records"]:
        for file in record.get("files", []):
            relative = file["path"]
            if base == "docs" and not relative.startswith("papers/"):
                raise ValueError("Portable docs references must be local papers")
            if base == "literature" and not relative.startswith("documents/"):
                raise ValueError("Catalogue references must be local documents")
            if expected is not None and base + "/" + relative not in expected:
                raise ValueError(f"Citation file missing from manifest: {relative}")
            path = _path(package, base + "/" + relative)
            if _digest(path) != file["sha256"]:
                raise ValueError(f"Citation file identity mismatch: {relative}")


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


def snapshot(root: Path, output: Path, docs_catalog: Path | None = None):
    """Back up SQLite consistently and preserve originals/parsed bytes without extraction."""
    root, output = Path(root).resolve(), Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    if output.resolve().is_relative_to(root):
        raise ValueError("Snapshot target must be outside its source resource")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".recovery-") as temporary:
        stage = Path(temporary) / "package"
        (stage / "literature").mkdir(parents=True)
        with (
            _connect(root / "catalog.sqlite") as src,
            closing(sqlite3.connect(stage / "literature/catalog.sqlite")) as dst,
        ):
            src.backup(dst)
            # Make the portable backup self-contained, independent of WAL sidecars.
            dst.execute("PRAGMA journal_mode=DELETE")
        selected = (root / "current.json").is_file()
        if selected:
            selected_release(root)
        directories = ("documents", "parsed", "chunks") + (
            ("embeddings", "search", "releases") if selected else ()
        )
        for directory in directories:
            source = _path(root, directory)
            if source.exists():
                for path in sorted(source.rglob("*")):
                    relative = path.relative_to(root).as_posix()
                    checked = _path(root, relative)
                    if checked.is_file():
                        _copy(checked, stage / "literature" / relative)
                    elif not checked.is_dir():
                        raise ValueError(f"Not a regular resource: {relative}")
        if selected:
            _copy(root / "current.json", stage / "literature/current.json")
        counts = _check_catalog(stage / "literature")
        if docs_catalog is None:
            document, base = _export(stage / "literature/catalog.sqlite"), "literature"
        else:
            docs_catalog = Path(docs_catalog).resolve()
            document, base = json.loads(docs_catalog.read_text()), "docs"
            for record in document["records"]:
                for file in record.get("files", []):
                    relative = file["path"]
                    if not relative.startswith("papers/"):
                        raise ValueError("Portable docs references must be local papers")
                    _copy(_path(docs_catalog.parent, relative), _path(stage, "docs/" + relative))
        (stage / "docs").mkdir(exist_ok=True)
        (stage / "docs/catalog.json").write_text(_encoded(document))
        _references(stage, document, base)
        files = []
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                files.append(
                    {
                        "path": path.relative_to(stage).as_posix(),
                        "bytes": path.stat().st_size,
                        "sha256": _digest(path),
                    }
                )
        manifest = {
            "format": 2 if selected else 1,
            "scope": (
                "catalogue, originals, parsed/chunks, selected vectors/search, portable references"
                if selected
                else "catalogue, originals, parsed bytes, optional chunks, portable references"
            ),
            "excluded": ["models", "accounts", "code"]
            if selected
            else ["vectors", "search indexes", "models", "accounts", "code"],
            "docs_file_base": base,
            "counts": counts,
            "files": files,
        }
        (stage / MANIFEST).write_text(_encoded(manifest))
        verify(stage)
        _publish(stage, output)
    return manifest


def verify(package: Path):
    package = Path(package).resolve()
    manifest = json.loads(_path(package, MANIFEST).read_text())
    if manifest.get("format") not in {1, 2} or manifest.get("docs_file_base") not in {
        "docs",
        "literature",
    }:
        raise ValueError("Unsupported recovery manifest")
    expected = set()
    for file in manifest["files"]:
        relative = file["path"]
        if not _allowed(relative, manifest["format"]) or relative in expected:
            raise ValueError(f"Unsupported or duplicate recovery asset: {relative}")
        expected.add(relative)
        path = _path(package, relative)
        if path.stat().st_size != file["bytes"] or _digest(path) != file["sha256"]:
            raise ValueError(f"Recovery checksum mismatch: {relative}")
    if not {"literature/catalog.sqlite", "docs/catalog.json"} <= expected:
        raise ValueError("Recovery package lacks catalogue or portable references")
    counts = _check_catalog(package / "literature", expected)
    document = json.loads(_path(package, "docs/catalog.json").read_text())
    _references(package, document, manifest["docs_file_base"], expected)
    if manifest["docs_file_base"] == "literature" and document != _export(
        package / "literature/catalog.sqlite"
    ):
        raise ValueError("Portable references do not match the catalogue")
    if counts != manifest["counts"]:
        raise ValueError("Recovery catalogue counts mismatch")
    if manifest["format"] == 2:
        if "literature/current.json" not in expected:
            raise ValueError("Selected knowledge-base pointer missing from recovery package")
        selected_release(package / "literature")
    return {"passed": True, "counts": counts, "files": len(expected)}


def restore(package: Path, target: Path):
    """Restore only an isolated complete matching package, never overwrite installations."""
    package, target = Path(package).resolve(), Path(target).absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    verify(package)
    manifest = json.loads((package / MANIFEST).read_text())
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".restore-") as temporary:
        stage = Path(temporary) / "package"
        stage.mkdir()
        for file in manifest["files"]:
            _copy(_path(package, file["path"]), _path(stage, file["path"]))
        _copy(package / MANIFEST, stage / MANIFEST)
        result = verify(stage)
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
