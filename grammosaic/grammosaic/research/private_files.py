"""Filesystem boundaries for locally owned research data."""

import fcntl
import os
import shutil
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path

from sqlalchemy import select, text

from grammosaic.errors import NotFoundError

CLI_SCOPES = ("production", "development", "test")
PRIVATE_AREAS = (
    "uploads",
    "code-runs",
    "codex-surrogate",
    *(f"cli-state/{s}/researches" for s in CLI_SCOPES),
)


def study_path(root, area, research_id):
    """Only the final component may be a link during cleanup. Never follow it."""
    if not research_id or research_id in {".", ".."} or Path(research_id).name != research_id:
        raise ValueError("Invalid research directory")
    base = Path(root).resolve()
    directory = base / area
    try:
        resolved = directory.resolve()
    except RuntimeError as error:  # A symlink loop on Python < 3.13.
        raise OSError("Cannot resolve private storage parent") from error
    if not directory.is_relative_to(base) or resolved != directory:
        raise OSError("Private storage parent must not be redirected")
    return directory / research_id


def private_directory(root, area, research_id):
    path = study_path(root, area, research_id)
    if path.is_symlink():
        raise OSError("Research directory must not be redirected")
    return path


@contextmanager
def _hold(directory, lock):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, lock | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def writer_active(directory):
    """Probe the shared directory lock held through upload commit and PDF preparation."""
    try:
        with _hold(directory, fcntl.LOCK_EX):
            return False
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False


@contextmanager
def writing(service, research_id, *areas, owner):
    """Pin only the study directories in use, including while a stopped job unwinds.

    Admission is ordered with deletion. The DB lock ends before any expensive
    work. A separate maintenance process observes the same directory locks.
    """
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.research.privacy import finish_pending

    with ExitStack() as held:
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            if owner is None:
                # A queued PDF worker may only enter an existing upload directory.
                if session.scalar(select(ResearchRecord.id).filter_by(id=research_id)) is None:
                    raise NotFoundError
            else:
                service.require_owner(session, owner, research_id)
            if "codex-surrogate" in areas:
                from grammosaic.errors import ConflictError
                from grammosaic.research.knowledge.access import pending

                if pending(session, research_id):
                    raise ConflictError("已撤回的个人资料正在清理，请稍后重新提问。")
            # ExitStack releases all directory locks before retrying removal.
            held.callback(finish_pending, service, research_id)
            for area in areas:
                directory = private_directory(service.config.runtime_root, area, research_id)
                if owner is not None:
                    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                held.enter_context(_hold(directory, fcntl.LOCK_SH))
        yield


@contextmanager
def pin_cli(config, research_id):
    """Extend an authorized writer's locks only while its CLI is still running."""
    scope = config.cli_scope or config.environment
    with ExitStack() as held:
        for area in ("codex-surrogate", f"cli-state/{scope}/researches"):
            path = private_directory(config.runtime_root, area, research_id)
            held.enter_context(_hold(path, fcntl.LOCK_SH))
        yield


def cli_home(config, research_id):
    """A separate history, logs and thread index. Only the scope login is shared."""
    scope = config.cli_scope or config.environment
    home = private_directory(config.runtime_root, f"cli-state/{scope}/researches", research_id)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    login = config.codex_home / "auth.json"
    link = home / "auth.json"
    try:
        link.symlink_to(login)
    except FileExistsError:
        if not link.is_symlink() or link.readlink() != login:
            raise OSError("Unexpected CLI login location") from None
    return home


def remove_tree(path):
    """Do not change a linked original's permissions to remove its directory entry."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(mode):
        path.unlink(missing_ok=True)
        return
    if not shutil.rmtree.avoids_symlink_attacks:
        raise OSError("Private cleanup requires directory-relative operations")
    with _hold(path, fcntl.LOCK_EX):
        try:
            shutil.rmtree(path)
        except PermissionError:
            # Frozen inputs can be under read-only directories. Never chmod files or links.
            for _, _, _, fd in os.fwalk(path, follow_symlinks=False):
                os.fchmod(fd, stat.S_IMODE(os.fstat(fd).st_mode) | 0o700)
            shutil.rmtree(path)


def erase_private_files(root, research_id):
    failures = []
    for area in PRIVATE_AREAS:
        try:
            remove_tree(study_path(root, area, research_id))
        except OSError:
            failures.append(area)
    return failures


def remaining_areas(root, research_id):
    """Check a pending deletion without opening files or exposing their names."""
    remaining = set()
    for area in PRIVATE_AREAS:
        try:
            study_path(root, area, research_id).lstat()
        except FileNotFoundError:
            continue
        except OSError:
            # A redirected or unreadable parent cannot be certified clean.
            pass
        remaining.add("assistant" if area.startswith(("cli-state/", "codex-")) else area)
    return sorted(remaining)
