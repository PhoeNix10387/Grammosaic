"""Single-host coordination for the API, publication and workspace maintenance."""

import fcntl
import time
from contextlib import ExitStack, contextmanager

from starlette.responses import JSONResponse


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


class PublishedRequests:
    """Hold admission through body consumption, response and ASGI background work."""

    def __init__(self, app, root):
        self.app = app
        self.root = root

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return

        # Take the writer lock first, then check admission. A publisher waiting
        # for pre-existing writes must never admit more while draining them.
        with _lock(self.root / "writers.lock", fcntl.LOCK_SH) as registered:
            if registered and self._admitting():
                await self.app(scope, receive, send)
                return
        response = JSONResponse(
            {
                "detail": "工作台正在更新，本次操作尚未提交。请稍后重试。",
                "code": "service_updating",
            },
            status_code=503,
            headers={"Retry-After": "5", "Cache-Control": "no-store"},
        )
        await response(scope, receive, send)

    def _admitting(self):
        with _lock(self.root / "admission.lock", fcntl.LOCK_SH) as admitted:
            return admitted
