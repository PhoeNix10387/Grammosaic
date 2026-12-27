"""Bounded ZIP ingestion. Entry names are provenance, never filesystem paths."""

import stat
import unicodedata
import zipfile
import zlib
from pathlib import Path, PureWindowsPath

from grammosaic.errors import InvalidInputError

MAX_FILES = 200
MAX_EXPANDED = 200 * 1024 * 1024


def public_original(member):
    """The downloadable ZIP's identity is recorded on each accepted public member."""
    source = member.get("public_source") or {}
    archive = member.get("archive")
    if not archive or not source.get("archive_file_id"):
        return None
    return {
        "id": source["archive_file_id"], "size": source.get("size"),
        "filename": archive.get("filename"), "sha256": archive.get("sha256"),
        "media_type": "application/zip",
    }


def _path(entry):
    raw = unicodedata.normalize("NFC", entry.orig_filename)
    parts = raw.removesuffix("/").split("/")
    if (
        len(raw) > 1024
        or "\\" in raw
        or PureWindowsPath(raw).drive
        or any(unicodedata.category(c) in {"Cc", "Cf"} for c in raw)
        or any(not part or part == ".." or len(part) > 240 for part in parts)
    ):
        raise InvalidInputError("压缩包内含不安全或过长的路径，请检查文件名。")
    mode = stat.S_IFMT(entry.external_attr >> 16)
    if mode not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG):
        raise InvalidInputError("压缩包不能包含链接或特殊文件，请仅打包普通文件。")
    if entry.flag_bits & 1:
        raise InvalidInputError("不支持加密的 ZIP，请先解除密码保护。")
    name = "/".join(part for part in parts if part != ".")
    if not entry.is_dir() and (not name or parts[-1] == "."):
        raise InvalidInputError("压缩包内的文件名无效。")
    return name


def _plan(archive, types, file_limit, skipped):
    entries = archive.infolist()
    if len(entries) > 2000 or sum(not e.is_dir() for e in entries) > MAX_FILES:
        raise InvalidInputError("每个 ZIP 最多包含 200 个文件和 2,000 个目录项。")
    total = 0
    seen = set()
    plan = []
    for entry in entries:
        name = _path(entry)
        if entry.is_dir():
            continue
        if name in seen:
            raise InvalidInputError(f"压缩包内有重复路径，请改名后重试（{name}）。")
        seen.add(name)
        total += entry.file_size
        if total > MAX_EXPANDED or entry.file_size > file_limit:
            raise InvalidInputError("ZIP 解压后总量不能超过 200 MiB，单个文件不能超过 50 MiB。")
        path = Path(name)
        if (
            "__MACOSX" in path.parts
            or path.name.startswith("._")
            or path.name in {".DS_Store", "Thumbs.db"}
        ):
            reason = "系统附加文件"
        elif not entry.file_size:
            reason = "空文件"
        elif path.suffix.lower() not in types:
            reason = "不展开嵌套压缩包" if path.suffix.lower() == ".zip" else "不支持的格式"
        elif entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
            raise InvalidInputError("请使用标准 ZIP 存储或 Deflate 方式重新压缩。")
        else:
            plan.append((entry, name))
            continue
        skipped.append({"path": name, "reason": reason})
    if not plan:
        raise InvalidInputError("ZIP 内没有可导入的非空数据或文献文件，请检查格式。")
    return plan


def members(staged, types, file_limit, skipped):
    """Validate the directory before opening members and read one original at a time."""
    try:
        with zipfile.ZipFile(staged) as archive:
            for entry, name in _plan(archive, types, file_limit, skipped):
                with archive.open(entry) as src:
                    data = src.read(entry.file_size + 1)
                if len(data) != entry.file_size:
                    raise InvalidInputError("ZIP 内文件长度不符，请重新压缩后上传。")
                yield name, data
    except (zipfile.BadZipFile, UnicodeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise InvalidInputError("ZIP 损坏或编码不受支持，请重新压缩后上传。") from exc
