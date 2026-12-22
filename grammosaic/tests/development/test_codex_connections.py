"""A branch connection can outlive the caller's asyncio loop, never its authorization."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from grammosaic.platform import codex_connections as cli
from grammosaic.platform.codex_web import WebSearch
from grammosaic.research.private_files import pin_cli, remove_tree


@pytest.fixture
def live(tmp_path, monkeypatch):
    started, closed = [], []
    loop_threads = set()

    class Connection:
        process = None

        async def step(
            self, executable, cwd, env, expected, prompt, schema, timeout, *, on_progress, web
        ):
            loop_threads.add(threading.get_ident())
            if self.process is None:
                self.thread = expected or "initial"
                self.process = SimpleNamespace(
                    returncode=None,
                    stdout=SimpleNamespace(at_eof=lambda: False),
                    stdin=SimpleNamespace(is_closing=lambda: False),
                )
                self.number = len(started)
                started.append(self)
            assert self.thread == expected or not expected
            self.web = web
            self.receipt = {
                "codex_thread_id": self.thread,
                "codex_process_reused": expected is not None,
            }
            if on_progress:
                on_progress("accepted")
            if prompt == "pause":
                await asyncio.Event().wait()
            if prompt == "failure":
                raise ValueError("aborted response")
            return self.number, self.receipt

        async def close(self):
            loop_threads.add(threading.get_ident())
            closed.append(self.number)
            self.process = None

    monkeypatch.setattr(cli, "CodexSession", Connection)
    config = SimpleNamespace(runtime_root=tmp_path, cli_scope="development")
    for study in ["one", "two", "three"]:
        for folder in ("codex-surrogate", "cli-state/development/researches"):
            (tmp_path / folder / study).mkdir(parents=True)
    pool = cli.CodexConnections(capacity=2, pin=lambda rid: pin_cli(config, rid))

    def make(study="one", owner="owner"):
        return pool.transport(owner, study)

    async def ask(
        client, expected="initial", *, mode=False, progress=None, prompt="request", proxy=""
    ):
        cwd = tmp_path / "codex-surrogate" / client.key[1]
        home = tmp_path / "cli-state/development/researches" / client.key[1]
        args = (
            "/executable",
            cwd,
            dict(CODEX_HOME=str(home), https_proxy=proxy),
            expected,
            prompt,
            {},
            5,
        )
        return await client.step(*args, on_progress=progress, web=WebSearch(mode, progress))

    try:
        yield pool, make, ask, started, closed
    finally:
        pool.close()
    assert sorted(closed) == list(range(len(started)))
    assert len(loop_threads) == 1 and threading.get_ident() not in loop_threads


def test_only_exact_claims_reuse_across_event_loops(live, tmp_path):
    pool, make, ask, started, closed = live
    notifications = []

    def on_progress(state):
        notifications.append((threading.get_ident(), state))

    for i in range(2):
        client = make()
        serial, metrics = asyncio.run(ask(client, "initial" if i else None, progress=on_progress))
        assert serial == 0 and metrics["codex_branch_reused"] == bool(i)
        asyncio.run(client.release("initial"))
        assert not started[0].web.progress and not started[0].receipt
    assert notifications == [(threading.get_ident(), "accepted")] * 2
    folder = tmp_path / "codex-surrogate/one"
    with pytest.raises(BlockingIOError):
        remove_tree(folder)
    pool.discard("one")
    assert closed == [0]
    remove_tree(folder)
    assert not folder.exists()


@pytest.mark.parametrize(
    "change", ["owner", "study", "branch", "rewrite", "web", "proxy", "died", "auth"]
)
def test_scope_changes_and_exited_processes_never_inherit_live_stdin(live, tmp_path, change):
    pool, make, ask, started, closed = live
    client = make()
    asyncio.run(ask(client))
    asyncio.run(client.release("initial"))
    if change == "died":
        started[0].process.returncode = 1
    if change == "auth":
        (tmp_path / "cli-state/development/researches/one/auth.json").touch()
    client = make("two" if change == "study" else "one", "user2" if change == "owner" else "owner")
    expected = {"branch": "new", "rewrite": None}.get(change, "initial")
    serial, metrics = asyncio.run(
        ask(client, expected, mode=change == "web", proxy="changed" if change == "proxy" else "")
    )
    assert serial == 1 and not metrics["codex_branch_reused"]
    asyncio.run(client.close())


def test_idle_expiry_capacity_shutdown_and_active_withdrawal(live):
    import time

    pool, make, ask, started, closed = live
    for study in ["one", "two", "three"]:
        client = make(study)
        asyncio.run(ask(client))
        asyncio.run(client.release("initial"))
    pool.discard("one")
    assert closed == [0]
    client = make("two")
    asyncio.run(ask(client))
    pool.discard("two")
    asyncio.run(client.release("initial"))
    assert closed == [0, 1]
    pool.idle_seconds = 0.03
    client = make("three")
    asyncio.run(ask(client))
    asyncio.run(client.release("initial"))
    end = time.monotonic() + 2
    while len(closed) < 3 and time.monotonic() < end:
        time.sleep(0.01)
    assert closed == [0, 1, 2]
    pool.close()


def test_cancelled_rpc_closes_on_the_transport_loop_without_sending_twice(live):
    pool, make, ask, started, closed = live

    async def run():
        ready = asyncio.Event()
        client = make()
        rpc = asyncio.create_task(ask(client, progress=lambda *_: ready.set(), prompt="pause"))
        await asyncio.wait_for(ready.wait(), 2)
        rpc.cancel()
        with pytest.raises(asyncio.CancelledError):
            await rpc
        await client.close()
        assert closed == [0]

    asyncio.run(run())
