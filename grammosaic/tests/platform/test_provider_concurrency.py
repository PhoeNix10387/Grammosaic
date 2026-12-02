from __future__ import annotations

import asyncio
from collections import Counter
from types import SimpleNamespace

import httpx
import pytest
from openai import RateLimitError
from openai.types.responses import Response

from grammosaic.platform.deepseek import DeepSeekClient, DeepSeekResponseError


def response():
    return Response.model_construct(
        model="deepseek-flash",
        id="test",
        usage=None,
        status="completed",
        output=[
            {
                "type": "message",
                "id": "message-1",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": '{"ok":true}', "annotations": []}],
            }
        ],
    )


def test_four_users_overlap_and_one_users_waiter_does_not_hold_global_capacity():
    async def check():
        client = DeepSeekClient(
            api_key="test",
            model="deepseek-flash",
            base_url="https://example",
            concurrency=4,
            user_concurrency=1,
        )
        entered = asyncio.Event()
        release = asyncio.Event()
        counts = Counter()
        requests = []

        async def create(**kwargs):
            user = kwargs["user"]
            requests.append(kwargs)
            counts[user] += 1
            assert counts[user] == 1
            if sum(counts.values()) == 4:
                entered.set()
            await release.wait()
            counts[user] -= 1
            return response()

        await client.close()
        client.client = SimpleNamespace(
            responses=SimpleNamespace(create=create),
        )

        async def call(owner):
            messages = [{"role": "user", "content": f"Private request for {owner}"}]
            return await client.structured(
                owner_id=owner, messages=messages, schema={}, name="Test"
            )

        tasks = [asyncio.create_task(call("alice")), asyncio.create_task(call("alice"))]
        tasks.extend(asyncio.create_task(call(owner)) for owner in ("bob", "carol", "dan"))
        await asyncio.wait_for(entered.wait(), 2)
        assert len(requests) == 4
        for request in requests:
            messages = request["input"]
            owner = next(m["content"] for m in messages if m["role"] == "user").split()[-1]
            assert request["user"] == client._user_id(owner)
        release.set()
        await asyncio.gather(*tasks)
        assert len(requests) == 5

    asyncio.run(check())


def test_global_capacity_and_cancelled_waiter_release_slots():
    async def check():
        client = DeepSeekClient(
            api_key="test",
            model="deepseek-flash",
            base_url="https://example",
            concurrency=2,
            user_concurrency=4,
        )
        await client.close()
        entered = asyncio.Event()
        release = asyncio.Event()
        active = peak = calls = 0

        async def create(**kwargs):
            nonlocal active, peak, calls
            calls += 1
            active += 1
            peak = max(peak, active)
            if active == 2:
                entered.set()
            try:
                await release.wait()
                return response()
            finally:
                active -= 1

        client.client = SimpleNamespace(responses=SimpleNamespace(create=create))
        tasks = [
            asyncio.create_task(
                client.structured(owner_id="alice", messages=[], schema={}, name="Test")
            )
            for _ in range(5)
        ]
        await asyncio.wait_for(entered.wait(), 2)
        tasks[-1].cancel()
        tasks[0].cancel()
        await asyncio.gather(tasks[-1], tasks[0], return_exceptions=True)
        release.set()
        await asyncio.gather(*tasks[1:-1])
        await client.structured(owner_id="bob", messages=[], schema={}, name="Test")
        assert peak == 2 and active == 0 and calls == 5

    asyncio.run(check())


def test_provider_rate_limit_is_local_and_capacity_is_reusable():
    async def check():
        client = DeepSeekClient(
            api_key="test",
            model="deepseek-flash",
            base_url="https://example",
            concurrency=1,
            user_concurrency=1,
        )
        await client.close()
        failed = False

        async def create(**kwargs):
            nonlocal failed
            if not failed:
                failed = True
                raise RateLimitError(
                    "rate limited",
                    response=httpx.Response(429, request=httpx.Request("POST", "https://example")),
                    body={},
                )
            return response()

        client.client = SimpleNamespace(
            responses=SimpleNamespace(create=create),
        )

        async def call(owner):
            return await client.structured(owner_id=owner, messages=[], schema={}, name="Test")

        with pytest.raises(DeepSeekResponseError, match="HTTP 429") as caught:
            await call("alice")
        assert caught.value.code == "provider_rate_limit"
        assert caught.value.metrics["http_status"] == 429
        assert caught.value.metrics["latency_ms"] >= 0
        assert caught.value.metrics["queue_ms"] >= 0
        assert "input_tokens" not in caught.value.metrics
        await asyncio.wait_for(call("bob"), 2)

    asyncio.run(check())
