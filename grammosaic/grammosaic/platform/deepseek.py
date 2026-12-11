from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import ValidationError

logger = logging.getLogger(__name__)

# Task-local progress hook: waiting for capacity is not provider execution.
request_started: ContextVar[Callable[[], None] | None] = ContextVar("request_started", default=None)


def _input_cache_usage(usage: Any) -> tuple[int | None, int | None]:
    """Keep absent cache counts unknown and reject contradictory provider splits."""
    total = getattr(usage, "input_tokens", None)
    standard_hit = getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None)
    provider_hit = getattr(usage, "prompt_cache_hit_tokens", None)
    miss = getattr(usage, "prompt_cache_miss_tokens", None)
    return reported_input_cache(total, standard_hit, provider_hit, miss)


def reported_input_cache(total, standard_hit, provider_hit, miss):
    """Normalize metered input counts from live or persisted provider receipts."""
    counts = (total, standard_hit, provider_hit, miss)
    if any(value is not None and (type(value) is not int or value < 0) for value in counts):
        return None, None
    if standard_hit is not None and provider_hit is not None and standard_hit != provider_hit:
        return None, None
    hit = standard_hit if standard_hit is not None else provider_hit
    if total is not None:
        if any(value is not None and value > total for value in (hit, miss)):
            return None, None
        if hit is not None and miss is not None and hit + miss != total:
            return None, None
        if hit is not None:
            miss = total - hit
        elif miss is not None:
            hit = total - miss
    return hit, miss


def validation_code(error: Exception | None) -> str:
    if isinstance(error, ValidationError) and any(
        item["type"] == "json_invalid" for item in error.errors(include_input=False)
    ):
        return "invalid_json"
    return "invalid_fields"


