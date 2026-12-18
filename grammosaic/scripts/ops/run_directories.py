"""One-time placement of registered run directories during a stopped handover."""

import re
import sqlite3
from contextlib import closing
from uuid import UUID

from grammosaic.research.private_files import private_directory


def _restore(source, target):
    if target.is_dir() and not target.is_symlink() and not source.exists():
        target.rename(source)


def group_registered_runs(root, database, undo):
    """Move only verifiable database-owned directories. Never infer an owner from files."""
    base = root.resolve() / "code-runs"
    if base.is_symlink():
        raise ValueError("Code storage must not be redirected")
    if not base.exists():
        return 0
    flat = {entry.name for entry in base.iterdir() if re.fullmatch("[0-9a-f]{32}", entry.name)}
    if not flat:
        return 0
    moves = []
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for run, study, owner, recorded_run, recorded_study in db.execute(
            """SELECT c.id, c.research_id, s.id, c.payload ->> '$.id', c.payload ->> '$.research_id'
               FROM workspace_code_runs c LEFT JOIN workspace_researches s ON s.id=c.research_id"""
        ):
            if run not in flat:
                continue
            if (owner != study or recorded_run != run or recorded_study != study
                    or str(UUID(study)) != study):
                raise ValueError("Unconfirmed research ownership of a run directory")
            source = base / run
            target = private_directory(root, "code-runs", study) / run
            if (source.is_symlink() or not source.is_dir()
                    or target.exists() or target.is_symlink()):
                raise ValueError("Conflicting or redirected run directory")
            moves.append((source, target))
    for source, target in moves:
        target.parent.mkdir(mode=0o700, exist_ok=True)
        undo.callback(_restore, source, target)
        source.rename(target)
    return len(moves)
