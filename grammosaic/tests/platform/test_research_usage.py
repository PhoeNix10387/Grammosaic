import asyncio
import json
import threading

import pytest
from sqlalchemy import text

from grammosaic.assistant.tasks import usage as accounting
from grammosaic.assistant.tasks.execution import LoggedClient, ResearchModelSlots
from grammosaic.platform.database import Database


def test_receipt_uses_actual_split_and_counts_output_once():
    assert (
        accounting.weighted_receipt(
            {},
            {
                "input_tokens": 120,
                "output_tokens": 7,
                "input_tokens_details": {"cached_tokens": 115},
                "output_tokens_details": {"reasoning_tokens": 6},
            },
        )
        == 33
    )
    assert accounting.weighted_receipt({"cache_miss_tokens": 5, "output_tokens": 7}, {}) == 33
    assert accounting.weighted_receipt({"input_tokens": 120, "output_tokens": 7}, {}) is None
    assert (
        accounting.weighted_receipt(
            {"input_tokens": 5, "cache_miss_tokens": 8, "output_tokens": 7}, {}
        )
        is None
    )


def test_same_research_serializes_calls_without_enforcing_totals(tmp_path):
    db = Database("sqlite+pysqlite:///" + str(tmp_path / "events.sqlite"))
    with db.session() as s:
        s.execute(text("create table workspace_tasks(id text primary key,research_id text)"))
        s.execute(
            text(
                "create table workspace_task_events"
                "(id integer primary key, task_id text,generation integer default 1,payload json)"
            )
        )
        s.execute(
            text("insert into workspace_tasks values ('main','a'),('review','a'),('other','b')")
        )
        s.commit()

    def journal(tid, kind, data):
        with db.session() as s:
            s.execute(
                text("insert into workspace_task_events(task_id,payload) values (:t,:p)"),
                {"t": tid, "p": json.dumps({"kind": kind, "data": data})},
            )
            s.commit()
        return True

    # Late and incomplete billed replies still count; errors without a receipt do not.
    journal(
        "main", "late_model_completed",
        {"metrics": {"cache_miss_tokens": 10_000_000, "output_tokens": 1}},
    )
    journal(
        "review",
        "model_failed",
        {"metrics": {"response_id": "failed", "cache_miss_tokens": 2, "output_tokens": 0}},
    )
    journal("main", "model_failed", {"outcome": "not_sent"})
    calls = []
    running = False

    class Provider:
        async def respond(self, **kwargs):
            nonlocal running
            assert not running
            running = True
            calls.append(kwargs["name"])
            await asyncio.sleep(0.05)
            running = False
            return {
                "usage": {
                    "input_tokens": 3,
                    "input_tokens_details": {"cached_tokens": 2},
                    "output_tokens": 1,
                }
            }, {}

    def caller(tid, rid):
        return LoggedClient(
            Provider(),
            lambda k, v: journal(tid, k, v),
            threading.Event(),
            slots=ResearchModelSlots(db),
            research_id=rid,
        )

    async def simultaneous():
        await asyncio.gather(
            caller("main", "a").respond(name="main", input=[]),
            caller("review", "a").respond(name="review", input=[]),
        )

    asyncio.run(simultaneous())
    report = accounting.ResearchUsage(db, provider="responses")
    assert sorted(calls) == ["main", "review"]
    assert report.total("a") == (10_000_016, False)
    asyncio.run(caller("review", "a").respond(name="retry", input=[]))
    assert report.total("a") == (10_000_021, False)
    journal("other", "model_completed", {"metrics": {"response_id": "usage-missing"}})
    asyncio.run(caller("other", "b").respond(name="unmetered", input=[]))
    assert len(calls) == 4
    assert report.total("b") == (5, True)


def test_cancel_while_waiting_never_sends_and_other_study_remains_free(tmp_path):
    db = Database("sqlite+pysqlite:///" + str(tmp_path / "locks.sqlite"))
    slots = ResearchModelSlots(db)
    cancelled = threading.Event()
    seen = []

    async def run():
        async with slots.slot("a", threading.Event()):
            async with slots.slot("b", threading.Event()):
                seen.append("b")
            with pytest.raises(RuntimeError, match="stopped before provider dispatch"):
                async with slots.slot("a", cancelled, on_wait=cancelled.set):
                    seen.append("cancelled")
        async with slots.slot("a", threading.Event()):
            seen.append("a")

    asyncio.run(run())
    assert seen == ["b", "a"]


