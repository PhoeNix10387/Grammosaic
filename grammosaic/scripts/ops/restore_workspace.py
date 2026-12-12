"""Restore a SQLite database or the research files of a stopped runtime into a new location."""

import argparse
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


def restore(backup: Path, target: Path):
    if target.exists():
        raise FileExistsError("Choose a new destination; existing records are never overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(backup.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Recovery source failed SQLite integrity check")
        # Exclusive creation prevents accidentally replacing a concurrently created destination.
        target.touch(exist_ok=False)
        try:
            with closing(sqlite3.connect(target)) as destination:
                source.backup(destination)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def _verify_runtime(root: Path):
    """Check registered private files in the staged copy before making it visible."""
    from grammosaic.app.storage import TABLES

    root = root.resolve()

    def verify_file(path, item):
        if not path.resolve().is_relative_to(root) or not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or external recovery file: {path.relative_to(root)}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                raise ValueError(f"Recovery file differs from its record: {path.relative_to(root)}")

    uri = (root / "state/accounts.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"users", "sessions", *(table.name for table in TABLES)}
        if not tables:
            raise ValueError("The workspace database is empty")
        if missing := required - tables:
            raise ValueError(f"Incomplete workspace database. Missing tables: {sorted(missing)}")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Recovery source contains broken database references")
        for rid, uploads in db.execute("SELECT id, payload -> '$.files' FROM workspace_researches"):
            for item in json.loads(uploads or "[]"):
                verify_file(root / "uploads" / rid / item["id"] / "original", item)
        for run, inputs, outputs in db.execute(
            "SELECT id, payload -> '$.resolved_files', payload -> '$.artifacts' FROM workspace_code_runs"
        ):
            directory = root / "code-runs" / run
            for item in json.loads(inputs or "[]"):
                verify_file(directory / "files" / item["name"], item)
            for item in json.loads(outputs or "[]"):
                folder = "views" if item.get("origin") == "authored_view" else "work/outputs"
                verify_file(directory / folder / item["name"], item)
        for table, keys in (
            ("workspace_preparations", ("ordinary", "catalog")),
            ("workspace_relationship_jobs",
             ("directory", "inclusion_input_directory", "inclusion_result_directory")),
        ):
            for identity, raw in db.execute(f"SELECT id, binding FROM {table}"):
                binding = json.loads(raw)
                for key in keys:
                    if relative := binding.get(key):
                        directory = (root / relative).resolve()
                        if not directory.is_relative_to(root) or not directory.is_dir():
                            raise ValueError(
                                f"Missing or external recovery directory: {table}/{identity}/{key}"
                            )


def restore_runtime(source: Path, target: Path):
    """Restore research records and owned files from one stopped runtime snapshot."""
    source, target = source.resolve(strict=True), target.absolute()
    if target.exists() or target.is_symlink() or target.resolve().is_relative_to(source):
        raise ValueError("Select a new runtime directory outside the snapshot")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as staging:
        root = Path(staging) / "runtime"
        root.mkdir(mode=0o700)
        restore(source / "state/accounts.sqlite3", root / "state/accounts.sqlite3")
        for name in ("uploads", "code-runs", "relationships", "preparations"):
            if (source / name).is_dir():
                shutil.copytree(source / name, root / name, symlinks=True)
        _verify_runtime(root)
        root.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--runtime", action="store_true", help="restore a stopped runtime snapshot to a new directory")
    args = parser.parse_args()
    if args.runtime:
        restore_runtime(args.backup, args.target)
    else:
        restore(args.backup, args.target)
    print(f"Restored to {args.target}")
