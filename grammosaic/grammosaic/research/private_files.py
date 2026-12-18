"""Filesystem boundaries for locally owned research data."""

import os
import shutil
import stat
from pathlib import Path

CLI_SCOPES = ("production", "development", "test")


def study_path(root, area, research_id):
    """Only the final component may be a link during cleanup. Never follow it."""
    if not research_id or research_id in {".", ".."} or Path(research_id).name != research_id:
        raise ValueError("Invalid research directory")
    base = Path(root).resolve()
    directory = base / area
    if not directory.is_relative_to(base) or directory.resolve() != directory:
        raise OSError("Private storage parent must not be redirected")
    return directory / research_id


def private_directory(root, area, research_id):
    path = study_path(root, area, research_id)
    if path.is_symlink():
        raise OSError("Research directory must not be redirected")
    return path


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
    try:
        shutil.rmtree(path)
    except PermissionError:
        # Frozen inputs can be under read-only directories. Never chmod files or links.
        for _, _, _, fd in os.fwalk(path, follow_symlinks=False):
            os.fchmod(fd, stat.S_IMODE(os.fstat(fd).st_mode) | 0o700)
        shutil.rmtree(path)


def erase_private_files(root, research_id):
    failures = []
    for area in (
        "uploads",
        "code-runs",
        "codex-surrogate",
        *(f"cli-state/{s}/researches" for s in CLI_SCOPES),
    ):
        try:
            remove_tree(study_path(root, area, research_id))
        except OSError:
            failures.append(area)
    return failures