def test_codex_differences_cross_tasks_and_exclude_legacy_usage(tmp_path):
    db = Database("sqlite+pysqlite:///" + str(tmp_path / "events.sqlite"))
    with db.session() as session:
        session.execute(text("create table workspace_tasks(id text primary key,research_id text)"))
        session.execute(text(
            "create table workspace_task_events"
            "(id integer primary key,task_id text,generation integer default 1,payload json)"
        ))
        session.execute(text("insert into workspace_tasks values ('main','r'),('review','r')"))
        session.commit()

    def save(task, metrics, kind="model_completed"):
        return journal(task, kind, {"metrics": metrics})

    def journal(task, kind, data):
        with db.session() as session:
            session.execute(
                text("insert into workspace_task_events(task_id,payload) values (:t,:p)"),
                {"t": task, "p": json.dumps({"kind": kind, "data": data})},
            )
            session.commit()
        return True

    def read():
        return accounting.ResearchUsage(db)

    def cli(thread, total, resumed=True, **flags):
        return {
            "codex_thread_id": thread,
            "codex_resumed": resumed,
            "codex_thread_usage": dict(zip(accounting.CODEX_FIELDS, total, strict=False)),
            **flags,
        }

    ledger = read()
    save("main", {"cache_miss_tokens": 6_000_000, "output_tokens": 1_000_001})
    save("main", cli("original", (9646, 0, 103), resumed=False))
    assert ledger.total("r") == (10058, False)
    save("review", cli("other", (100, 90, 12), resumed=False))
    failed = {"call_id": "same", "metrics": cli(
        "original", (28194, 9472, 1205), codex_turn_id="failed-turn",
    )}
    journal("review", "model_failed", failed)
    before_replay = ledger.total("r")
    journal("review", "late_model_failed", failed)
    journal("review", "late_model_failed", {**failed, "call_id": "echo"})
    assert before_replay == ledger.total("r") == read().total("r")
    assert not before_replay[1]
    save("main", cli("original", (), codex_not_sent=True), "model_failed")
    save("review", cli("original", (53446, 28928, 1473)))
    assert ledger.total("r") == read().total("r") == (30468, False)

    sent = []

    class Provider:
        async def respond(self, **kwargs):
            sent.append(kwargs["name"])
            await asyncio.sleep(0.05)
            return {}, cli("original", (53457, 28929, 1474))

    async def concurrently():
        clients = [
            LoggedClient(Provider(), lambda kind, data, task=task: journal(task, kind, data),
                         threading.Event(), slots=ResearchModelSlots(db), research_id="r")
            for task in ("main", "review")
        ]
        return await asyncio.gather(
            *(client.respond(name="research_step", input=[]) for client in clients),
            return_exceptions=True,
        )

    results = asyncio.run(concurrently())
    assert all(not isinstance(result, Exception) for result in results)
    # Repeated cumulative readings do not duplicate usage.
    assert sent == ["research_step", "research_step"]
    assert ledger.total("r") == read().total("r") == (30482, False)
    # A failed CLI turn can still publish the preceding turn's cumulative
    # reading without setting codex_interrupted. It cannot certify zero use.
    save("main", cli("original", (53457, 28929, 1474)), "model_failed")
    assert ledger.total("r") == read().total("r") == (30482, True)
    save("review", cli("original", (), codex_usage_incomplete=True), "model_failed")
    save("review", cli("original", (70000, 30000, 1500)))
    save("review", cli("original", (71000, 30500, 1500)))
    # The entire interval is measurable even though its individual calls are not.
    assert ledger.total("r") == read().total("r") == (46558, True)


@pytest.mark.parametrize("kind", ["model_failed", "late_model_failed"])
def test_failure_with_an_unchanged_total_leaves_a_gap_until_a_new_reading(kind):
    threads = {}

    def record(tokens, event, **flags):
        return accounting.codex_usage_delta({
            "codex_thread_id": "thread",
            "codex_resumed": bool(threads),
            "codex_thread_usage": dict(zip(accounting.CODEX_FIELDS, tokens, strict=True)),
            **flags,
        }, threads, kind=event)

    assert record((0, 0, 0), kind) is None
    assert record((20, 6, 4), "model_completed").spans_gap
    assert record((20, 6, 4), kind, codex_usage_updates=1) is None
    assert record((20, 6, 4), "model_completed") is None
    interval = record((50, 15, 7), "model_completed")
    assert interval.spans_gap and interval.tokens["cache_miss_tokens"] == 21
    assert record((60, 20, 9), kind).tokens["input_tokens"] == 10
    assert record((60, 20, 9), "model_completed").tokens["input_tokens"] == 0


def test_interrupted_turn_echo_does_not_claim_zero_cost_or_close_a_gap():
    threads = {}

    def record(total, *, interrupted=False):
        return accounting.codex_usage_delta({
            "codex_thread_id": "r", "codex_resumed": bool(threads),
            "codex_thread_usage": dict(zip(accounting.CODEX_FIELDS, total, strict=True)),
            "codex_interrupted": interrupted,
        }, threads)

    last = (640626, 471663, 10511)
    assert record(last).tokens["input_tokens"] == last[0]
    assert record(last).tokens["input_tokens"] == 0
    assert record(last, interrupted=True) is None
    assert record(last) is None
    interval = record((640726, 471730, 10526))
    assert interval.spans_gap
    assert interval.tokens["cache_miss_tokens"] == 33
    assert interval.tokens["output_tokens"] == 15
    confirmed = record((640730, 471730, 10529), interrupted=True)
    assert not confirmed.spans_gap and confirmed.tokens["input_tokens"] == 4


@pytest.mark.parametrize("totals", [(50, 20, 3), (150, 110, 3), (150, 20, 0), (99, 110, 3)])
def test_codex_rejects_inconsistent_counter_differences(totals):
    threads = {}

    def add(values):
        return accounting.codex_usage_delta({
            "codex_thread_id": "t",
            "codex_resumed": bool(threads),
            "codex_thread_usage": dict(zip(accounting.CODEX_FIELDS, values, strict=True)),
        }, threads)

    assert add((100, 20, 2)).tokens["input_tokens"] == 100
    assert add(totals) is None
    interval = add((200, 90, 5))
    assert interval.spans_gap
    assert interval.tokens == {
        "input_tokens": 100, "cache_hit_tokens": 70, "cache_miss_tokens": 30, "output_tokens": 3,
    }
    assert not add((210, 94, 6)).spans_gap
