"""Research-wide provider usage guard, rebuilt incrementally from durable response receipts."""

import asyncio
import fcntl
import hashlib
import json
import threading
from contextlib import asynccontextmanager, nullcontext

from sqlalchemy import text

from grammosaic.errors import ConflictError
from grammosaic.platform.model_requests import MODEL_INPUT_LIMIT_MESSAGE, ModelResponseError

# Research withdrawal changes visibility, never the cost of a dispatched call.
# Both admission and the offline cost reader use this expression for event alias e.
RECEIPT_KIND_SQL = "coalesce(json_extract(e.payload,'$.call_kind'), json_extract(e.payload,'$.kind'))"

RESEARCH_TOKEN_LIMIT = 10_000_000
OUTPUT_WEIGHT = 4


class ResearchUsagePaused(ConflictError):
    code = "research_token_limit"
    user_message = "本研究的助手调用已达用量上限，已暂停。已有成果仍可查看。" + MODEL_INPUT_LIMIT_MESSAGE


class ResearchUsageUnavailable(ConflictError):
    code = "research_usage_unavailable"
    user_message = "本研究的助手用量暂无法核验，已暂停。已有成果仍可查看。" + MODEL_INPUT_LIMIT_MESSAGE


CODEX_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")


def is_codex_receipt(metrics):
    return any(key in metrics for key in (
        "codex_thread_id", "codex_thread_usage", "codex_usage_incomplete", "codex_not_sent",
    ))


def codex_step_usage(metrics, threads):
    """Extract a step from CLI counters. A missing or invalid baseline breaks attribution."""
    thread = metrics.get("codex_thread_id")
    if not isinstance(thread, str) or not thread:
        return None
    started = metrics.get("codex_resumed") is False
    previous = threads.get(thread, (0, 0, 0) if started else None)
    snapshot = metrics.get("codex_thread_usage")
    current = tuple(snapshot.get(key) for key in CODEX_FIELDS) if isinstance(snapshot, dict) else ()
    valid = (
        len(current) == len(CODEX_FIELDS)
        and all(type(value) is int and value >= 0 for value in current)
        and current[1] <= current[0]
        and not metrics.get("codex_usage_incomplete")
    )
    if not valid:
        threads[thread] = None
        return None
    threads[thread] = current
    if previous is None:
        return None
    sent, hit, output = (value - baseline for value, baseline in zip(current, previous))
    if min(sent, hit, output) < 0 or hit > sent:
        return None
    return {"input_tokens": sent, "cache_hit_tokens": hit, "cache_miss_tokens": sent - hit,
            "output_tokens": output}


def input_cache_split(metrics, usage):
    """Read the same reported counts for admission and offline audits."""
    metrics, usage = metrics or {}, usage or {}
    sent = usage.get("input_tokens", metrics.get("input_tokens"))
    hit = (usage.get("input_tokens_details") or {}).get("cached_tokens")
    provider_hit = usage.get("prompt_cache_hit_tokens", metrics.get("cache_hit_tokens"))
    if hit is not None and provider_hit is not None and hit != provider_hit:
        return None, None
    if hit is None:
        hit = provider_hit
    miss = usage.get("prompt_cache_miss_tokens", metrics.get("cache_miss_tokens"))
    if any(v is not None and (type(v) is not int or v < 0) for v in (sent, hit, miss)):
        return None, None
    if sent is not None:
        if hit is not None:
            if hit > sent or miss is not None and hit + miss != sent:
                return None, None
            miss = sent - hit
        elif miss is not None:
            if miss > sent:
                return None, None
            hit = sent - miss
    return hit, miss


def weighted_receipt(metrics, usage):
    """None means the provider split is unavailable. Never infer tokens from text."""
    _, miss = input_cache_split(metrics, usage)
    output = (usage or {}).get("output_tokens", (metrics or {}).get("output_tokens"))
    if miss is None or type(output) is not int or output < 0:
        return None
    return miss + OUTPUT_WEIGHT * output


