import asyncio
import json
import threading

import pytest
from sqlalchemy import text

from grammosaic.assistant.tasks import usage as accounting
from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.platform.database import Database
from grammosaic.platform.deepseek import DeepSeekResponseError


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


def test_same_research_stops_concurrent_reader_after_crossing_even_after_restart(
    tmp_path, monkeypatch
):
    db = Database("sqlite+pysqlite:///" + str(tmp_path / "events.sqlite"))
    with db.session() as s:
        s.execute(text("create table workspace_tasks(id text primary key,research_id text)"))
        s.execute(
            text(
                "create table workspace_task_events"
                "(id integer primary key, task_id text,payload json)"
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
        "main", "late_model_completed", {"metrics": {"cache_miss_tokens": 2, "output_tokens": 1}}
    )
    journal(
        "review",
        "model_failed",
        {"metrics": {"response_id": "failed", "cache_miss_tokens": 2, "output_tokens": 0}},
    )
    journal("main", "model_failed", {"outcome": "not_sent"})
    monkeypatch.setattr(accounting, "RESEARCH_TOKEN_LIMIT", 10)
    calls = []

    class Provider:
        async def respond(self, **kwargs):
            calls.append(kwargs["name"])
            await asyncio.sleep(0.05)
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
            usage=accounting.ResearchUsage(db),
            research_id=rid,
        )

    monkeypatch.setattr(accounting, "RESEARCH_TOKEN_LIMIT", 8)
    with pytest.raises(DeepSeekResponseError, match="limit"):
        asyncio.run(caller("main", "a").respond(name="already-at-limit", input=[]))
    assert calls == []
    monkeypatch.setattr(accounting, "RESEARCH_TOKEN_LIMIT", 10)

    async def simultaneous():
        results = await asyncio.gather(
            caller("main", "a").respond(name="main", input=[]),
            caller("review", "a").respond(name="review", input=[]),
            return_exceptions=True,
        )
        assert all(
            isinstance(r, DeepSeekResponseError) and r.code == "research_token_limit"
            for r in results
        )

    asyncio.run(simultaneous())
    assert len(calls) == 1 and accounting.ResearchUsage(db).total("a") == (13, False)
    with pytest.raises(DeepSeekResponseError, match="limit"):
        asyncio.run(caller("review", "a").respond(name="retry", input=[]))
    asyncio.run(caller("other", "b").respond(name="other", input=[]))
    assert len(calls) == 2
    journal("other", "model_completed", {"metrics": {"response_id": "usage-missing"}})
    with pytest.raises(DeepSeekResponseError, match="Incomplete provider usage"):
        asyncio.run(caller("other", "b").respond(name="unmetered", input=[]))
    assert len(calls) == 2
