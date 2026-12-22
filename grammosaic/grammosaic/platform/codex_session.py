"""A branch-bound stdio connection to Codex. Only Grammosaic dispatches research tools."""

import asyncio
import json
import os
import signal
from collections import deque
from time import monotonic
from uuid import UUID

from grammosaic.platform.codex_web import WebSearch
from grammosaic.platform.model_requests import ModelResponseError

# One policy for thread creation, resumption and every turn, including retries.
MODEL = "gpt-6.3-astra"
REASONING_EFFORT = "high"

_USAGE_FIELDS = {
    "inputTokens": "input_tokens", "cachedInputTokens": "cached_input_tokens",
    "cacheWriteInputTokens": "cache_write_input_tokens", "outputTokens": "output_tokens",
    "reasoningOutputTokens": "reasoning_output_tokens",
}
_RESPONSE_DELTAS = {
    "item/agentMessage/delta", "item/reasoning/summaryTextDelta", "item/reasoning/textDelta",
}
# Only activity of the accepted turn can advance its progress clock. A CLI
# health check is a local read, never another turn or evidence of new work.
_ACTIVITY_INTERVAL = 30
_QUIET_INTERVAL = 60
_STATUS_TIMEOUT = 30
_IDLE_GRACE = 5


def cli_permissions(web):
    """Both CLI transports may use public retrieval, never local execution."""
    disabled = ("shell_tool", "multi_agent", "plugins", "apps", "image_generation",
                "view_image", "hooks", "memories")
    return [
        *(arg for feature in disabled for arg in ("--disable", feature)),
        "--enable", "skip_host_skill_discovery", "-c", "project_doc_max_bytes=0",
        "-c", 'approval_policy="never"', "-c", f'web_search="{web.mode}"',
    ]


def codex_failure_code(error, *, resuming=False):
    if isinstance(error, dict):
        detail = error.get("data")
        info = error.get("codexErrorInfo") or (
            detail.get("codexErrorInfo") if isinstance(detail, dict) else None
        )
        kind = next(iter(info), None) if isinstance(info, dict) else info
        if kind == "unauthorized":
            return "provider_authentication"
        if kind == "rateLimitExceeded":
            return "provider_rate_limit"
        if kind in {"usageLimitExceeded", "sessionBudgetExceeded", "apiKeySpendLimitExceeded",
                    "projectSpendLimitExceeded", "organizationSpendLimitExceeded"}:
            return "provider_usage_limit"
        if kind in {"serverOverloaded", "flexUnavailable", "policyCapacityUnavailable"}:
            return "provider_overloaded"
        if kind in {"httpConnectionFailed", "responseStreamConnectionFailed",
                    "responseStreamDisconnected", "responseTooManyFailedAttempts"}:
            return "provider_connection"
        if kind == "modelNotFound":
            return "model_unavailable"
    message = str(error).lower()
    if resuming and any(s in message for s in (
        "no rollout found", "rollout not found", "thread not found", "no session found",
        "failed to load rollout",
    )):
        return "conversation_not_found"
    elif "unauthorized" in message or "not logged in" in message:
        return "provider_authentication"
    elif "timed out" in message:
        return "provider_timeout"
    return "provider_error"


def _failure(error, *, resuming=False):
    return ModelResponseError("Codex could not complete the requested operation",
                                 code=codex_failure_code(error, resuming=resuming))


