"""SQLite recovery points and the write boundary shared by workspace commands."""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from grammosaic.platform.database import checked_sidecars, sqlite_sidecars
from grammosaic.platform.handover import pause_writes, publishing, service_lifetime


def check_installation(execute, tables, runtime_root):
    """Only a first workspace may acquire a new installation identity."""
    domain = None
    started = False
    if "privacy_domain" in tables:
        rows = list(execute("SELECT id, journal_started FROM privacy_domain"))
        if len(rows) != 1:
            raise ValueError("Expected one privacy_domain identity. Check a trusted backup.")
        domain, started = rows[0]
        try:
            canonical = str(UUID(str(domain)))
        except ValueError:
            canonical = None
        if not canonical or canonical != domain or started not in (0, 1):
            raise ValueError("Invalid privacy_domain identity. Check a trusted backup.")
    elif any(name.startswith(("workspace_", "privacy_")) for name in tables):
        raise ValueError("Missing privacy_domain identity. Check a trusted backup.")

    if runtime_root is not None:
        from grammosaic.research.privacy import journal_path, read_decisions

        try:
            installation, _ = read_decisions(journal_path(runtime_root))
        except FileNotFoundError:
            if started:
                raise ValueError(
                    "Missing current deletion journal. Check the runtime directory."
                ) from None
        else:
            if installation != domain:
                raise ValueError("Deletion journal belongs to a different installation")


def live_database(path: Path, *, writable=False):
    """Writers and data_version observers need SQLite locking even for a closed database."""
    path = path.resolve(strict=True)
    checked_sidecars(path)
    mode = "rw" if writable else "ro"
    return closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True))


@contextmanager
def read_database(path: Path):
    """Read a closed file without creating WAL files. Never ignore existing WAL commits."""
    path = path.resolve(strict=True)
    uri = path.as_uri() + "?mode=ro"
    # A regular read-only connection can create a WAL and shared memory even on
    # a closed backup. Only use the single file while it stays self-contained.
    before = path.stat()
    single = not checked_sidecars(path)
    if single:
        uri += "&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        yield db
    if single:
        after = path.stat()
        if sqlite_sidecars(path) or not _same_file(before, after):
            raise ValueError("The installation changed during inspection")


def _same_file(before, after):
    return (
        os.path.samestat(before, after)
        and before.st_size == after.st_size
        and before.st_ctime_ns == after.st_ctime_ns
    )


def backup_sqlite(path: Path, backup: Path):
    """Publish a verified, single-file recovery point without replacing an earlier one."""
    # Reset already holds the writer reservation. Using that same connection
    # for sqlite3_backup would wait on its own transaction.
    with TemporaryDirectory(dir=backup.parent) as staging:
        staged = Path(staging) / "database.sqlite3"
        staged.touch(mode=0o600)
        with read_database(path) as source, closing(sqlite3.connect(staged)) as target:
            source.backup(target)
            if target.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                raise RuntimeError("Could not seal the recovery backup")
        with read_database(staged) as check:
            if sqlite_sidecars(staged) or check.execute("PRAGMA integrity_check").fetchone() != (
                "ok",
            ):
                raise RuntimeError("Recovery backup failed integrity check")
        os.link(staged, backup)
        # Persist the directory entry before the source can be cleared.
        fd = os.open(backup.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def require_idle(path, uploads):
    """Check the same store used by the running release just before handover."""
    from grammosaic.research.upload_jobs import preparation_work

    with read_database(path) as db:
        writing, pending = preparation_work(uploads, db.execute)
        row = db.execute(
            """SELECT
               EXISTS(SELECT 1 FROM workspace_tasks
                      WHERE status IN ('queued','running','stopping')),
               EXISTS(SELECT 1 FROM workspace_code_runs
                      WHERE json_extract(payload,'$.status') IN ('queued','running'))"""
        ).fetchone()
    busy = [label for label, active in zip(
        ("assistant", "code"), row, strict=True
    ) if active]
    if writing or pending:
        busy.append("document preparation")
    if busy:
        raise SystemExit("Release deferred: active " + ", ".join(busy))


@contextmanager
def maintenance(root, *, offline=False, database=None, inspect=False):
    """Exclude other maintenance. Only offline operations need to drain the API."""
    with publishing(root, create=not inspect):
        if offline:
            with (
                service_lifetime(root, database=database, offline=True),
                pause_writes(root, timeout=0),
            ):
                yield
        else:
            # Inventory, backup hashes and the ordinary privacy retry must not
            # return 503 to researchers. They use a DB snapshot and per-study locks.
            yield
