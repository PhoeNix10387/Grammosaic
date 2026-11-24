"""Account guarantees apply without an HTTP validation layer."""

import pytest

from grammosaic.app.accounts.service import AuthService
from grammosaic.errors import InvalidCredentialsError, UsernameTakenError
from grammosaic.platform.database import Base, Database


def test_account_validation_sessions_and_ordinary_test_identity(tmp_path):
    db = Database(f"sqlite+pysqlite:///{tmp_path / 'accounts.sqlite3'}")
    Base.metadata.create_all(db.engine)
    auth = AuthService(db, session_lifetime_hours=72)
    try:
        for username, password in [("test", "12345"), ("bad name", "123456"), ("", "123456")]:
            with pytest.raises(ValueError):
                auth.register(username, password)
        user, token, _ = auth.register("test", "123456")
        assert user.id == "test"
        assert set(user.__dataclass_fields__) == {"id", "username"}
        assert auth.user_for_token(token) == user
        other, other_token, _ = auth.register("other", "654321")
        assert auth.user_for_token(other_token) == other
        with pytest.raises(UsernameTakenError):
            auth.register("TEST", "123456")
        with pytest.raises(InvalidCredentialsError):
            auth.login("test", "654321")
        auth.logout(token)
        assert auth.user_for_token(token) is None
        assert auth.user_for_token(other_token) == other
        assert auth.login("test", "123456")[0] == user
    finally:
        db.dispose()
