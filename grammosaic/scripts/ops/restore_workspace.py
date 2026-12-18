"""Restore into a new destination. Require current deletions before reading any study files."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select, text

from grammosaic.app.storage import TABLES, PrivacyDomain
from grammosaic.platform.database import Database
from grammosaic.research.privacy import (
    apply_decisions,
    journal_path,
    read_decisions,
    write_decisions,
)


def _open_readonly(path):
    return closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True))


def _current_decisions(authority):
    """Use a stopped installation or an explicitly supplied, independently retained journal."""
    if authority is None:
        raise ValueError("A workspace restore requires current deletion decisions")
    if authority.is_file():
        return read_decisions(authority)
    with _open_readonly(authority / "state/accounts.sqlite3") as current:
        domain, started = current.execute(
            "SELECT id, journal_started FROM privacy_domain"
        ).fetchone()
        saved = dict(current.execute("SELECT research_id, deleted_at FROM privacy_deletions"))
    path = journal_path(authority)
    if started or path.exists():
        identity, decisions = read_decisions(path)
        if identity != domain:
            raise ValueError("Deletion journal belongs to a different installation")
        saved.update(decisions)
    return domain, saved


def _apply(database_file, authority):
    domain, decisions = _current_decisions(authority)
    db = Database("sqlite+pysqlite:///" + database_file.as_uri() + "?mode=rw&uri=true")
    try:
        with db.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            merged = apply_decisions(session, domain, decisions)
            # Opening a recovered database as a service requires its current journal.
            session.scalars(select(PrivacyDomain)).one().journal_started = True
            session.commit()
    finally:
        db.dispose()
    # The older snapshot can have private content in released pages, too.
    with closing(sqlite3.connect(database_file)) as conn:
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Recovery source contains broken database references")
    return domain, merged


def _stage_database(backup, destination, authority, *, require_workspace):
    with _open_readonly(backup) as source:
        if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Recovery source failed SQLite integrity check")
        tables = {
            row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        workspace = any(name.startswith("workspace_") for name in tables)
        if require_workspace or workspace:
            required = {"users", "sessions", *(table.name for table in TABLES)}
            if missing := required - tables:
                raise ValueError(
                    f"Incomplete workspace database. Missing tables: {sorted(missing)}"
                )
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        destination.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(destination)) as db:
            source.backup(db)
    if workspace:
        return _apply(destination, authority)


def restore(backup: Path, target: Path, *, current=None):
    """Recover a database for inspection. No unfiltered database appears at the target."""
    target = target.absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("Choose a new destination; existing records are never overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as staging:
        staged = Path(staging) / "database.sqlite3"
        _stage_database(backup, staged, current, require_workspace=False)
        os.link(staged, target)


def _copy_assets(source, root):
    """Only registered owners select directories. Never traverse redirected subtrees."""

    def copy(*parts):
        if any(not name or name in {".", ".."} or Path(name).name != name for name in parts):
            raise ValueError("Invalid recovery path")
        path = source.joinpath(*parts)
        if path.resolve() != path or path.is_symlink():
            raise ValueError("Missing or external recovery file")
        if not path.exists():
            return  # Verification below distinguishes empty/failed jobs from missing originals.
        target = root.joinpath(*parts)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_dir():
            shutil.copytree(path, target, symlinks=True)
            if any(p.is_symlink() for p in target.rglob("*")):
                raise ValueError("Missing or external recovery file")
        elif path.is_file():
            shutil.copyfile(path, target)
        else:
            raise ValueError("Unsupported recovery file")

    def verify(path, item):
        if not path.resolve().is_relative_to(root) or not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or external recovery file: {path.relative_to(root)}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                raise ValueError(f"Recovery file differs from its record: {path.relative_to(root)}")

    def registered(base, folder, item):
        parts = (*base, *Path(folder).parts, *Path(item["name"]).parts)
        copy(*parts)
        verify(root.joinpath(*parts), item)

    with _open_readonly(root / "state/accounts.sqlite3") as db:
        for rid, uploads in db.execute("SELECT id, payload -> '$.files' FROM workspace_researches"):
            for item in json.loads(uploads or "[]"):
                copy("uploads", rid, item["id"])
                verify(root / "uploads" / rid / item["id"] / "original", item)
        environments = set()
        for rid, run, inputs, outputs, environment, pending in db.execute(
            "SELECT r.research_id, r.id, r.payload -> '$.resolved_files', "
            "r.payload -> '$.artifacts', "
            "r.payload -> '$.environment', e.payload -> '$.outputs' FROM workspace_code_runs r "
            "LEFT JOIN workspace_code_exits e ON e.run_id = r.id"
        ):
            base = ("code-runs", rid, run)
            for entry in (
                "script",
                "scripts",
                "input.json",
                "files.json",
                "invocation.json",
                "environment.json",
                "stdout.txt",
                "stderr.txt",
            ):
                copy(*base, entry)
            directory = root.joinpath(*base)

            for item in json.loads(inputs or "[]"):
                registered(base, "files", item)
            for item in json.loads(outputs or "[]"):
                folder = "views" if item.get("origin") == "authored_view" else "work/outputs"
                registered(base, folder, item)
            # A confirmed exit may precede publication in this snapshot. Its exact
            # products are recoverable, arbitrary scratch files and symlinks are not.
            proof = json.loads(pending or "null") or {}
            for name, digest in proof.get("files", {}).items():
                registered(base, "work/outputs", {"name": name, "sha256": digest})
            for stream, digest in proof.get("streams", {}).items():
                verify(directory / (stream + ".txt"), {"sha256": digest})
            manifest = json.loads(environment or "null") or {}
            if key := manifest.get("runtime_sha256"):
                environments.add(key)
            if key := manifest.get("invocation_sha256"):
                verify(directory / "invocation.json", {"sha256": key})
        for key in environments:
            copy("code-runs", "environments", key + ".json")
            verify(root / "code-runs/environments" / (key + ".json"), {"sha256": key})


def restore_runtime(source: Path, target: Path, *, current):
    """Recover a stopped snapshot using decisions from the present installation."""
    source, target = source.resolve(strict=True), target.absolute()
    if target.exists() or target.is_symlink() or target.resolve().is_relative_to(source):
        raise ValueError("Select a new runtime directory outside the snapshot")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent.resolve()) as staging:
        root = Path(staging) / "runtime"
        root.mkdir(mode=0o700)
        domain, decisions = _stage_database(
            source / "state/accounts.sqlite3",
            root / "state/accounts.sqlite3",
            current,
            require_workspace=True,
        )
        write_decisions(journal_path(root), domain, decisions)
        _copy_assets(source, root)
        root.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument(
        "--runtime", action="store_true", help="restore a stopped snapshot to a new directory"
    )
    parser.add_argument(
        "--current",
        type=Path,
        required=True,
        help="stopped current runtime or latest independent privacy/deletions.json",
    )
    args = parser.parse_args()
    recover = restore_runtime if args.runtime else restore
    recover(args.backup, args.target, current=args.current)
    print(f"Restored to {args.target}")