class ResearchUsage:
    def __init__(self, database):
        self.database = database
        self.provider = "responses"
        self.cursors = {}
        self.local_locks = {}
        self.lock = threading.Lock()

    def total(self, research_id, session=None):
        key = research_id, self.provider
        cursor, total, unknown, threads, interrupted_calls = self.cursors.get(
            key, (0, 0, False, {}, frozenset())
        )
        threads = threads.copy()
        interrupted_calls = set(interrupted_calls)
        # Only a few scalar fields leave SQLite; never deserialize stored prompts/reports.
        with (nullcontext(session) if session is not None else self.database.session()) as session:
            rows = session.execute(
                text(f"""
                SELECT e.id, {RECEIPT_KIND_SQL} AS receipt_kind,
                    json_extract(e.payload,'$.data.call_id') AS call_id,
                    json_extract(e.payload,'$.data.outcome') AS outcome,
                    json_extract(e.payload,'$.data.metrics') AS metrics,
                    json_extract(e.payload,'$.data.response.usage') AS usage
                FROM workspace_task_events e JOIN workspace_tasks t ON t.id=e.task_id
                WHERE t.research_id=:research AND e.id>:cursor
                AND receipt_kind IN
                    ('model_completed','late_model_completed','model_failed','late_model_failed',
                     'external_call_unknown')
                ORDER BY e.id
            """),
                {"research": research_id, "cursor": cursor},
            )
            for event_id, kind, call_id, outcome, metrics_json, usage_json in rows:
                cursor = event_id
                metrics = json.loads(metrics_json) if metrics_json else {}
                usage = json.loads(usage_json) if usage_json else {}
                if self.provider == "codex" and is_codex_receipt(metrics) and call_id:
                    if kind == "external_call_unknown":
                        interrupted_calls.add(call_id)
                        continue
                    interrupted_calls.discard(call_id)
                if outcome == "not_sent" or metrics.get("codex_not_sent"):
                    continue
                if self.provider == "codex":
                    if not is_codex_receipt(metrics):
                        continue
                    receipt = codex_step_usage(metrics, threads)
                    weight = weighted_receipt(receipt, None)
                elif is_codex_receipt(metrics) or (
                    not usage
                    and not metrics.get("response_id")
                    and not any(
                        metrics.get(key) is not None for key in ("input_tokens", "output_tokens")
                    )
                ):
                    # Unknown network outcome, unsent request, or unmetered local replay.
                    continue
                else:
                    weight = weighted_receipt(metrics, usage)
                if weight is None:
                    unknown = True
                else:
                    total += weight
        with self.lock:
            if cursor >= self.cursors.get(key, (0,))[0]:
                self.cursors[key] = cursor, total, unknown, threads, frozenset(interrupted_calls)
        return total, unknown or bool(interrupted_calls)

    def pause_reason(self, research_id, session=None):
        # Committed provider receipts are the durable state, including for older studies.
        if self.cursors.get((research_id, self.provider), (0, 0))[1] >= RESEARCH_TOKEN_LIMIT:
            return "usage-limit"
        total, unknown = self.total(research_id, session)
        if total >= RESEARCH_TOKEN_LIMIT:
            return "usage-limit"
        if self.provider == "codex" and unknown:
            return "usage-unavailable"
        return None

    def admit(self, research_id, session=None):
        reason = self.pause_reason(research_id, session)
        if reason == "usage-limit":
            raise ResearchUsagePaused()
        if reason == "usage-unavailable":
            raise ResearchUsageUnavailable()

    def check(self, research_id, *, before=True):
        total, unknown = self.total(research_id)
        if unknown or total > RESEARCH_TOKEN_LIMIT or before and total == RESEARCH_TOKEN_LIMIT:
            raise ModelResponseError(
                "Incomplete provider usage" if unknown else "Research weighted token limit reached",
                code="research_usage_unavailable" if unknown else "research_token_limit",
                metrics={"research_weighted_tokens": total, "limit_tokens": RESEARCH_TOKEN_LIMIT},
            )

    @asynccontextmanager
    async def slot(self, research_id, cancelled, *, on_wait=None):
        # Different studies can run concurrently. Across workers/processes a study can
        # only send again once the preceding provider receipt has reached its journal.
        path = self.database.sqlite_path
        if path is not None:
            folder = path.parent / ".research-model-locks"
            folder.mkdir(mode=0o700, exist_ok=True)
            lockfile = folder / hashlib.sha256(research_id.encode()).hexdigest()
            handle = lockfile.open("a")
            try:
                while True:
                    if cancelled.is_set():
                        raise RuntimeError("Task stopped before provider dispatch")
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if on_wait is not None:
                            on_wait()
                            on_wait = None
                        await asyncio.sleep(0.1)
                yield
            finally:
                handle.close()
        else:
            with self.lock:
                gate = self.local_locks.setdefault(research_id, threading.Lock())
            while not gate.acquire(blocking=False):
                if cancelled.is_set():
                    raise RuntimeError("Task stopped before provider dispatch")
                if on_wait is not None:
                    on_wait()
                    on_wait = None
                await asyncio.sleep(0.1)
            try:
                yield
            finally:
                gate.release()