class CodexSession:
    def __init__(self):
        self.process = None
        self.thread = None
        self.request_id = 0
        self._retired_checks: set[int] = set()
        self.web = WebSearch()

    def reset_receipt(self, expected):
        self.receipt = {
            "codex_thread_id": expected, "codex_resumed": bool(expected),
            "codex_transport": "app-server", "codex_thread_usage": {},
            "codex_not_sent": True,
        }

    async def close(self):
        proc, self.process, self.thread = self.process, None, None
        self._retired_checks.clear()
        if proc is None:
            return
        try:
            async with asyncio.timeout(2):
                await proc.communicate()
        except (TimeoutError, BrokenPipeError, ConnectionResetError):
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            await proc.communicate()

    async def _send(self, msg):
        self.process.stdin.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
        await self.process.stdin.drain()

    async def _read(self):
        raw = await self.process.stdout.readline()
        if not raw:
            raise _failure("CLI closed its connection")
        event = json.loads(raw)
        if "id" in event and "method" in event:
            raise _failure("Unexpected native request")
        return event

    async def _receive(self):
        # Real activity can overtake a local status query. Only its specific
        # late reply can be ignored, including during the next turn/start.
        while True:
            msg = await self._read()
            if msg.get("id") not in self._retired_checks:
                return msg
            self._retired_checks.remove(msg["id"])

    async def _request(self, method, params):
        self.request_id += 1
        await self._send({"id": self.request_id, "method": method, "params": params})
        return self.request_id

    async def _rpc(self, method, params, *, early=None):
        request = await self._request(method, params)
        while True:
            msg = await self._receive()
            if "id" in msg:
                if msg["id"] != request or "error" in msg:
                    raise _failure(msg.get("error"), resuming=method == "thread/resume")
                return msg["result"]
            if early is not None and msg.get("method") in {
                "error", "item/started", "item/completed", "thread/tokenUsage/updated",
                "turn/completed", "thread/compacted",
                *_RESPONSE_DELTAS,
            }:
                early.append(msg)

    async def _start(self, executable, cwd, env, expected, prompt, schema, early):
        opened = monotonic()
        reused = self.process is not None
        if not reused:
            cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.process = await asyncio.create_subprocess_exec(
                executable, "app-server", "--stdio", *cli_permissions(self.web),
                cwd=cwd, env=env, start_new_session=True, limit=4_000_000,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await self._rpc("initialize", {
                "clientInfo": {"name": "grammosaic", "version": "1"},
                "capabilities": {"experimentalApi": True},
            })
            await self._send({"method": "initialized"})
            params = {"model": MODEL, "modelProvider": "openai", "cwd": str(cwd),
                      "config": {"model_reasoning_effort": REASONING_EFFORT, "web_search": self.web.mode},
                      "sandbox": "read-only", "approvalPolicy": "never"}
            # App-server merges TOML tables, so setting mcp_servers={} would retain
            # personal MCP servers. Disable each configured server before loading a thread.
            config = await self._rpc("config/read", {"cwd": str(cwd), "includeLayers": False})
            servers = config["config"].get("mcp_servers") or {}
            if servers:
                params["config"]["mcp_servers"] = {name: {"enabled": False} for name in servers}
            if expected:
                response = await self._rpc("thread/resume", {**params, "threadId": expected, "excludeTurns": True})
            else:
                response = await self._rpc("thread/start", params)
            if response.get("model", MODEL) != MODEL:
                raise ModelResponseError("Codex selected another model", code="model_unavailable")
            self.thread = str(UUID(response["thread"]["id"]))
        if (expected or reused) and self.thread != expected:
            raise _failure("Thread identity mismatch")

        self.receipt.update(codex_thread_id=self.thread, codex_process_reused=reused,
                            codex_usage_incomplete=True)
        self.receipt.pop("codex_not_sent")
        self.receipt["codex_prepare_ms"] = round((monotonic() - opened) * 1000)
        started = await self._rpc("turn/start", {
            "threadId": self.thread, "input": [{"type": "text", "text": prompt, "text_elements": []}],
            "model": MODEL, "effort": REASONING_EFFORT, "outputSchema": schema,
        }, early=early)
        return started["turn"]["id"]

    async def step(self, executable, cwd, env, expected, prompt, schema, timeout=300,
                   *, on_progress=None, web=None):
        current = web or WebSearch()
        if self.process is not None and self.web.mode != current.mode:
            # The setting belongs to the CLI connection. Resume the same thread
            # with the new permissions, even for a temporary structured-only step.
            await self.close()
        self.web = current
        self.reset_receipt(expected)
        self.receipt["codex_prompt_characters"] = len(prompt)
        early = deque()
        opening = monotonic()
        async with asyncio.timeout(timeout):
            turn = await self._start(executable, cwd, env, expected, prompt, schema, early)

        accepted = monotonic()
        self.receipt["codex_accept_ms"] = round((accepted - opening) * 1000)
        if on_progress is not None:
            on_progress("accepted")
        body, _ = await self._completion(turn, early, timeout, on_progress=on_progress)
        self.receipt["codex_turn_ms"] = round((monotonic() - accepted) * 1000)
        return body, dict(self.receipt)

    async def _turn_events(self, turn, early, timeout):
        """Read notifications and local health checks from the same stream."""
        interval = min(timeout, _QUIET_INTERVAL)
        deadline = monotonic() + interval
        check = None
        idle = False
        seen_items = set()
        while True:
            if early:
                event = early.popleft()
            else:
                try:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    async with asyncio.timeout(remaining):
                        event = await self._receive()
                except TimeoutError:
                    if check is not None or idle:
                        raise
                    # A check never starts another turn, nor does its reply
                    # confirm research progress. Do not buffer output behind it.
                    limit = min(timeout, _STATUS_TIMEOUT)
                    deadline = monotonic() + limit
                    async with asyncio.timeout(limit):
                        check = await self._request("thread/read", {
                            "threadId": self.thread, "includeTurns": False,
                        })
                    continue
            if "id" in event:
                if check is None or event["id"] != check or "error" in event:
                    raise _failure(event.get("error"))
                check = None
                thread = event["result"]["thread"]
                if thread["id"] != self.thread:
                    raise _failure("Thread identity mismatch during status check")
                state = thread["status"]["type"]
                if state not in {"active", "idle"}:
                    raise _failure("CLI lost the active turn")
                # Idle and the terminal notification can cross on the wire.
                idle = state == "idle"
                deadline = monotonic() + (min(timeout, _IDLE_GRACE) if idle else interval)
                continue
            method, p = event.get("method"), event.get("params") or {}
            if p.get("threadId") != self.thread:
                continue
            done = method == "turn/completed"
            if (p["turn"]["id"] if done else p.get("turnId")) != turn:
                continue
            activity = method in _RESPONSE_DELTAS and bool(p.get("delta"))
            if method in {"item/started", "item/completed"}:
                item = p["item"]
                identity = item.get("id") or item.get("call_id")
                if item["type"] in {"reasoning", "agentMessage", "webSearch"}:
                    activity = not identity or (method, identity) not in seen_items
                    if identity:
                        seen_items.add((method, identity))
            if activity or done:
                if check is not None:
                    self._retired_checks.add(check)
                    check = None
                if not idle:
                    deadline = monotonic() + interval
            yield method, p, activity
            if done:
                return

    async def _completion(self, turn, early, timeout, *, on_progress=None):
        message = usage = None
        usage_complete = False
        retry_code = terminal_error = None
        receipt = getattr(self, "receipt", {})
        last_notice = monotonic()
        waiting = last_notice
        async for method, p, activity in self._turn_events(turn, early, timeout):
            if method == "turn/completed":
                if usage_complete:
                    receipt.pop("codex_usage_incomplete", None)
                if p["turn"]["status"] != "completed":
                    raise _failure(p["turn"].get("error") or terminal_error)
                break
            if method == "thread/compacted" or (
                method in {"item/started", "item/completed"}
                and p.get("item", {}).get("type") == "contextCompaction"
            ):
                receipt["codex_context_compacted"] = True
            if method == "error":
                if p.get("willRetry") is True:
                    # Notifications are not necessarily distinct provider requests.
                    receipt["codex_retry_notices"] = receipt.get("codex_retry_notices", 0) + 1
                    code = codex_failure_code(p.get("error"))
                    if on_progress is not None and code != retry_code:
                        on_progress("retrying", code)
                    retry_code = code
                elif p.get("willRetry") is False:
                    terminal_error = p.get("error")
                continue
            # Never persist text fragments or count accounting events, repeated
            # retries or another turn's output as a response. Record at most one
            # additional activity notice per interval during a long response.
            if activity:
                now = monotonic()
                receipt.setdefault("codex_first_activity_ms", round((now - waiting) * 1000))
                if retry_code:
                    if on_progress is not None:
                        on_progress("resumed")
                    retry_code = None
                    last_notice = now
                elif method not in _RESPONSE_DELTAS and p["item"]["type"] == "webSearch":
                    last_notice = now  # WebSearch reports the actual action below.
                elif now - last_notice >= _ACTIVITY_INTERVAL:
                    if on_progress is not None:
                        on_progress("responding")
                    last_notice = now
            if method in ("item/started", "item/completed"):
                item = p["item"]
                if item["type"] == "webSearch":
                    self.web.observe(item, done=method == "item/completed")
                elif item["type"] not in ("userMessage", "reasoning", "contextCompaction", "agentMessage"):
                    raise _failure("Unexpected native action")
                elif (method == "item/completed" and item["type"] == "agentMessage"
                      and item.get("phase") in {None, "final_answer"}):
                    message = item["text"]
            if method == "thread/tokenUsage/updated":
                # Metering may lag behind the reply or be malformed. Keep the last
                # valid reading for diagnostics without treating it as terminal.
                usage_complete = False
                counters = p.get("tokenUsage")
                total = counters.get("total") if isinstance(counters, dict) else None
                if not isinstance(total, dict):
                    continue
                reading = {name: total[key] for key, name in _USAGE_FIELDS.items() if key in total}
                if ({"input_tokens", "cached_input_tokens", "output_tokens"} <= reading.keys()
                        and all(type(n) is int and n >= 0 for n in reading.values())
                        and reading["cached_input_tokens"] <= reading["input_tokens"]
                        and all(reading.get(key, 0) >= value for key, value in (usage or {}).items())):
                    usage = reading
                    usage_complete = True
                    receipt["codex_thread_usage"] = usage
        body = json.loads(message)
        if not isinstance(body, dict):
            raise _failure("Invalid structured response")
        return body, usage
