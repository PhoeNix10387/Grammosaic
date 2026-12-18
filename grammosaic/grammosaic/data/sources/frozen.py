"""Identity and release signatures for installed data."""

import hashlib
import json
import os


def identity(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def signature(path):
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class FrozenAssetChangedError(ValueError):
    """A pinned asset failed verification or its verified handle was revoked."""
