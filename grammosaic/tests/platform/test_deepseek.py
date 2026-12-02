from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from grammosaic.platform.deepseek import DeepSeekClient, DeepSeekResponseError


def structured_response(**changes):
    from openai._models import construct_type
    from openai.types.responses import Response

    values = {
        "id": "response-1",
        "model": "deepseek-v4-pro",
        "status": "completed",
        "output_text": '{"sources":[]}',
        "usage": None,
        "incomplete_details": None,
        **changes,
    }
    text = values.pop("output_text")
    values.setdefault(
        "output",
        [
            {
                "type": "message",
                "id": "message-1",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
    )
    # Match the SDK response parser, which preserves provider extensions.
    return construct_type(
        type_=Response,
        value={
            "created_at": 1,
            "object": "response",
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            **values,
        },
    )


@pytest.mark.parametrize("thinking,effort", [("disabled", "none"), ("low", "low")])
def test_structured_request_uses_schema_identity_and_explicit_thinking(thinking, effort):
    client = DeepSeekClient(api_key="secret", model="deepseek-v4-pro", base_url="https://example")
    create = AsyncMock(return_value=structured_response())
    client.client = SimpleNamespace(responses=SimpleNamespace(create=create))
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    content, metrics = asyncio.run(
        client.structured(
            owner_id="alice",
            messages=[{"role": "user", "content": "Review"}],
            schema=schema,
            name="Review",
            thinking=thinking,
            max_output_tokens=4096,
        )
    )
    request = create.call_args.kwargs
    assert request["text"]["format"] == {
        "type": "json_schema",
        "name": "Review",
        "strict": True,
        "schema": schema,
    }
    assert create.call_count == 1
    assert metrics["schema_retries"] == 0
    assert metrics["format_reason"] == "native_strict_schema"
    assert request["input"] == [{"role": "user", "content": "Review"}]
    assert request["reasoning"] == {"effort": effort}
    assert request["user"] == client._user_id("alice")
    assert request["max_output_tokens"] == 4096
    assert content == '{"sources":[]}'
    assert metrics["cache_hit_tokens"] is None
    assert metrics["cache_miss_tokens"] is None


@pytest.mark.parametrize(
    "usage,expected",
    [
        (None, (None, None)),
        ({"input_tokens": 100}, (None, None)),
        ({"input_tokens": 0}, (None, None)),
        ({"input_tokens": 100, "input_tokens_details": {"cached_tokens": 0}}, (0, 100)),
        ({"input_tokens": 100, "input_tokens_details": {"cached_tokens": 40}}, (40, 60)),
        ({"input_tokens": 100, "input_tokens_details": {"cached_tokens": 100}}, (100, 0)),
        ({"input_tokens_details": {"cached_tokens": 40}}, (40, None)),
        ({"input_tokens": 100, "prompt_cache_hit_tokens": 40}, (40, 60)),
        ({"input_tokens": 100, "prompt_cache_miss_tokens": 60}, (40, 60)),
        ({"prompt_cache_hit_tokens": 40, "prompt_cache_miss_tokens": 60}, (40, 60)),
        ({"prompt_cache_miss_tokens": 60}, (None, 60)),
        (
            {
                "input_tokens": 100,
                "input_tokens_details": {"cached_tokens": 40},
                "prompt_cache_hit_tokens": 40,
                "prompt_cache_miss_tokens": 60,
            },
            (40, 60),
        ),
        ({"input_tokens": 100, "input_tokens_details": {"cached_tokens": 101}}, (None, None)),
        ({"input_tokens": 100, "input_tokens_details": {"cached_tokens": -1}}, (None, None)),
        ({"input_tokens": 100, "input_tokens_details": {"cached_tokens": True}}, (None, None)),
        ({"input_tokens": 100, "prompt_cache_hit_tokens": "40"}, (None, None)),
        ({"input_tokens": 100, "prompt_cache_hit_tokens": 1.5}, (None, None)),
        ({"input_tokens": 100, "prompt_cache_miss_tokens": 101}, (None, None)),
        (
            {
                "input_tokens": 100,
                "input_tokens_details": {"cached_tokens": 40},
                "prompt_cache_hit_tokens": 50,
            },
            (None, None),
        ),
        (
            {"input_tokens": 100, "prompt_cache_hit_tokens": 40, "prompt_cache_miss_tokens": 50},
            (None, None),
        ),
    ],
)
def test_native_response_cache_usage_preserves_unknown_and_checks_split(usage, expected):
    client = DeepSeekClient(api_key="secret", model="configured-model", base_url="https://example")
    response = structured_response(usage=usage)
    client.client = SimpleNamespace(
        responses=SimpleNamespace(create=AsyncMock(return_value=response))
    )
    result, metrics = asyncio.run(client.respond(owner_id="alice", input=[]))
    assert (metrics["cache_hit_tokens"], metrics["cache_miss_tokens"]) == expected
    assert metrics["input_tokens"] == (usage or {}).get("input_tokens")
    assert result.get("usage") == usage


def test_incomplete_response_keeps_cache_usage():
    client = DeepSeekClient(api_key="secret", model="configured-model", base_url="https://example")
    client.client = SimpleNamespace(
        responses=SimpleNamespace(
            create=AsyncMock(
                return_value=structured_response(
                    status="incomplete",
                    incomplete_details={"reason": "max_output_tokens"},
                    usage={"input_tokens": 100, "input_tokens_details": {"cached_tokens": 40}},
                )
            )
        )
    )
    with pytest.raises(DeepSeekResponseError) as caught:
        asyncio.run(client.respond(owner_id="alice", input=[]))
    assert caught.value.metrics["cache_hit_tokens"] == 40
    assert caught.value.metrics["cache_miss_tokens"] == 60


@pytest.mark.parametrize(
    "response,code",
    [
        (
            structured_response(
                status="incomplete", incomplete_details={"reason": "max_output_tokens"}
            ),
            "output_limit",
        ),
        (structured_response(status="failed"), "provider_failed"),
        (structured_response(output_text="  "), "empty_provider_response"),
    ],
)
def test_structured_response_never_accepts_empty_or_incomplete_output(response, code):
    client = DeepSeekClient(api_key="secret", model="deepseek-v4-pro", base_url="https://example")
    client.client = SimpleNamespace(
        responses=SimpleNamespace(create=AsyncMock(return_value=response))
    )
    with pytest.raises(DeepSeekResponseError) as error:
        asyncio.run(client.structured(owner_id="alice", messages=[], schema={}, name="Review"))
    assert error.value.code == code
    assert error.value.metrics["status"] == response.status


def test_schema_rejection_does_not_fallback():
    import httpx
    from openai import BadRequestError

    error = BadRequestError(
        "This response_format type is unavailable now.",
        response=httpx.Response(400, request=httpx.Request("POST", "https://example/responses")),
        body=None,
    )
    client = DeepSeekClient(
        api_key="secret", model="DeepSeek-V4.1-Flash", base_url="https://example"
    )
    create = AsyncMock(side_effect=error)
    client.client = SimpleNamespace(responses=SimpleNamespace(create=create))
    with pytest.raises(DeepSeekResponseError):
        asyncio.run(client.structured(owner_id="alice", messages=[], schema={}, name="Review"))
    assert create.call_count == 1
    assert create.call_args.kwargs["text"]["format"]["type"] == "json_schema"


@pytest.mark.parametrize(
    "status,code", [(401, "provider_authentication"), (403, "provider_access_denied")]
)
def test_provider_access_error_keeps_status_without_exposing_response_body(status, code):
    import httpx
    from openai import APIStatusError

    error = APIStatusError(
        "private provider body",
        response=httpx.Response(status, request=httpx.Request("POST", "https://example/responses")),
        body={"error": {"message": "private provider body"}},
    )
    client = DeepSeekClient(api_key="secret", model="configured-model", base_url="https://example")
    create = AsyncMock(side_effect=error)
    client.client = SimpleNamespace(responses=SimpleNamespace(create=create))
    with pytest.raises(DeepSeekResponseError) as caught:
        asyncio.run(client.respond(owner_id="alice", input=[]))
    assert caught.value.code == code
    from grammosaic.platform.deepseek import check_model_input

    metrics = dict(caught.value.metrics)
    assert metrics.pop("queue_ms") >= 0
    assert metrics.pop("latency_ms") >= 0
    assert metrics == {
        "model": "configured-model",
        "http_status": status,
        **check_model_input([]),
    }
    assert "private provider body" not in str(caught.value)
    assert create.call_count == 1


@pytest.mark.parametrize(
    "output",
    [
        [
            {
                "type": "reasoning",
                "id": "reasoning-1",
                "summary": [],
                "encrypted_content": "opaque",
                "provider_extra": {"signature": "preserve"},
            }
        ],
        [
            {
                "type": "function_call",
                "id": "function-1",
                "call_id": "call-1",
                "name": "read_material",
                "arguments": '{"id":"material-1"}',
            }
        ],
        [
            {
                "type": "message",
                "id": "message-1",
                "role": "assistant",
                "status": "completed",
                "content": [],
            }
        ],
        [],
    ],
)
def test_native_response_preserves_items_without_visible_text(output):
    client = DeepSeekClient(api_key="secret", model="deepseek-v4-pro", base_url="https://example")
    response = structured_response(output=output)
    create = AsyncMock(return_value=response)
    client.client = SimpleNamespace(responses=SimpleNamespace(create=create))
    inputs = [{"type": "function_call_output", "call_id": "previous-call", "output": "data"}]
    tools = [{"type": "function", "name": "read_material", "parameters": {"type": "object"}}]
    result, metrics = asyncio.run(client.respond(owner_id="alice", input=inputs, tools=tools))
    assert result["output"] == output
    assert metrics["response_id"] == "response-1"
    request = create.call_args.kwargs
    assert request["input"] == inputs
    assert request["tools"] == tools
    assert "text" not in request
    assert request["reasoning"] == {"effort": "none"}


def test_native_request_omits_tools_unless_supplied():
    client = DeepSeekClient(api_key="secret", model="deepseek-v4-pro", base_url="https://example")
    create = AsyncMock(return_value=structured_response())
    client.client = SimpleNamespace(responses=SimpleNamespace(create=create))
    asyncio.run(client.respond(owner_id="alice", input=[]))
    assert "tools" not in create.call_args.kwargs


def test_structured_ignores_reasoning_and_function_arguments():
    client = DeepSeekClient(api_key="secret", model="deepseek-v4-pro", base_url="https://example")
    response = structured_response(
        output=[
            {"type": "reasoning", "id": "r1", "summary": [], "text": '{"hidden":true}'},
            {"type": "function_call", "call_id": "c1", "name": "read", "arguments": "{}"},
        ]
    )
    client.client = SimpleNamespace(
        responses=SimpleNamespace(create=AsyncMock(return_value=response))
    )
    with pytest.raises(DeepSeekResponseError) as error:
        asyncio.run(client.structured(owner_id="alice", messages=[], schema={}, name="Review"))
    assert error.value.code == "empty_provider_response"


def test_native_provider_reasoning_content_round_trips_without_serialization_warnings():
    import warnings

    import httpx
    from openai import AsyncOpenAI

    output = [
        {
            "type": "reasoning",
            "id": "reasoning-1",
            "summary": [],
            "content": [{"type": "output_text", "text": "Synthetic provider reasoning"}],
            "provider_extra": {"signature": "preserve"},
        }
    ]
    payload = {
        "id": "response-1",
        "model": "deepseek-v4-pro",
        "status": "completed",
        "created_at": 1,
        "object": "response",
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "output": output,
    }

    async def exercise():
        client = DeepSeekClient(api_key=None, model="deepseek-v4-pro", base_url="https://example")
        client._identity_key = b"synthetic-test-key"
        client.client = AsyncOpenAI(
            api_key="synthetic-test-key",
            base_url="https://example",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
            ),
        )
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                result, _ = await client.respond(owner_id="alice", input=[])
            assert not caught
            assert result["output"] == output
        finally:
            await client.close()

    asyncio.run(exercise())


def test_native_web_declarations_preserve_functions_and_structured_requests():
    client = DeepSeekClient(
        api_key="secret", model="deepseek-flash", base_url="https://example", native_web=True
    )
    functions = [{"type": "function", "name": "read_saved_result"}]
    assert (
        client.declared_tools(functions)
        == [
            {"type": "deepseek_web_search"},
            {"type": "deepseek_read_url"},
        ]
        + functions
    )
    assert functions == [{"type": "function", "name": "read_saved_result"}]
    assert client.declared_tools(client.declared_tools(functions)) == client.declared_tools(
        functions
    )
    assert client.declared_tools(functions, schema={}) == functions
    assert client.declared_tools(None) is None


def test_native_web_output_and_billing_survive_sdk_roundtrip():
    web = {
        "type": "web_search_call",
        "id": "web-1",
        "status": "completed",
        "kind": "read_link",
        "action": {"type": "open_page", "url": "https://example.com"},
        "page": {"url": "https://example.com", "title": "Example"},
        "signature": "opaque:keep-exact",
    }
    message = {
        "type": "message",
        "id": "answer-1",
        "role": "assistant",
        "status": "completed",
        "content": [
            {
                "type": "output_text",
                "text": "Example",
                "annotations": [
                    {
                        "type": "url_citation",
                        "url": "https://example.com",
                        "title": "Example",
                        "start_index": 0,
                        "end_index": 7,
                    }
                ],
            }
        ],
    }
    usage = {
        "input_tokens": 100,
        "input_tokens_details": {"cached_tokens": 40},
        "output_tokens": 10,
        "server_tool_use": {"tool_search": 1, "tool_fetch": 1, "tool_image_search": 0},
    }
    client = DeepSeekClient(
        api_key="secret", model="deepseek-flash", base_url="https://example", native_web=True
    )
    create = AsyncMock(return_value=structured_response(output=[web, message], usage=usage))
    client.client = SimpleNamespace(responses=SimpleNamespace(create=create))
    result, metrics = asyncio.run(
        client.respond(owner_id="alice", input=[], tools=[], thinking="high")
    )
    assert create.call_args.kwargs["tools"] == client.declared_tools([])
    assert result["output"][0]["signature"] == web["signature"]
    assert result["output"][0]["page"] == web["page"]
    assert result["output"][1]["content"][0]["annotations"] == message["content"][0]["annotations"]
    assert metrics["server_tool_use"] == usage["server_tool_use"]
    assert (metrics["cache_hit_tokens"], metrics["cache_miss_tokens"]) == (40, 60)


def test_web_capability_is_off_for_paratera_and_can_be_disabled():
    from grammosaic.config import ResourceConfig

    assert ResourceConfig(
        _env_file=None, model_provider="deepseek", deepseek_native_web=True
    ).model_native_web
    assert not ResourceConfig(
        _env_file=None, model_provider="paratera", deepseek_native_web=True
    ).model_native_web
    assert not ResourceConfig(
        _env_file=None, model_provider="deepseek", deepseek_native_web=False
    ).model_native_web
