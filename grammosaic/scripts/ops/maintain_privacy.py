"""Inspect private cleanup and expired, installation-owned snapshots. Dry run by default."""

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Database, sqlite_file, sqlite_sidecars
from grammosaic.research.privacy import before_recovery, journal_path, read_decisions
from grammosaic.research.private_files import remaining_areas
from scripts.ops.workspace_maintenance import maintenance, read_database

RETENTION_DAYS = 30
STAMP = r"\d{8}T\d{12}"


def expired_backups(root, installation, *, blocked, now=None):
    """Restrict expiry to known, closed application backups. Manual archives are out of scope."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=RETENTION_DAYS)
    backups = root / "backups"
    releases = root / "releases"
    candidates = []
    if backups.is_dir() and not backups.is_symlink():
        for path in backups.iterdir():
            if match := re.fullmatch(
                rf"before-(?:workspace|research-reset)-({STAMP})\.sqlite3", path.name
            ):
                candidates.append((path, match[1], False))
    if releases.is_dir() and not releases.is_symlink():
        for release in releases.iterdir():
            if re.fullmatch(STAMP, release.name) and not release.is_symlink():
                candidates.append((release / "accounts-before.sqlite3", release.name, True))
    for path, stamp, published in candidates:
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            continue
        try:
            created = datetime.strptime(stamp, "%Y%m%dT%H%M%S%f").replace(tzinfo=UTC)
            if max(created.timestamp(), path.stat().st_mtime) > cutoff.timestamp():
                continue
            if extra := sqlite_sidecars(path):
                blocked.append({"path": str(path.relative_to(root)), "sidecars": extra})
                continue
            with read_database(path) as db:
                if db.execute("SELECT id FROM privacy_domain").fetchall() != [(installation,)]:
                    continue
            if published:
                manifest = path.with_name("manifest.json")
                if manifest.is_symlink():
                    continue
                content = json.loads(manifest.read_bytes())
                with path.open("rb") as handle:
                    digest = hashlib.file_digest(handle, "sha256").hexdigest()
                if content["release"] != stamp or content["files"][path.name] != digest:
                    continue
        except (KeyError, TypeError, ValueError, sqlite3.Error, OSError):
            continue
        yield path


def pending_cleanup(root, installation, pending):
    """Only report a study identity and broad categories that still need checking."""
    if not pending:
        return []
    try:
        domain, recorded = read_decisions(journal_path(root))
        if domain != installation:
            recorded = {}
    except (KeyError, TypeError, ValueError, OSError):
        recorded = {}
    details = []
    for rid in pending:
        areas = remaining_areas(root, rid)
        if rid not in recorded:
            areas.append("journal")
        details.append({"research_id": rid, "areas": areas or ["verification"]})
    return details


def maintain(config, *, retry=False, expire=False):
    root = config.runtime_root.resolve()
    path = sqlite_file(config.database_url, writable=retry).path
    if not path.is_file():
        raise FileNotFoundError(path)
    with maintenance(root, inspect=not (retry or expire)):
        return _maintain(root, path, retry=retry, expire=expire)


def _maintain(root, path, *, retry, expire):
    if retry:
        database = Database("sqlite+pysqlite:///" + path.as_uri() + "?mode=rw&uri=true")
        try:
            before_recovery(database, root)
        finally:
            database.dispose()
    with read_database(path) as db:
        db.execute("BEGIN")
        [(installation,)] = db.execute("SELECT id FROM privacy_domain")
        (revoked,) = db.execute("SELECT count(*) FROM privacy_deletions").fetchone()
        pending = [rid for rid, in db.execute(
            "SELECT research_id FROM privacy_deletions WHERE pending ORDER BY research_id"
        )]
        (withdrawals,) = db.execute(
            "SELECT count(*) FROM privacy_knowledge_withdrawals WHERE pending"
        ).fetchone()
        # The cleaner removes a study's private CLI directories once for all its uses.
        borrowers, uses = db.execute(
            "SELECT count(DISTINCT research_id), count(*) "
            "FROM workspace_knowledge_uses WHERE pending"
        ).fetchone()
    expired = []
    blocked = []
    for backup in expired_backups(root, installation, blocked=blocked):
        if backup.samefile(path):
            continue
        if extra := sqlite_sidecars(backup):
            blocked.append({"path": str(backup.relative_to(root)), "sidecars": extra})
            continue
        expired.append(str(backup.relative_to(root)))
        if expire:
            backup.unlink()
    return {
        "revoked": revoked,
        "completed": revoked - len(pending),
        "pending": len(pending),
        "pending_cleanup": pending_cleanup(root, installation, pending),
        "pending_knowledge_withdrawals": withdrawals,
        "pending_borrowing_studies": borrowers,
        "pending_knowledge_uses": uses,
        "pending_total": len(pending) + withdrawals + borrowers,
        "retention_days": RETENTION_DAYS,
        "blocked_backups": sorted(blocked, key=lambda item: item["path"]),
        "removed" if expire else "eligible": sorted(expired),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument(
        "--retry", action="store_true", help="Reconcile deletion records and retry cleanup"
    )
    parser.add_argument("--expire", action="store_true", help="Remove eligible database backups")
    args = parser.parse_args()
    report = maintain(
        ResourceConfig(runtime_root=args.runtime_root), retry=args.retry, expire=args.expire
    )
    print(json.dumps(report, indent=2))
    if report["pending_total"]:
        raise SystemExit(1)
