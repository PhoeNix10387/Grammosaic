"""Run an explicit argv against a disposable copy of a pinned, research-owned tree."""

import bz2
import lzma
import zlib
from pathlib import Path

from pydantic import Field, model_validator

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import archives, code_images, projects
from grammosaic.research.project_software import SoftwarePin


class ProjectCommand(Model):
    project_id: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    cwd: str = Field(default=".", description="Directory relative to the pinned project root.")
    argv: list[str] = Field(
        min_length=1, max_length=1024,
        description="Program and literal arguments, e.g. ['python', 'main.py']. "
        "Use ['sh', '-c', '...'] only for explicit shell syntax.",
    )
    paths: list[str] | None = Field(
        default=None, min_length=1, max_length=archives.MAX_ENTRIES,
        description="Expose only these root-relative files or recursive directories. "
        "Null selects the whole revision. R data (.rda, .RData, .rds) can be read in "
        "the isolated project. Exclude images, PDFs and unrecognized binaries.",
    )
    software: list[SoftwarePin] = Field(
        default_factory=list, max_length=100, exclude_if=lambda v: not v,
        description="Exact, explicitly requested packages for this command only. Use installed "
        "versions or prepare missing pins from PyPI wheels / CRAN sources before execution.",
    )
    alternative: str | None = Field(
        default=None, min_length=1, max_length=600, exclude_if=lambda v: v is None,
        description="For a substitute implementation, state the change and its scientific limits.",
    )

    @model_validator(mode="after")
    def validate_command(self):
        if (
            not self.argv[0].strip() or any("\0" in word for word in self.argv)
            or sum(len(word.encode()) + 1 for word in self.argv) > 100_000
        ):
            raise ValueError("Supply an executable and at most 100000 bytes of arguments.")
        try:
            if self.cwd != ".":
                self.cwd = archives.project_path(self.cwd)
            if self.paths:
                self.paths = [archives.project_path(name) for name in self.paths]
        except InvalidInputError as exc:
            raise ValueError(str(exc)) from exc
        if self.paths and len(set(self.paths)) != len(self.paths):
            raise ValueError("Select each project path only once.")
        if len({(p.language, p.name) for p in self.software}) != len(self.software):
            raise ValueError("Specify each package only once per runtime.")
        return self


def _selected(service, owner, run):
    command = run.project
    with service.database.session() as session:
        record = service.owned(session, owner, run.research_id)
        try:
            _, members = projects._load(session, record, command.project_id, command.revision)
        except NotFoundError as exc:
            raise InvalidInputError("本研究中没有指定的项目版本。请核对项目和版本。") from exc
        originals = {f["id"]: f["filename"] for f in record.payload.get("files", ())}
    archives.validate_project_paths({k: v["kind"] == "directory" for k, v in members.items()})
    if command.paths:
        selected = set(command.paths)
        if missing := selected.difference(members):
            raise InvalidInputError(f"项目版本中没有路径 {min(missing)}。")
        # A single selected file needs its parent directories, never their siblings.
        ancestors = {str(p) for name in selected for p in Path(name).parents}
        prefixes = tuple(name + "/" for name in selected)
        members = {
            k: v for k, v in members.items()
            if k in selected or k in ancestors or k.startswith(prefixes)
        }
    if command.cwd != "." and members.get(command.cwd, {}).get("kind") != "directory":
        raise InvalidInputError("请在所选项目路径中指定已有的工作目录 cwd。")
    return members, originals


def manifest(service, owner, run):
    members, _ = _selected(service, owner, run)
    return {k: v["sha256"] for k, v in members.items()}


def _r_data(data, suffix):
    """Recognize a serialized R header only. Never deserialize an object on the host."""
    # Read a bounded prefix even for compressed workspaces with a large dictionary.
    prefix = data[:65536]
    try:
        if prefix.startswith(b"\x1f\x8b"):
            prefix = zlib.decompressobj(31).decompress(prefix, 32)
        elif prefix.startswith(b"\xfd7zXZ\x00"):
            # R's XZ preset can require a 64 MiB dictionary plus decoder state.
            prefix = lzma.LZMADecompressor(memlimit=80 << 20).decompress(prefix, 32)
        elif prefix.startswith(b"BZh"):
            prefix = bz2.BZ2Decompressor().decompress(prefix, 32)
    except (zlib.error, lzma.LZMAError, OSError):
        return False
    for version in (2, 3):
        for encoding, order in ((b"X", "big"), (b"B", "little"), (b"A", None)):
            number = str(version).encode()
            magic = b"" if suffix == ".rds" else b"RD" + encoding + number + b"\n"
            field = version.to_bytes(4, order) if order else number + b"\n"
            if len(prefix) >= 16 and prefix.startswith(magic + encoding + b"\n" + field):
                return True
    return False


def _permitted(data, name, original):
    # Registered data files use the ordinary raw-upload checks, including the
    # Office attachment inspection. Raw page grants belong to explicit files.
    if original:
        try:
            if code_images.classify_upload(data, original):
                return False
            if Path(name).suffix.lower() != Path(original).suffix.lower():
                return not code_images.classify_upload(data, name)
            return True
        except InvalidInputError:
            return False
    suffix = Path(name).suffix.lower()
    if suffix in {".rda", ".rdata", ".rds"}:
        try:
            return not code_images.classify_upload(data, name) and _r_data(data, suffix)
        except InvalidInputError:
            return False
    return projects.textual_member(data, name) is not None


def checkout(service, owner, root, run):
    """Materialize only at launch. Queued jobs retain identities, never a mutable input."""
    members, originals = _selected(service, owner, run)
    if run.project_members != {k: v["sha256"] for k, v in members.items()}:
        raise ConflictError("项目目录与提交时不一致。")
    directory = root / "work" / "project"
    directory.mkdir()
    for name, item in members.items():
        path = directory / name
        if item["kind"] == "directory":
            path.mkdir(parents=True, exist_ok=True)
            continue
        data = projects._bytes(service, run.research_id, item)
        if not _permitted(data, name, originals.get(item["file_id"])):
            raise InvalidInputError(
                f"无法直接挂载项目文件 {name}。请用 project.paths 只选择所需脚本和数据，"
                "图像或 PDF 原件须另经授权后用 files 引入。"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
