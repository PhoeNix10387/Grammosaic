"""Bounded project ingestion. Entry names are provenance, never filesystem paths."""

import gzip
import stat
import tarfile
import unicodedata
import zipfile
import zlib
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from grammosaic.errors import InvalidInputError
from grammosaic.research import tar_archive

MAX_FILES = 512
MAX_PUBLIC_FILES = 200
MAX_ENTRIES = 2_000
MAX_EXPANDED = 200 * 1024 * 1024


def media_type(filename: str) -> str | None:
    name = filename.lower()
    if name.endswith((".tgz", ".tar.gz")):
        return "application/gzip"
    if name.endswith(".tar"):
        return "application/x-tar"
    if PurePosixPath(name).suffix == ".zip":
        return "application/zip"
    return None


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


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    """Directories have no bytes. A reason excludes a file only from material previews."""

    path: str
    data: bytes | None
    reason: str | None = None


def project_path(value: str) -> str:
    """Canonical relative name for both imported entries and later project edits."""
    raw = unicodedata.normalize("NFC", value)
    parts = raw.split("/")
    if (
        len(raw) > 1024
        or "\\" in raw
        or parts[-1] == "."
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in raw)
        or any(
            not part or part == ".." or len(part) > 240 or PureWindowsPath(part).drive
            for part in parts
        )
    ):
        raise InvalidInputError("项目中含不安全或过长的路径，请检查文件名。")
    return "/".join(part for part in parts if part != ".")


def validate_project_paths(entries: dict[str, bool]) -> None:
    """Validate a complete canonical tree, including implied ancestor directories."""
    if len(entries) > MAX_ENTRIES or sum(not d for d in entries.values()) > MAX_FILES:
        raise InvalidInputError("每个项目最多包含 512 个文件，文件和目录合计最多 2,000 项。")
    for path in entries:
        if path != project_path(path):
            raise InvalidInputError("项目路径未规范化，请检查文件名。")
        parent = path.rpartition("/")[0]
        if parent and not entries.get(parent):
            raise InvalidInputError(f"项目中的上级目录不存在或与文件重名（{parent}）。")


def _path(entry):
    if not entry.filename:
        raise InvalidInputError("ZIP 中含无效的空文件名，请检查后重试。")
    mode = stat.S_IFMT(entry.external_attr >> 16)
    if mode not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG):
        raise InvalidInputError("压缩包不能包含链接或特殊文件，请仅打包普通文件。")
    if entry.flag_bits & (0x01 | 0x40 | 0x2000):  # Encryption or masked names.
        raise InvalidInputError("不支持加密的 ZIP，请先解除密码保护。")
    if entry.is_dir() and entry.file_size:
        raise InvalidInputError("ZIP 目录项含有文件内容，请重新打包。")
    if entry.orig_filename == "./":
        return None
    return project_path(entry.orig_filename.removesuffix("/"))


def _plan(entries, file_limit, *, project):
    """Check the entire namespace before exposing the first file to the importer."""
    total = 0
    # A parent directory can be omitted or listed after one of its children.
    plan: dict[str, zipfile.ZipInfo | tar_archive.Member | None] = {}
    for count, (name, entry) in enumerate(entries, 1):
        if count > MAX_ENTRIES:
            raise InvalidInputError("每个压缩包的文件和目录合计最多 2,000 项。")
        if name is None:
            continue
        if plan.get(name) is not None:
            raise InvalidInputError(f"压缩包内有重复路径，请改名后重试（{name}）。")
        total += entry.file_size
        if total > MAX_EXPANDED or entry.file_size > file_limit:
            raise InvalidInputError("解压后总量不能超过 200 MiB，单个文件不能超过 50 MiB。")
        parents = []
        parent = name.rpartition("/")[0]
        while parent and parent not in plan:
            parents.append(parent)
            parent = parent.rpartition("/")[0]
        for parent in reversed(parents):
            plan[parent] = None
        plan[name] = entry
        if len(plan) > MAX_ENTRIES:
            raise InvalidInputError("项目展开后文件和目录合计不能超过 2,000 项。")
    paths = {k: v is None or v.is_dir() for k, v in plan.items()}
    if not project and sum(not directory for directory in paths.values()) > MAX_PUBLIC_FILES:
        raise InvalidInputError("公开数据 ZIP 最多包含 200 个文件。")
    validate_project_paths(paths)
    return plan


def _material_exclusion(name, entry, types):
    path = PurePosixPath(name)
    if (
        "__MACOSX" in path.parts
        or path.name.startswith("._")
        or path.name in {".DS_Store", "Thumbs.db"}
    ):
        return "系统附加文件"
    if not entry.file_size:
        return "空文件"
    if media_type(name):
        return "不展开嵌套压缩包"
    if path.suffix.lower() not in types:
        return "未单独登记为表格或文献"
    return None


def _read(archive, entry):
    if isinstance(entry, tar_archive.Member):
        return entry.read(archive)
    if entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
        raise InvalidInputError("请使用标准 ZIP 存储或 Deflate 方式重新压缩。")
    if entry.compress_type == zipfile.ZIP_STORED and entry.compress_size != entry.file_size:
        raise InvalidInputError("ZIP 内文件长度不符，请重新压缩后上传。")
    with archive.open(entry) as src:
        data = src.read(entry.file_size + 1)
    if len(data) != entry.file_size:
        raise InvalidInputError("ZIP 内文件长度不符，请重新压缩后上传。")
    return data


def _index(archive):
    if isinstance(archive, zipfile.ZipFile):
        for entry in archive.infolist():
            yield _path(entry), entry
    else:
        for name, entry in tar_archive.index(archive):
            yield None if entry.is_dir() and name == "." else project_path(name), entry
        archive.seek(0)


def _entries(staged, types, file_limit, skipped, *, project, media="application/zip"):
    yielded = False
    label = "ZIP" if media == "application/zip" else "TAR"
    try:
        if media == "application/gzip":
            source = gzip.GzipFile(fileobj=staged, mode="rb")
        elif media == "application/x-tar":
            source = nullcontext(staged)
        else:
            source = zipfile.ZipFile(staged)
        with source as archive:
            for name, entry in _plan(_index(archive), file_limit, project=project).items():
                if entry is None or entry.is_dir():
                    if not project:
                        continue
                    if isinstance(entry, zipfile.ZipInfo):
                        _read(archive, entry)
                    yield ArchiveEntry(name, None)
                else:
                    reason = _material_exclusion(name, entry, types)
                    if reason:
                        skipped.append({"path": name, "reason": reason})
                        if not project:
                            continue
                    yield ArchiveEntry(name, _read(archive, entry), reason)
                yielded = True
    except (
        zipfile.BadZipFile, gzip.BadGzipFile, tarfile.TarError, ValueError, NotImplementedError,
        EOFError, zlib.error,
    ) as exc:
        raise InvalidInputError(f"{label} 损坏或编码不受支持，请重新压缩后上传。") from exc
    if not yielded:
        if project:
            raise InvalidInputError(f"{label} 中没有项目文件或目录。")
        raise InvalidInputError("ZIP 内没有可导入的非空数据或文献文件，请检查格式。")


def project_members(staged, types, file_limit, skipped, *, filename="project.zip"):
    """Yield every project entry, marking files that do not become separate materials."""
    return _entries(staged, types, file_limit, skipped, project=True, media=media_type(filename))


def members(staged, types, file_limit, skipped):
    """A public data download exposes only approved materials, never executable inputs."""
    for item in _entries(staged, types, file_limit, skipped, project=False):
        yield item.path, item.data
