"""Short-lived CLI connections. The durable branch claim always comes first."""

import asyncio
import logging
import os
import threading
from collections import OrderedDict
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path

from grammosaic.platform.codex_session import MODEL, REASONING_EFFORT, CodexSession
from grammosaic.platform.codex_web import WebSearch

log = logging.getLogger(__name__)


def _stamp(path, *, directory=False):
    try:
        s = os.stat(path)
    except OSError:
        return None
    if directory:
        return s.st_dev, s.st_ino
    return s.st_dev, s.st_ino, s.st_mtime_ns, s.st_size


def _scope(executable, cwd, env, mode):
    home = Path(env["CODEX_HOME"])
    return (
        MODEL,
        REASONING_EFFORT,
        mode,
        executable,
        _stamp(executable),
        cwd,
        _stamp(cwd, directory=True),
        home,
        _stamp(home, directory=True),
        _stamp(home / "auth.json"),
        _stamp(home / "config.toml"),
        sha256(repr(sorted(env.items())).encode()).digest(),
    )


def _alive(session):
    process = session.process
    return (
        process is not None
        and process.returncode is None
        and not process.stdin.is_closing()
        and not process.stdout.at_eof()
    )


class CodexConnections:
    """One service-owned event loop keeps stdio alive between task event loops.

    Only an unclaimed transport can be evicted. The cache has at most one
    idle process per study. No prompt, workbench client or permission travels
    through the cache. A newly authorized task must claim its saved thread.
    """

    def __init__(self, *, idle_seconds=120, capacity=4, pin=None):
        self.idle_seconds = idle_seconds
        self.capacity = capacity
        self.pin = pin
        self._lock = threading.Lock()
        self._loop = None
        self._closed = False
        self._idle = OrderedDict()
        self._leased = set()
        self._closing = set()

    def transport(self, owner, study):
        return _Transport(self, (owner, study))

    def _submit(self, coro):
        with self._lock:
            if self._closed:
                coro.close()
                raise RuntimeError("CLI connection manager closed")
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(
                    target=self._loop.run_forever, name="research-cli", daemon=True
                )
                self._thread.start()
            return asyncio.run_coroutine_threadsafe(coro, self._loop)

    async def call(self, coro):
        return await asyncio.wrap_future(self._submit(coro))

    def _evict(self, key):
        parked = self._idle.pop(key, None)
        if parked:
            parked.expiry.cancel()
            future = asyncio.create_task(parked.retire())
            self._closing.add(future)
            future.add_done_callback(self._closing.discard)
            return future

    async def _discard(self, study=None):
        for item in self._leased:
            if study is None or item.key[1] == study:
                item.withdrawn = True
        for key in list(self._idle):
            if study is None or key[1] == study:
                self._evict(key)
        if self._closing:
            await asyncio.gather(*self._closing)

    def discard(self, study):
        if self._loop is not None and not self._closed:
            self._submit(self._discard(study)).result()

    def close(self):
        # Called after the task queue has drained.
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if self._loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._discard(), self._loop).result()
            finally:
                self._loop.call_soon_threadsafe(self._loop.stop)
                self._thread.join()
                self._loop.close()


class _Transport:
    """A lease owned by one task. Only the stdio connection can be handed on."""

    def __init__(self, pool, key):
        self.pool = pool
        self.key = key
        self.session = None
        self.scope = None
        self.withdrawn = False
        self.holds = ExitStack()
        self.receipt = {"codex_not_sent": True}

    async def step(
        self, executable, cwd, env, expected, prompt, schema, timeout, *,
        on_progress, web, **turn_options,
    ):
        # Progress and any resulting storage writes stay on the caller's task
        # loop. One busy study must not stall another CLI's stdout reader.
        caller = asyncio.get_running_loop()

        def progress(*args):
            caller.call_soon_threadsafe(on_progress, *args)

        notify = progress if on_progress else None
        web.progress = notify
        return await self.pool.call(
            self._step(
                executable, cwd, env, expected, prompt, schema, timeout, notify, web, turn_options,
            )
        )

    async def _step(
        self, executable, cwd, env, expected, prompt, schema, timeout, notify, web, turn_options,
    ):
        scope = (_scope(executable, cwd, env, web.mode), turn_options.get("native") is not None)
        reused = False
        self.receipt = {"codex_not_sent": True}
        if self.session and (
            not _alive(self.session) or self.scope != scope or self.session.thread != expected
        ):
            await self._close()
        if self.session is None:
            self.pool._leased.add(self)
            self.scope = scope
            parked = self.pool._idle.pop(self.key, None)
            if parked:
                parked.expiry.cancel()
                if (
                    expected
                    and parked.session.thread == expected
                    and parked.scope == scope
                    and _alive(parked.session)
                ):
                    # The new task already holds the research's directory locks.
                    self.session, parked.session = parked.session, None
                    parked.holds.close()
                    reused = True
                else:
                    await parked.retire()
            if self.session is None:
                self.session = CodexSession()
        try:
            body, receipt = await self.session.step(
                executable, cwd, env, expected, prompt, schema, timeout,
                on_progress=notify, web=web, **turn_options,
            )
            receipt["codex_branch_reused"] = reused
            return body, receipt
        finally:
            self.receipt = dict(getattr(self.session, "receipt", self.receipt))

    async def _close(self):
        self.pool._leased.discard(self)
        session, self.session = self.session, None
        if session:
            await session.close()

    async def retire(self):
        try:
            await self._close()
        except Exception:
            log.warning("Could not close an idle CLI process", exc_info=True)
        finally:
            self.holds.close()

    async def close(self):
        if self.session is not None or self.scope is not None:
            await self.pool.call(self._close())

    async def release(self, thread_id):
        if self.session is not None:
            await self.pool.call(self._park(thread_id))

    async def _park(self, thread_id):
        self.pool._leased.discard(self)
        if (
            self.withdrawn
            or not thread_id
            or self.session.thread != thread_id
            or not _alive(self.session)
            or self.pool.capacity < 1
        ):
            await self._close()
            return
        parked = _Transport(self.pool, self.key)
        if self.pool.pin:
            try:
                parked.holds.enter_context(self.pool.pin(self.key[1]))
            except OSError:
                await self._close()
                return
        # Do not retain callback closures, task data, web results or receipts.
        parked.session, self.session = self.session, None
        parked.scope = self.scope
        parked.session.web = WebSearch(parked.session.web.enabled)
        parked.session.receipt = {}
        self.pool._evict(self.key)
        while len(self.pool._idle) >= self.pool.capacity:
            self.pool._evict(next(iter(self.pool._idle)))
        self.pool._idle[self.key] = parked
        parked.expiry = asyncio.get_running_loop().call_later(
            self.pool.idle_seconds, self.pool._evict, self.key
        )
