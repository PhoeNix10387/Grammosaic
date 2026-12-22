"""One selected catalogue and immutable, independently reusable reading assets."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from research_literature.reading.identity import sha256

SCHEMA = "literature-library-v2"


def describe_installation(root: Path):
    """Leave a short standalone explanation with the selected publication."""
    (root / "README.md").write_text(
        "# 文献馆藏\n\n"
        "通过 `current.json` 定位选定的 `releases/<版本>/manifest.json`。"
        "版本目录含书目、来源关系与检索索引。空馆藏只含书目和版本信息。\n\n"
        "`documents/` 保存原件，`readings/` 保存逐篇解析、原文位置与分块，"
        "`embeddings/` 保存逐篇向量。发布内容只读。请在独立目录构建并核验新版本。\n",
        encoding="utf-8",
    )


def inside(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Knowledge-base path must be relative")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("Knowledge-base path escapes the literature root")
    return resolved


def name(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", value) or ".." in value:
        raise ValueError("Unsafe release ID or vector profile")
    return value


def asset_path(kind: str, digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid asset digest")
    return Path(kind) / digest[:2] / digest


def document_path(digest: str, suffix: str) -> Path:
    if not re.fullmatch(r"\.[a-zA-Z0-9]+", suffix):
        raise ValueError("Invalid source file extension")
    return asset_path("documents", digest).with_suffix(suffix.lower())


def reading_path(item: dict) -> Path:
    return asset_path("readings", item["reading_id"])


def embedding_path(profile: str, item: dict) -> Path:
    return asset_path(f"embeddings/{name(profile)}", item["embedding_id"])


def selected(root: Path, pointer: bytes | None = None) -> tuple[Path, dict]:
    """Resolve a single pointer read, including when the operator selects a new release."""
    ref = json.loads(pointer if pointer is not None else (root / "current.json").read_bytes())
    path = inside(root, ref["release"])
    if sha256(path) != ref["sha256"]:
        raise ValueError("Knowledge-base release descriptor changed")
    release = json.loads(path.read_bytes())
    if release.get("schema") != SCHEMA or release.get("status") != "locked":
        raise ValueError("Unsupported knowledge-base release")
    if ref["release"] != f"releases/{name(release['id'])}/manifest.json":
        raise ValueError("Release identity differs from its directory")
    return path.parent, release


def reading_set_digest(readings: list[dict]) -> str:
    """Bind a set of document and reading identities independently from search ranking."""
    keys = ("work_id", "document_id", "file_sha256", "reading_id", "sqlite_sha256")
    entries = sorted(tuple(row[key] for key in keys) for row in readings)
    return hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


def catalog_path(root: Path, *, write: bool = False) -> Path:
    """A publication is immutable. Only explicit, unselected production workspaces are writable."""
    root = Path(root).resolve()
    if (root / "current.json").is_file():
        if write:
            raise ValueError("Stage catalogue changes outside the published library")
        folder, _ = selected(root)
        return inside(root, folder.relative_to(root) / "catalog.sqlite")
    return root / "catalog.sqlite"
