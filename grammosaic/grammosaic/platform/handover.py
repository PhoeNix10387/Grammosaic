"""Single-host coordination for the API, publication and workspace maintenance."""

import fcntl
import os
import time
from contextlib import ExitStack, contextmanager


@contextmanager
def _lock(path, mode, timeout=0, *, create=True):
    # Never unlink a live lock file. Closing the descriptor (also on process
    # death) releases the lock without leaving a stale maintenance flag.
    try:
        stream = path.open("a" if create else "r")
    except FileNotFoundError:
        if create:
            raise
        # Inspection of a never-started store must not initialize lock files.
        yield True
        return
    with stream as handle:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(handle, mode | fcntl.LOCK_NB)
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(0.05)
            else:
                break
        yield True


@contextmanager
def publishing(root, *, create=True):
    with _lock(root / "publish.lock", fcntl.LOCK_EX, create=create) as acquired:
        if not acquired:
            raise SystemExit("Another publication is in progress")
        yield


def mark_transition(root, *, pending):
    """Under the publication and drain locks, fence writes across publisher death."""
    marker = root / "release-pending"
    if pending:
        try:
            marker.mkdir(mode=0o700)
        except FileExistsError:
            raise SystemExit("Verify the interrupted release before publishing again") from None
    else:
        marker.rmdir()
    fd = os.open(root, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def pause_writes(root, *, timeout):
    with _lock(root / "admission.lock", fcntl.LOCK_EX, timeout) as paused:
        if not paused:
            raise SystemExit("Release deferred: request admission in progress")
        with _lock(root / "writers.lock", fcntl.LOCK_EX, timeout) as drained:
            if not drained:
                raise SystemExit("Release deferred: active HTTP write")
            yield


@contextmanager
def service_lifetime(root, *, database=None, offline=False):
    """Pin both the private files and the actual DB through worker shutdown."""
    mode = fcntl.LOCK_EX if offline else fcntl.LOCK_SH
    database = (database or root / "state/accounts.sqlite3").resolve()
    locks = [root / "service.lock"]
    # The DB can be outside the runtime or addressed by a SQLite file URI.
    # Do not open a new DB descriptor here: closing it can drop SQLite's locks.
    if database.parent.is_dir():
        locks.append(database.with_name("." + database.name + ".service.lock"))
    with ExitStack() as held:
        for path in locks:
            if not held.enter_context(_lock(path, mode)):
                if offline:
                    raise SystemExit("Stop the workspace API and its workers before maintenance")
                raise RuntimeError("Offline workspace maintenance is in progress")
        yield


@contextmanager
def dispatching(root):
    """Keep admission open until all work in this batch has been submitted."""
    with _lock(root / "admission.lock", fcntl.LOCK_SH) as admitted:
        yield admitted and not os.path.lexists(root / "release-pending")


def accepting_writes(root):
    with dispatching(root) as admitted:
        return admitted


@contextmanager
def writing_request(root):
    """Register before checking admission so a publisher can drain pre-existing writes."""
    with _lock(root / "writers.lock", fcntl.LOCK_SH) as registered:
        yield registered and accepting_writes(root)
