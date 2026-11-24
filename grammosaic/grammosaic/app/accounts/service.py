from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from grammosaic import __version__
from grammosaic.app.accounts.passwords import hash_session_token, normalize_user_id, verify_password
from grammosaic.app.accounts.records import SessionRecord, UserRecord
from grammosaic.app.accounts.types import User
from grammosaic.errors import InvalidCredentialsError, UsernameTakenError
from grammosaic.platform.database import Database
from grammosaic.platform.time import ensure_utc, utc_now


def to_user(record: UserRecord) -> User:
    return User(id=record.id, username=record.username)


class AuthService:
    def __init__(self, database: Database, *, session_lifetime_hours: int) -> None:
        self.database = database
        self.session_lifetime_hours = session_lifetime_hours

    def login(self, username: str, password: str) -> tuple[User, str, datetime]:
        user_id = normalize_user_id(username)
        with self.database.session() as session:
            record = session.get(UserRecord, user_id) if user_id else None
            if record is None or not verify_password(
                password,
                algorithm=record.password_algorithm,
                rounds=record.password_rounds,
                salt=record.password_salt,
                expected_hash=record.password_hash,
            ):
                raise InvalidCredentialsError

            token = secrets.token_urlsafe(48)
            created_at = utc_now()
            expires_at = created_at + timedelta(hours=self.session_lifetime_hours)
            session.add(
                SessionRecord(
                    id=str(uuid4()),
                    user_id=record.id,
                    token_hash=hash_session_token(token),
                    created_at=created_at,
                    expires_at=expires_at,
                    revoked_at=None,
                )
            )
            session.commit()
            return to_user(record), token, expires_at

    def register(self, username: str, password: str) -> tuple[User, str, datetime]:
        if not 1 <= len(username) <= 64 or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]*", username
        ):
            raise ValueError("Username must contain 1–64 permitted characters")
        if not 6 <= len(password) <= 256:
            raise ValueError("Password must contain 6–256 characters")
        user_id = normalize_user_id(username)
        salt = secrets.token_bytes(16)
        rounds = 600_000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds).hex()
        token = secrets.token_urlsafe(48)
        created_at = utc_now()
        expires_at = created_at + timedelta(hours=self.session_lifetime_hours)
        with self.database.session() as session:
            record = UserRecord(
                id=user_id,
                username=username,
                created_at=created_at,
                registered_app_version=__version__,
                password_algorithm="pbkdf2_sha256",
                password_rounds=rounds,
                password_salt=salt.hex(),
                password_hash=digest,
            )
            session.add(record)
            try:
                session.flush()
            except IntegrityError:
                session.rollback()
                if session.get(UserRecord, user_id) is not None:
                    raise UsernameTakenError from None
                raise
            session.add(
                SessionRecord(
                    id=str(uuid4()),
                    user_id=user_id,
                    token_hash=hash_session_token(token),
                    created_at=created_at,
                    expires_at=expires_at,
                    revoked_at=None,
                )
            )
            session.commit()
            return to_user(record), token, expires_at

    def user_for_token(self, token: str | None) -> User | None:
        if not token:
            return None
        token_hash = hash_session_token(token)
        now = utc_now()
        with self.database.session() as session:
            record = session.scalar(
                select(SessionRecord).where(SessionRecord.token_hash == token_hash)
            )
            if (
                record is None
                or record.revoked_at is not None
                or ensure_utc(record.expires_at) <= now
            ):
                return None
            user = session.get(UserRecord, record.user_id)
            return to_user(user) if user is not None else None

    def logout(self, token: str | None) -> None:
        if not token:
            return
        with self.database.session() as session:
            record = session.scalar(
                select(SessionRecord).where(SessionRecord.token_hash == hash_session_token(token))
            )
            if record is not None and record.revoked_at is None:
                record.revoked_at = utc_now()
                session.commit()
