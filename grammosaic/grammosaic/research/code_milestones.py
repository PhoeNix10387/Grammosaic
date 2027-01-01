"""Opt-in, script-supplied snapshots. Neither a process receipt nor a scientific result."""

import hashlib
import logging
import os
import stat
import tempfile

from grammosaic.errors import ConflictError
from grammosaic.platform.contracts import Model

_PREVIEW_LIMIT = 4096
_CHECKPOINT_LIMIT = 16 * 1024**2


class InterimPreview(Model):
    name: str
    size: int
    sha256: str
    text: str


def read_regular(directory, name, limit):
    """Open both the directory and its fixed leaf without following links or waiting on pipes."""
    try:
        if directory.parent.is_symlink():
            return None
        parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        finally:
            os.close(parent)
        try:
            info = os.fstat(fd)
            if (
                stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and 0 < info.st_size <= limit
            ):
                data = os.read(fd, info.st_size)
                if len(data) == info.st_size and os.fstat(fd).st_ctime_ns == info.st_ctime_ns:
                    return data
        finally:
            os.close(fd)
    except OSError:
        pass
    return None


def _snapshot(root, kind, limit, *, attempt=None):
    packet = read_regular(root / "work", ".calculation-" + kind, limit + 255 + 66 + 65)
    if not packet:
        return None
    if kind == "checkpoint":
        tag, _, packet = packet.partition(b"\n")
        if not attempt or tag != attempt.encode():
            return None
    try:
        filename, digest, data = packet.split(b"\n", 2)
        name = filename.decode("utf-8")
    except ValueError:
        return None
    if (
        not 0 < len(filename) <= 255 or name in {".", ".."} or "/" in name or "\\" in name
        or not name.isprintable() or not 0 < len(data) <= limit
    ):
        return None
    actual = hashlib.sha256(data).hexdigest()
    if actual.encode() != digest:
        return None
    return {"name": name, "sha256": actual, "size": len(data)}, data


def preview(root):
    if current := _snapshot(root, "preview", _PREVIEW_LIMIT):
        metadata, data = current
        if b"\0" not in data:
            try:
                return InterimPreview(**metadata, text=data.decode("utf-8"))
            except UnicodeDecodeError:
                pass
    return None


def recover(root, attempt):
    """Only after confirmed loss of the original process. Ignore ordinary unfinished outputs."""
    current = _snapshot(root, "checkpoint", _CHECKPOINT_LIMIT, attempt=attempt)
    if not current:
        return []
    metadata, data = current
    try:
        # The caller stores the digest in the job record. Only the host can access this copy.
        with tempfile.NamedTemporaryFile(dir=root, delete_on_close=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, root / "checkpoint")
    except OSError:
        logging.getLogger(__name__).warning("Unable to preserve checkpoint for %s", root.name)
        return []
    return [{**metadata, "checkpoint": True}]


def read_checkpoint(root, entry):
    data = read_regular(root, "checkpoint", _CHECKPOINT_LIMIT)
    if data is None or len(data) != entry.size or hashlib.sha256(data).hexdigest() != entry.sha256:
        raise ConflictError("The saved checkpoint is missing or changed since interruption.")
    return data
