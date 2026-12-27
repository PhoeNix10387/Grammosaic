"""Package-local byte checks shared by copying, the recovery manifest and the library audit."""

from __future__ import annotations

import shutil
from pathlib import Path

from research_literature.reading.identity import sha256
from research_literature.reading.validation import file_signature

_UNSPECIFIED = object()


def resource(root: Path, relative: str | Path) -> Path:
    """Use one canonical, local name for each recorded file. Never follow symlinks."""
    name = Path(relative)
    if (
        not name.parts
        or name.is_absolute()
        or ".." in name.parts
        or str(relative) != name.as_posix()
    ):
        raise ValueError(f"Unsafe resource path: {relative}")
    path = root
    for part in name.parts:
        path /= part
        if path.is_symlink():
            raise ValueError(f"Symlink resource: {relative}")
    return path


def copy_file(source: Path, target: Path):
    """Make an independent copy, using a copy-on-write reflink where supported."""
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"Not a regular resource: {source}")
    before = file_signature(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, target.open("xb") as dst:
        try:
            import fcntl

            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())  # Linux FICLONE
        except (ImportError, OSError):
            shutil.copyfileobj(src, dst, length=1024 * 1024)
    if before != file_signature(source):
        raise ValueError(f"Resource changed during copy: {source}")


class RecoveryFiles:
    """Enumerate dependencies from the catalogue and publication, never from a backup list."""

    def __init__(self, package: Path, manifest: dict | None = None):
        self.package = package
        self.library = package / "literature"
        self.creating = manifest is None
        self.entries = [] if self.creating else manifest["files"]
        self._pending = {entry["path"]: entry for entry in self.entries}
        if len(self._pending) != len(self.entries):
            raise ValueError("Duplicate recovery asset")
        self._checked = {}

    def include(self, section, relative, origin=None, *, checksum=_UNSPECIFIED):
        """Copy only when staging. Hash the actual destination once, including on restore."""
        name = f"{section}/{relative}"
        path = resource(self.package, name)
        if path not in self._checked:
            if not self.creating and name not in self._pending:
                raise ValueError(f"Resource missing from manifest: {name}")
            if origin is not None:
                source = resource(origin, relative)
                if source != path:
                    copy_file(source, path)
            if not path.is_file():
                raise ValueError(f"Missing recovery asset: {name}")
            signature = file_signature(path)
            digest = sha256(path)
            if self.creating:
                self.entries.append({"path": name, "bytes": signature[3], "sha256": digest})
            else:
                entry = self._pending.pop(name)
                if entry["bytes"] != signature[3] or entry["sha256"] != digest:
                    raise ValueError(f"Recovery checksum mismatch: {name}")
            self._checked[path] = signature, digest
        if checksum is not _UNSPECIFIED and self._checked[path][1] != checksum:
            raise ValueError(f"Source identity mismatch: {name}")
        return path

    def digest(self, path: Path) -> str:
        """Only the same file revision verified in this operation may supply an audit digest."""
        if path not in self._checked:
            raise ValueError(f"Unregistered recovery asset: {path}")
        signature, digest = self._checked[path]
        if signature != file_signature(path):
            raise ValueError(f"Resource changed during recovery: {path}")
        return digest

    def finish(self):
        if self._pending:
            raise ValueError(f"Unsupported recovery asset: {min(self._pending)}")
        if self.creating:
            self.entries.sort(key=lambda entry: entry["path"])
        for path in self._checked:
            self.digest(path)
        return self.entries
