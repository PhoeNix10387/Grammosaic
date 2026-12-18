"""SQLite write admission must not replay mutations or serialize readers."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from grammosaic.platform.database import Database


@pytest.fixture()
def store(tmp_path):
    database = Database(f"sqlite:///{tmp_path / 'workspace.sqlite3'}")
    with database.engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE result (sequence INTEGER PRIMARY KEY)")
    try:
        yield database.engine
    finally:
        database.dispose()


def test_waiters_share_one_sqlite_busy_wait_and_leave_readers_free(store):
    waiting, arrived, second_in_driver = Event(), Event(), Event()

    @event.listens_for(store, "before_cursor_execute")
    def note_attempt(conn, _cursor, statement, _params, _ctx, _many):
        if statement == "BEGIN IMMEDIATE" and conn.info.get("second"):
            arrived.set()

    def write(n, entered):
        with store.connect() as conn:
            conn.info["second"] = n == 2
            raw = conn.connection.driver_connection
            raw.set_trace_callback(lambda sql: entered.set() if sql == "BEGIN IMMEDIATE" else None)
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                conn.exec_driver_sql("INSERT INTO result VALUES (?)", (n,))
                conn.commit()
            finally:
                raw.set_trace_callback(None)

    with ThreadPoolExecutor(max_workers=2) as pool, store.connect() as holder:
        holder.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            first = pool.submit(write, 1, waiting)
            assert waiting.wait(5)
            second = pool.submit(write, 2, second_in_driver)
            assert arrived.wait(5)
            with store.connect() as reader:
                assert reader.exec_driver_sql("SELECT count(*) FROM result").scalar() == 0
            assert not second_in_driver.wait(0.1)
        finally:
            holder.commit()
        first.result(5)
        second.result(5)
    with store.connect() as reader:
        assert reader.exec_driver_sql(
            "SELECT sequence FROM result ORDER BY sequence"
        ).scalars().all() == [1, 2]


def test_busy_timeout_propagates_and_releases_the_next_writer(store):
    with store.connect() as holder, store.connect() as other:
        holder.exec_driver_sql("BEGIN IMMEDIATE")
        other.exec_driver_sql("PRAGMA busy_timeout=10")
        with pytest.raises(OperationalError, match="locked"):
            other.exec_driver_sql("BEGIN IMMEDIATE")
        other.rollback()
        holder.rollback()
        other.exec_driver_sql("BEGIN IMMEDIATE")
        other.rollback()
