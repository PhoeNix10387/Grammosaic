from __future__ import annotations

import hashlib
import hmac
import re

_SAFE_USER_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,79}\Z")


def normalize_user_id(username: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "-", username.strip()).strip("-").lower()
    if not value or not _SAFE_USER_ID.fullmatch(value):
        return ""
    return value


def verify_password(
    password: str,
    *,
    algorithm: str,
    rounds: int,
    salt: str,
    expected_hash: str,
) -> bool:
    if algorithm != "pbkdf2_sha256" or rounds <= 0:
        return False
    try:
        salt_bytes = bytes.fromhex(salt)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        rounds,
    ).hex()
    return hmac.compare_digest(digest, expected_hash)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
