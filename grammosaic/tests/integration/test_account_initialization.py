"""Account initialization is empty on first use and preserves existing users/sessions."""

import sqlite3

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.accounts.service import AuthService
from grammosaic.platform.database import Database


def test_initialization_preserves_accounts_and_sessions(tmp_path):
    path = tmp_path / "accounts.sqlite3"
    database = Database(f"sqlite+pysqlite:///{path}")
    try:
        initialize_accounts(database)
        with sqlite3.connect(path) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert tables == {"users", "sessions"}
            assert db.execute("SELECT count(*) FROM users").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM sessions").fetchone() == (0,)
        auth = AuthService(database, session_lifetime_hours=72)
        user, token, _ = auth.register("ordinary", "123456")
        with sqlite3.connect(path) as db:
            before = list(db.iterdump())
        initialize_accounts(database)
        with sqlite3.connect(path) as db:
            assert list(db.iterdump()) == before
        assert auth.user_for_token(token) == user
        assert auth.login("ordinary", "123456")[0] == user
    finally:
        database.dispose()


def test_initialization_does_not_upgrade_or_drop_existing_tables(tmp_path):
    path = tmp_path / "older.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE users (id TEXT PRIMARY KEY, extra TEXT)")
        db.execute("INSERT INTO users VALUES ('kept','unchanged')")
        db.execute("CREATE TABLE unrelated (value TEXT)")
    database = Database(f"sqlite+pysqlite:///{path}")
    try:
        initialize_accounts(database)
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT * FROM users").fetchall() == [("kept", "unchanged")]
            assert [r[1] for r in db.execute("PRAGMA table_info(users)")] == ["id", "extra"]
            assert db.execute("SELECT count(*) FROM unrelated").fetchone() == (0,)
    finally:
        database.dispose()
