"""Identity and release signatures for installed data."""

import hashlib
import json
import os
from functools import cached_property
from threading import Lock


class PinnedProperty(cached_property):
    """Fill one installation-bound property once even if readers race on startup.

    Python 3.12 permits concurrent initialization of cached_property. Lock only
    concurrent misses on the same reader and property. The base descriptor
    rechecks the cache under the lock, and a failed read remains retryable.
    """

    def __get__(self, instance, owner=None):
        if instance is None:
            return self
        lock = instance.__dict__.setdefault(f"_loading_{self.attrname}", Lock())
        with lock:
            return super().__get__(instance, owner)


def identity(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def signature(path):
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class FrozenAssetChangedError(ValueError):
    """A pinned asset failed verification or its verified handle was revoked."""
