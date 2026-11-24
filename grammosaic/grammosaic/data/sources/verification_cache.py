"""Reuse successful byte verification during the same host boot.

The disposable cache belongs in the caller's runtime, outside immutable source
releases. It uses the non-adversarial filesystem contract of FrozenFiles.
"""

import json
import os
import tempfile
from contextlib import suppress
from pathlib import Path
from threading import RLock

from grammosaic.data.sources.frozen import identity

VERSION = "local-file-verification-cache-v1"


def _boot_id():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip() or None
    except OSError:
        return None


class FileVerificationCache:
    """Reuse a matching checksum/path/device/inode/size/mtime/ctime proof.

    A hint cannot approve a new checksum or changed file. A host reboot requires
    verification again. This is not a portable certificate or protection against
    adversarial changes to the host or its private runtime.
    """

    def __init__(self, path):
        self.path = Path(path)
        self._boot = _boot_id()
        self._entries = {}
        self._dirty = False
        self._lock = RLock()
        try:
            saved = json.loads(self.path.read_bytes())
            body = {k: v for k, v in saved.items() if k != "id"}
            if (
                saved.get("version") == VERSION
                and self._boot is not None
                and saved.get("boot_id") == self._boot
                and saved.get("id") == identity(body)
                and isinstance(saved.get("entries"), dict)
            ):
                self._entries = saved["entries"]
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def accepts(self, path, checksum, stamp):
        with self._lock:
            entry = self._entries.get(str(Path(path).absolute()))
            return (
                self._boot is not None
                and isinstance(entry, dict)
                and entry.get("sha256") == checksum
                and isinstance(entry.get("signature"), list)
                and all(type(item) is int for item in entry["signature"])
                and entry["signature"] == list(stamp)
            )

    def remember(self, path, checksum, stamp):
        with self._lock:
            key = str(Path(path).absolute())
            entry = {"sha256": checksum, "signature": list(stamp)}
            if self._entries.get(key) != entry:
                self._entries[key] = entry
                self._dirty = True

    def flush(self):
        with self._lock:
            if not self._dirty or self._boot is None:
                return
            value = {"version": VERSION, "boot_id": self._boot, "entries": self._entries}
            value["id"] = identity(value)
            temporary = None
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self.path.parent,
                    prefix=".verified-",
                    delete=False,
                ) as handle:
                    temporary = Path(handle.name)
                    json.dump(value, handle, ensure_ascii=False)
                os.replace(temporary, self.path)
                self._dirty = False
            except OSError:
                # Cache I/O cannot invalidate an otherwise verified source.
                return
            finally:
                if temporary is not None:
                    with suppress(OSError):
                        temporary.unlink(missing_ok=True)