class DeepSeekResponseError(RuntimeError):
    def __init__(
        self,
        message: str = "DeepSeek request failed",
        *,
        code: str = "provider_error",
        metrics=None,
        invalid_output: str | None = None,
        response_body: bytes | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.metrics = metrics
        self.invalid_output = invalid_output
        self.response_body = response_body


MODEL_INPUT_CHARACTER_LIMIT = 1_000_000
MODEL_INPUT_LIMIT_MESSAGE = "出现预期外异常情况，请联系管理员"


def check_model_input(input, tools=None, schema=None):
    """Reject abnormal request growth; never truncate scientific input."""
    parts = {"input": input, "tools": tools, "schema": schema}
    encoded = {
        key: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        for key, value in parts.items()
    }
    metrics = {key + "_characters": len(value) for key, value in encoded.items()}
    metrics["request_characters"] = len(
        "{" + ",".join(json.dumps(key) + ":" + value for key, value in encoded.items()) + "}"
    )
    metrics["limit_characters"] = MODEL_INPUT_CHARACTER_LIMIT
    if metrics["request_characters"] > MODEL_INPUT_CHARACTER_LIMIT:
        raise DeepSeekResponseError(
            "Model input exceeds character limit", code="model_input_too_large", metrics=metrics
        )
    return metrics


class DeepSeekClient:
    """One configured DeepSeek client shared by the application."""

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        base_url: str,
        concurrency: int = 16,
        user_concurrency: int = 4,
        native_web: bool = False,
    ) -> None:
        self.model = model
        self.native_web = native_web
        self._slots = asyncio.Semaphore(concurrency)
        self._user_concurrency = user_concurrency
        self._user_slots: dict[str, asyncio.Semaphore] = {}
        self._identity_key = api_key.encode() if api_key else None
        self.client = (
            AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                max_retries=2,
                timeout=600,
            )
            if api_key
            else None
        )

    @property
    def available(self) -> bool:
        return self.client is not None

    def declared_tools(self, tools, *, schema=None):
        """Expose server web tools on research calls; structured readers stay local."""
        if not self.native_web or schema is not None or tools is None:
            return tools
        # Keep provider capabilities together before the stable local function list.
        # Mixed-call probes succeeded with this declaration order.
        kinds = ("deepseek_web_search", "deepseek_read_url")
        return [
            next((tool for tool in tools if tool.get("type") == kind), {"type": kind})
            for kind in kinds
        ] + [tool for tool in tools if tool.get("type") not in kinds]

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    @asynccontextmanager
    async def _request_slot(self, owner_id: str):
        queued = time.monotonic()
        slots = self._user_slots.setdefault(owner_id, asyncio.Semaphore(self._user_concurrency))
        # User waiters must not occupy global capacity needed by other users.
        async with slots, self._slots:
            started = time.monotonic()
            queue_ms = int((started - queued) * 1000)

            def elapsed():
                return {"queue_ms": queue_ms, "latency_ms": int((time.monotonic() - started) * 1000)}

            try:
                if callback := request_started.get():
                    callback()
                yield started, queue_ms
            except DeepSeekResponseError as error:
                error.metrics = {**(error.metrics or {}), **elapsed()}
                raise
            except (APITimeoutError, TimeoutError) as error:
                raise DeepSeekResponseError(
                    "DeepSeek timed out", code="provider_timeout", metrics=elapsed()
                ) from error
            except APIConnectionError as error:
                raise DeepSeekResponseError(
                    "DeepSeek connection failed", code="provider_connection", metrics=elapsed()
                ) from error
            except APIStatusError as error:
                code = (
                    "provider_authentication"
                    if error.status_code == 401
                    else "provider_access_denied"
                    if error.status_code == 403
                    else "provider_rate_limit"
                    if error.status_code == 429
                    else (
                        "provider_configuration"
                        if error.status_code in {400, 401, 403, 404}
                        else "provider_error"
                    )
                )
                raise DeepSeekResponseError(
                    f"Model provider rejected request (HTTP {error.status_code})",
                    code=code,
                    metrics={"http_status": error.status_code, **elapsed()},
                ) from error
            finally:
                task = asyncio.current_task()
                logger.info(
                    "DeepSeek timing owner=%s task=%s queue_ms=%s latency_ms=%s",
                    owner_id,
                    task.get_name() if task else None,
                    queue_ms,
                    int((time.monotonic() - started) * 1000),
                )

    async def respond(
        self,
        *,
        owner_id: str,
        input: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        schema: dict[str, Any] | None = None,
        name: str = "research_step",
        thinking: str = "disabled",
        timeout: float = 300,
        max_output_tokens: int = 8192,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return native Responses items, preserving reasoning and tool-call fields."""
        if type(max_output_tokens) is not int or max_output_tokens < 1:
            raise ValueError("max_output_tokens must be a positive integer")
        if self.client is None or self._identity_key is None:
            raise DeepSeekResponseError("DeepSeek is not configured", code="model_unavailable")
        format_metrics = {"model": self.model}
        request: dict[str, Any] = {
            "model": self.model,
            "input": input,
            "max_output_tokens": max_output_tokens,
            "reasoning": {"effort": "none" if thinking == "disabled" else thinking},
            "user": self._user_id(owner_id),
            "timeout": timeout,
        }
        declared = self.declared_tools(tools, schema=schema)
        format_metrics.update(check_model_input(input, declared, schema))
        if declared is not None:
            request["tools"] = declared
        if schema is not None:
            format_metrics.update(
                {
                    "response_format": "json_schema",
                    "schema_name": name,
                    "schema_sha256": hashlib.sha256(
                        json.dumps(schema, sort_keys=True).encode()
                    ).hexdigest(),
                    "format_reason": "native_strict_schema",
                    "schema_retries": 0,
                }
            )
            request["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": name,
                    "strict": True,
                    "schema": schema,
                }
            }
        try:
            async with self._request_slot(owner_id) as (started, queue_ms):
                try:
                    raw = await self.client.responses.with_raw_response.create(**request)
                    response = raw.parse()
                except APIStatusError as exc:
                    if (
                        schema is not None
                        and exc.status_code in {400, 422}
                        and any(
                            k in (str(exc.body) + str(exc)).lower()
                            for k in ("schema", "text.format", "response_format")
                        )
                    ):
                        raise DeepSeekResponseError(
                            (
                                "Provider rejected native JSON Schema; "
                                "no format fallback was attempted"
                            ),
                            code="schema_incompatible",
                            metrics=format_metrics,
                        ) from exc
                    raise
        except DeepSeekResponseError as exc:
            exc.metrics = {**format_metrics, **(exc.metrics or {})}
            raise
        usage = response.usage
        cache_hit_tokens, cache_miss_tokens = _input_cache_usage(usage)
        metrics = {
            **format_metrics,
            "model": response.model,
            "response_id": response.id,
            "status": response.status,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "queue_ms": queue_ms,
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "reasoning_tokens": getattr(
                getattr(usage, "output_tokens_details", None), "reasoning_tokens", None
            ),
            "cache_hit_tokens": cache_hit_tokens,
            "cache_miss_tokens": cache_miss_tokens,
        }
        server_usage = getattr(usage, "server_tool_use", None)
        if server_usage is not None:
            metrics["server_tool_use"] = (
                server_usage.model_dump(exclude_none=True)
                if hasattr(server_usage, "model_dump")
                else server_usage
            )
        logger.info("DeepSeek response name=%s metrics=%s", name, metrics)
        if response.status != "completed":
            reason = getattr(response.incomplete_details, "reason", None)
            raise DeepSeekResponseError(
                "DeepSeek response did not complete",
                code="output_limit"
                if reason == "max_output_tokens"
                else "provider_incomplete"
                if response.status == "incomplete"
                else "provider_failed",
                metrics=metrics,
                response_body=raw.http_response.content if reason == "max_output_tokens" else None,
            )
        # Provider reasoning content can extend SDK unions; retain its actual fields
        # without emitting union-shape warnings for otherwise successful responses.
        return response.model_dump(mode="json", exclude_none=True, warnings=False), metrics

    async def structured(
        self,
        *,
        owner_id: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        name: str,
        thinking: str = "disabled",
        timeout: float = 300,
        max_output_tokens: int = 8192,
    ) -> tuple[str, dict[str, Any]]:
        """Generate visible structured text; domain callers validate its contents."""
        response, metrics = await self.respond(
            owner_id=owner_id,
            input=messages,
            schema=schema,
            name=name,
            thinking=thinking,
            timeout=timeout,
            max_output_tokens=max_output_tokens,
        )
        content = "".join(
            part["text"]
            for item in response.get("output", [])
            if item.get("type") == "message"
            for part in item.get("content", [])
            if part.get("type") == "output_text"
        )
        if not content.strip():
            raise DeepSeekResponseError(
                "DeepSeek returned no structured output text",
                code="empty_provider_response",
                metrics=metrics,
            )
        return content, metrics

    def _user_id(self, owner_id: str) -> str:
        assert self._identity_key is not None
        digest = hmac.new(
            self._identity_key,
            f"grammosaic-user:{owner_id}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return f"gm_{digest[:40]}"
