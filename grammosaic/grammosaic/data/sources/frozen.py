"""Verification and atomic publication helpers for derived read-only assets."""

import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


def encoded(value):
    # Preserve input dictionary order; frozen projections can expose that order.
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def identity(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def signature(path):
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@contextmanager
def staging(output):
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".read-assets-") as temporary:
        stage = Path(temporary) / "assets"
        stage.mkdir()
        yield stage
        if output.exists():
            raise FileExistsError(output)
        stage.rename(output)


class FrozenAssetChangedError(ValueError):
    """A pinned asset failed verification or its verified handle was revoked."""


class FrozenFiles:
    """Verify bytes once; any subsequent file identity change revokes the handle.

    Handles never automatically re-bless changed files. Opening again verifies
    bytes unless an opt-in, same-boot local proof still matches every file fact.
    Audit always verifies bytes. This assumes immutable local releases, not
    adversarial changes to a process/runtime or storage outside the filesystem contract.
    """

    def __init__(self, checksums, *, extra=(), verification_cache=None, audit=False):
        from grammosaic.data.sources.verification_cache import FileVerificationCache

        cache = verification_cache
        if cache is not None and not isinstance(cache, FileVerificationCache):
            cache = FileVerificationCache(cache)
        self._signatures = {}
        self._revoked = False
        self.byte_verified_files = 0
        self.reused_files = 0
        for path, expected in checksums.items():
            before = signature(path)
            reuse = cache is not None and not audit and cache.accepts(path, expected, before)
            if (not reuse and digest(path) != expected) or signature(path) != before:
                raise FrozenAssetChangedError(f"Frozen asset checksum mismatch: {path}")
            if reuse:
                self.reused_files += 1
            else:
                self.byte_verified_files += 1
                if cache is not None:
                    cache.remember(path, expected, before)
            self._signatures[Path(path)] = before
        for path in extra:
            self._signatures[Path(path)] = signature(path)
        self.check()
        if cache is not None:
            cache.flush()

    def check(self):
        if self._revoked:
            raise FrozenAssetChangedError("Frozen asset handle was revoked; reopen and verify it")
        try:
            changed = any(
                signature(path) != expected for path, expected in self._signatures.items()
            )
        except OSError:
            changed = True
        if changed:
            self._revoked = True
            raise FrozenAssetChangedError("Frozen asset file changed; handle revoked")
