"""Stable identities for installed sources and derived research objects."""

import hashlib
import json

from grammosaic.platform.contracts import Model


class SourceIdentity(Model):
    snapshot: str
    version: str | None
    archive_sha256: str | None = None


def key(*parts) -> str:
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
