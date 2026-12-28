"""On-demand research statistics from durable receipts, independent of dispatch."""

import json
import threading
from contextlib import nullcontext
from dataclasses import dataclass

from sqlalchemy import text

from grammosaic.platform.codex_usage import CODEX_FIELDS, is_codex_receipt

# Withdrawal changes visibility but does not undo a dispatched call.
RECEIPT_KIND_SQL = (
    "coalesce(json_extract(e.payload,'$.call_kind'), json_extract(e.payload,'$.kind'))"
)

# Full-journal readers can resolve a restart placeholder before calculating
# deltas. Only a terminal receipt for the same attempt can supersede it.
CURRENT_RECEIPT_SQL = f"""({RECEIPT_KIND_SQL} <> 'external_call_unknown' OR NOT EXISTS (
    SELECT 1 FROM workspace_task_events terminal
    WHERE terminal.task_id=e.task_id AND terminal.generation=e.generation
      AND json_extract(terminal.payload,'$.data.call_id')=json_extract(e.payload,'$.data.call_id')
      AND coalesce(json_extract(terminal.payload,'$.call_kind'),
                   json_extract(terminal.payload,'$.kind'))
        IN ('model_completed','late_model_completed','model_failed','late_model_failed')
))"""

OUTPUT_WEIGHT = 4


def first_receipt(seen, call, metrics):
    """Count one terminal event per (task, generation, call) and CLI thread/turn."""
    if call[-1]:
        if call in seen:
            return False
        seen.add(call)
    turn = metrics.get("codex_thread_id"), metrics.get("codex_turn_id")
    if not metrics.get("codex_not_sent") and all(isinstance(k, str) and k for k in turn):
        if turn in seen:
            return False
        seen.add(turn)
    return True


@dataclass(frozen=True)
class CodexInterval:
    """A confirmed difference may cover several calls with no intervening reading."""

    tokens: dict[str, int]
    spans_gap: bool


def codex_usage_delta(metrics, threads, *, kind="model_completed") -> CodexInterval | None:
    """Compare confirmed cumulative readings, never assign a gap to the next step."""
    thread = metrics.get("codex_thread_id")
    if not isinstance(thread, str) or not thread or metrics.get("codex_not_sent"):
        return None
    initial = (0, 0, 0) if metrics.get("codex_resumed") is False else None
    previous, gap = threads.get(thread, (initial, False))
    snapshot = metrics.get("codex_thread_usage")
    current = tuple(snapshot.get(key) for key in CODEX_FIELDS) if isinstance(snapshot, dict) else ()
    if (
        kind == "external_call_unknown"
        or metrics.get("codex_usage_incomplete")
        or len(current) != len(CODEX_FIELDS)
        or any(type(value) is not int or value < 0 for value in current)
        or current[1] > current[0]
    ):
        threads[thread] = previous, True
        return None
    if previous is None:
        # A resumed thread with no known baseline might include earlier work.
        threads[thread] = current, False
        return None
    if current == previous and (
        gap or metrics.get("codex_interrupted") is True or kind.endswith("_failed")
    ):
        # An unsuccessful turn may echo the previous total, even with a
        # token-usage notification. That does not establish a zero-cost turn.
        threads[thread] = previous, True
        return None
    sent, hit, output = (
        value - baseline for value, baseline in zip(current, previous, strict=True)
    )
    if min(sent, hit, output) < 0 or hit > sent:
        # A late or inconsistent snapshot must not lower the baseline.
        threads[thread] = previous, True
        return None
    threads[thread] = current, False
    return CodexInterval({
        "input_tokens": sent, "cache_hit_tokens": hit,
        "cache_miss_tokens": sent - hit, "output_tokens": output,
    }, spans_gap=gap)


def input_cache_split(metrics, usage):
    """Read the reported cache counts for both study and task summaries."""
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
    """Read confirmed weighted totals and indicate gaps in per-call attribution."""

    def __init__(self, database, *, provider="codex"):
        self.database = database
        self.provider = provider
        self.cursors = {}
        self.lock = threading.Lock()

    def total(self, research_id, session=None):
        key = research_id, self.provider
        cursor, total, unknown, threads, interrupted_calls, seen = self.cursors.get(
            key, (0, 0, False, {}, frozenset(), frozenset())
        )
        threads = threads.copy()
        interrupted_calls = set(interrupted_calls)
        seen = set(seen)
        # Only a few scalar fields leave SQLite; never deserialize stored prompts/reports.
        with (nullcontext(session) if session is not None else self.database.session()) as session:
            rows = session.execute(
                text(f"""
                SELECT e.id, e.task_id, e.generation, {RECEIPT_KIND_SQL} AS receipt_kind,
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
            for event_id, task, generation, kind, call_id, outcome, raw, used in rows:
                cursor = event_id
                metrics = json.loads(raw) if raw else {}
                usage = json.loads(used) if used else {}
                call = task, generation, call_id
                if kind == "external_call_unknown" and call_id:
                    if self.provider == "codex" and is_codex_receipt(metrics) and call not in seen:
                        interrupted_calls.add(call)
                    continue
                interrupted_calls.discard(call)
                if outcome == "not_sent" or metrics.get("codex_not_sent"):
                    continue
                if self.provider == "codex":
                    if not is_codex_receipt(metrics) or not first_receipt(seen, call, metrics):
                        continue
                    interval = codex_usage_delta(metrics, threads, kind=kind)
                    weight = weighted_receipt(interval.tokens, None) if interval else None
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
                self.cursors[key] = cursor, total, unknown, threads, interrupted_calls, seen
        return total, unknown or bool(interrupted_calls)
