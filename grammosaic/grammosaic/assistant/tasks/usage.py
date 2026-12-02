"""Research-wide provider usage guard, rebuilt incrementally from durable response receipts."""

import asyncio
import fcntl
import hashlib
import json
import threading
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

from sqlalchemy import text

from grammosaic.errors import ConflictError
from grammosaic.platform.deepseek import DeepSeekResponseError, MODEL_INPUT_LIMIT_MESSAGE

RESEARCH_TOKEN_LIMIT = 10_000_000
OUTPUT_WEIGHT = 4


class ResearchUsagePaused(ConflictError):
    code = "research_token_limit"
    user_message = "本研究的助手调用已达用量上限，已暂停。已有成果仍可查看。" + MODEL_INPUT_LIMIT_MESSAGE


def weighted_receipt(metrics, usage):
    """None means the provider split is unavailable. Never infer tokens from text."""
    metrics, usage = metrics or {}, usage or {}
    sent = usage.get("input_tokens", metrics.get("input_tokens"))
    output = usage.get("output_tokens", metrics.get("output_tokens"))
    hit = (usage.get("input_tokens_details") or {}).get("cached_tokens")
    provider_hit = usage.get("prompt_cache_hit_tokens", metrics.get("cache_hit_tokens"))
    if hit is not None and provider_hit is not None and hit != provider_hit:
        return None
    if hit is None:
        hit = provider_hit
    miss = usage.get("prompt_cache_miss_tokens", metrics.get("cache_miss_tokens"))
    if any(v is not None and (type(v) is not int or v < 0) for v in (sent, output, hit, miss)):
        return None
    if hit is not None and sent is not None:
        if hit > sent or miss is not None and hit + miss != sent:
            return None
        miss = sent - hit
    if miss is None or output is None or sent is not None and miss > sent:
        return None
    return miss + OUTPUT_WEIGHT * output


class ResearchUsage:
    def __init__(self, database):
        self.database = database
        self.cursors = {}
        self.local_locks = {}
        self.lock = threading.Lock()

    def total(self, research_id, session=None):
        cursor, total, unknown = self.cursors.get(research_id, (0, 0, False))
        # Only a few scalar fields leave SQLite; never deserialize stored prompts/reports.
        with (nullcontext(session) if session is not None else self.database.session()) as session:
            rows = session.execute(
                text("""
                SELECT e.id,
                    json_extract(e.payload,'$.data.metrics') AS metrics,
                    json_extract(e.payload,'$.data.response.usage') AS usage
                FROM workspace_task_events e JOIN workspace_tasks t ON t.id=e.task_id
                WHERE t.research_id=:research AND e.id>:cursor
                AND json_extract(e.payload,'$.kind') IN
                    ('model_completed','late_model_completed','model_failed','late_model_failed')
                ORDER BY e.id
            """),
                {"research": research_id, "cursor": cursor},
            )
            for event_id, metrics_json, usage_json in rows:
                cursor = event_id
                metrics = json.loads(metrics_json) if metrics_json else {}
                usage = json.loads(usage_json) if usage_json else {}
                if (
                    not usage
                    and not metrics.get("response_id")
                    and not any(
                        metrics.get(key) is not None for key in ("input_tokens", "output_tokens")
                    )
                ):
                    # Unknown network outcome, unsent request, or unmetered local replay.
                    continue
                weight = weighted_receipt(metrics, usage)
                if weight is None:
                    unknown = True
                else:
                    total += weight
        with self.lock:
            if cursor >= self.cursors.get(research_id, (0,))[0]:
                self.cursors[research_id] = cursor, total, unknown
        return total, unknown

    def paused(self, research_id, session=None):
        # Committed provider receipts are the durable state, including for older studies.
        if self.cursors.get(research_id, (0, 0))[1] >= RESEARCH_TOKEN_LIMIT:
            return True
        total, _ = self.total(research_id, session)
        return total >= RESEARCH_TOKEN_LIMIT

    def admit(self, research_id, session=None):
        if self.paused(research_id, session):
            raise ResearchUsagePaused()

    def check(self, research_id, *, before=True):
        total, unknown = self.total(research_id)
        if unknown or total > RESEARCH_TOKEN_LIMIT or before and total == RESEARCH_TOKEN_LIMIT:
            raise DeepSeekResponseError(
                "Incomplete provider usage" if unknown else "Research weighted token limit reached",
                code="research_usage_unavailable" if unknown else "research_token_limit",
                metrics={"research_weighted_tokens": total, "limit_tokens": RESEARCH_TOKEN_LIMIT},
            )

    @asynccontextmanager
    async def slot(self, research_id, cancelled):
        # Different studies can run concurrently. Across workers/processes a study can
        # only send again once the preceding provider receipt has reached its journal.
        raw_path = self.database.engine.url.database
        if raw_path and raw_path != ":memory:":
            folder = Path(raw_path).resolve().parent / ".research-model-locks"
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
                await asyncio.sleep(0.1)
            try:
                yield
            finally:
                gate.release()
