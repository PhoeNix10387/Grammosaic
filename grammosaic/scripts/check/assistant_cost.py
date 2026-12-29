"""Summarize elapsed work and token receipts in a saved task journal, read-only."""

import argparse
import hashlib
import json
import sqlite3
import zlib
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from itertools import pairwise
from os.path import commonprefix
from pathlib import Path

from grammosaic.assistant.tasks.usage import (
    CURRENT_RECEIPT_SQL,
    RECEIPT_KIND_SQL,
    codex_usage_delta,
    first_receipt,
    is_codex_receipt,
)
from grammosaic.research.user_messages import USER_INPUT_SOURCES
from scripts.check.assistant_receipts import compaction_receipts, match_rollouts

CANONICAL_REQUEST_FIELDS = ("tools", "schema", "input")
CODEX_COUNTERS = (
    "codex_retry_notices", "codex_prompt_characters", "request_characters",
    "codex_native_callbacks", "codex_feedback_characters", "codex_usage_updates",
    "codex_padding_ms", "codex_padding_characters",
)


def input_cache_split(metrics, usage):
    """Read cache counts from archived non-CLI receipts."""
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


def read_tasks(database, users, *, codex_steps=None, unattributed=None, researches=None,
               selected_threads=None, rollouts=(), receipt_audit=None):
    """Keep amounts spanning missing receipts out of individual task generations."""
    if unattributed is None:
        unattributed = {}
    # Extract diagnostic fields in SQLite. Research text, model prompts and responses stay local.
    filters = "WHERE u.username COLLATE NOCASE IN (" + ",".join("?" for _ in users) + ")"
    rows = database.execute(
        f"""
        SELECT t.research_id, t.id, e.generation, {RECEIPT_KIND_SQL} AS receipt_kind,
          json_extract(e.payload,'$.data.call_id'), json_extract(e.payload,'$.data.model_call_id'),
          json_extract(e.payload,'$.data.metrics'), json_extract(e.payload,'$.data.response.usage'),
          json_extract(e.payload,'$.data.decision.step.kind'),
          json_extract(e.payload,'$.data.feedback.status'),
          json_extract(e.payload,'$.data.duration_ms'), json_extract(e.payload,'$.data.status'),
          json_extract(e.payload,'$.data.outcome'), json_extract(e.payload,'$.at'),
          json_extract(e.payload,'$.data.retrieval_wait_ms'),
          json_extract(e.payload,'$.data.retrieval_ms'),
          json_array_length(e.payload,'$.data.result_refs'),
          json_extract(e.payload,'$.data.source'), json_extract(e.payload,'$.data.operation_id'),
          json_extract(e.payload,'$.data.invocation_id'), json_extract(e.payload,'$.data.run_id'),
          json_extract(e.payload,'$.data.function_call_id'),
          json_extract(e.payload,'$.data.callback_id'),
          json_extract(e.payload,'$.data.tool_exchange'),
          json_extract(e.payload,'$.data.codex_thread_id'),
          json_extract(e.payload,'$.data.codex_turn_id')
        FROM users u JOIN workspace_researches r ON r.owner_id=u.id
        JOIN workspace_tasks t ON t.research_id=r.id JOIN workspace_task_events e ON e.task_id=t.id
        {filters if users else ""}
        {"AND" if users else "WHERE"} receipt_kind IN
          ('model_started','model_completed','late_model_completed','model_failed','late_model_failed',
           'external_call_unknown','tool_started','tool_completed','evidence_reused','code_work',
           'evidence_inherited','decision','message','result','error','native_request','native_feedback')
        AND {CURRENT_RECEIPT_SQL}
        ORDER BY e.id
        """,
        users,
    )
    tasks = defaultdict(lambda: (Counter(), defaultdict(set), {}))
    threads = defaultdict(dict)
    first_message = {}
    failed_attempts = set()
    model_starts = {}
    receipts = defaultdict(set)
    native_turns = set()
    callback_turns = defaultdict(set)
    seen = set()
    readings = []

    # A replayed event and a second intentional read of one result have distinct identities.
    def first(study, category, identity):
        key = (study, category, identity)
        if key in seen:
            return False
        seen.add(key)
        return True

    for (
        research,
        task,
        generation,
        kind,
        call,
        decision_call,
        raw,
        used,
        step,
        feedback,
        duration,
        status,
        outcome,
        at,
        retrieval_wait,
        retrieval,
        inherited_count,
        source,
        operation,
        invocation,
        run,
        function_call,
        callback,
        exchange,
        callback_thread,
        callback_turn,
    ) in rows:
        stats, decisions, inputs = tasks[(research, task, generation)]
        if invocation and not first(research, kind, invocation):
            continue
        if kind == "message":
            if source in USER_INPUT_SOURCES and first(
                research, "question", operation or (task, generation)
            ):
                stats["user_questions"] += 1
            elif source == "host_continuation" and first(research, source, (task, generation)):
                stats["host_continuations"] += 1
                if (task, generation - 1) in failed_attempts:
                    stats["host_after_error"] += 1
            if at:
                first_message.setdefault((task, generation), at)
        elif kind == "error":
            failed_attempts.add((task, generation))
        elif kind == "model_started":
            if call and not first(research, "start", (task, generation, call)):
                continue
            stats["model_started"] += 1
            if exchange == "native":
                native_turns.add((task, generation, call))
                stats["native_turn_starts"] += 1
            if call and (task, generation, call) not in receipts[research]:
                model_starts[task, generation, call] = stats, at
        elif kind in {"native_request", "native_feedback"}:
            if rollouts and kind == "native_request" and call and callback:
                callback_turns[task, generation, call].add((callback_thread, callback_turn))
            if call and callback and first(research, kind, (task, generation, call, callback)):
                native_turns.add((task, generation, call))
                stats["native_requests" if kind == "native_request" else "native_feedback"] += 1
        elif kind == "code_work":
            if run and status in {"running", "succeeded"} and first(research, "run", run):
                stats["calculations"] += 1
            if run and status == "succeeded" and first(research, "calculated", run):
                stats["successful_calculations"] += 1
        elif kind == "tool_started":
            stats["tool_started"] += 1
        elif kind == "evidence_inherited":
            stats["evidence_inherited"] += inherited_count
        elif kind == "evidence_reused":
            stats["tool_calls"] += 1
            stats["evidence_reused"] += 1
            if duration is not None:
                stats["reuse_ms"] += duration
        elif kind == "tool_completed":
            stats["tool_calls"] += 1
            stats["tool_completed"] += 1
            stats["tool_errors"] += status == "error"
            if duration is not None:
                stats["tools_timed"] += 1
                stats["tool_ms"] += duration
            if retrieval is not None:
                stats["retrievals_timed"] += 1
                stats["retrieval_ms"] += retrieval
            if retrieval_wait is not None:
                stats["retrieval_wait_ms"] += retrieval_wait
        elif kind == "decision":
            if function_call and not first(
                research, "decision", (task, generation, decision_call, callback, function_call)
            ):
                continue
            if step in {"tools", "skill"}:
                stats["tool_discovery" if step == "tools" else "skill_requests"] += 1
            if decision_call:
                decisions[decision_call, callback].add(step or feedback or "other")
        elif kind == "result":
            stats["deliveries"] += 1
            start = first_message.pop((task, generation), None)
            if start and at and not stats["message_to_result_observations"]:
                elapsed = datetime.fromisoformat(at) - datetime.fromisoformat(start)
                if elapsed.total_seconds() >= 0:
                    stats["message_to_result_ms"] = round(elapsed.total_seconds() * 1000)
                    stats["message_to_result_observations"] = 1
        else:
            metrics = json.loads(raw or "{}")
            attempt = task, generation, call
            sent = outcome != "not_sent" and not metrics.get("codex_not_sent")
            _, start = model_starts.pop(attempt, (None, None))
            if not first_receipt(receipts[research], attempt, metrics if sent else {}):
                continue
            if not sent:
                stats["not_sent"] += 1
                continue
            usage = json.loads(used or "{}")
            if kind == "external_call_unknown" and not is_codex_receipt(metrics):
                continue
            stats["model_terminal_events"] += 1
            if kind.endswith("failed"):
                stats["model_failed"] += 1
            # The journal includes dispatch and persistence around the client. Keep
            # this interval separate from any latency reported by the transport.
            if start and at and kind != "external_call_unknown":
                elapsed = datetime.fromisoformat(at) - datetime.fromisoformat(start)
                if elapsed.total_seconds() >= 0:
                    stats["model_event_span_ms"] += round(elapsed.total_seconds() * 1000)
                    stats["model_event_span_observations"] += 1
            for key in ("latency_ms", "queue_ms"):
                value = metrics.get(key)
                if value is None:
                    value = usage.get(key)
                if value is not None:
                    stats[key] += value
                    stats[key + "_observations"] += 1
            if is_codex_receipt(metrics):
                thread = metrics.get("codex_thread_id")
                if kind != "external_call_unknown":
                    stats["codex_executions"] += 1
                else:
                    stats["codex_execution_unknown"] += 1
                if selected_threads is not None and isinstance(thread, str) and thread:
                    selected_threads.add(thread)
                for key in CODEX_COUNTERS:
                    if type(metrics.get(key)) is int and metrics[key] >= 0:
                        stats[key] += metrics[key]
                        stats[key + "_observations"] += 1
                if metrics.get("codex_context_compacted"):
                    stats["codex_compaction_signals"] += 1
                interval = codex_usage_delta(metrics, threads[research], kind=kind)
                receipt = interval.tokens if interval and not interval.spans_gap else None
                if interval and interval.spans_gap:
                    # These tokens belong to the research, possibly across several tasks.
                    subtotal = unattributed.setdefault(research, Counter())
                    subtotal["codex_intervals"] += 1
                    subtotal["codex_weighted_tokens"] += interval.weighted_tokens
                    for key, value in interval.tokens.items():
                        subtotal["codex_" + key] += value
                if receipt is None:
                    stats["codex_usage_unavailable"] += 1
                else:
                    stats["codex_usage_observations"] += 1
                    if call:
                        inputs[call] = receipt["input_tokens"]
                    for key, value in receipt.items():
                        stats["codex_" + key] += value
                    stats["codex_weighted_tokens"] += interval.weighted_tokens
                if codex_steps is not None or rollouts:
                    detail = {
                        "task": task, "generation": generation, "call": call, "kind": kind,
                        "usage": receipt,
                        "weighted_tokens": (
                            interval.weighted_tokens if receipt is not None else None
                        ),
                        "spans_gap": bool(interval and interval.spans_gap),
                        **{k: metrics[k] for k in (
                            *CODEX_COUNTERS,
                            "codex_process_reused", "codex_context_compacted", "codex_resumed",
                            "tools_characters", "input_characters", "codex_web_actions",
                        ) if k in metrics},
                    }
                    if codex_steps is not None:
                        codex_steps.append(detail)
                    if rollouts:
                        readings.append({
                            "thread": thread, "turn": metrics.get("codex_turn_id"),
                            "total": metrics.get("codex_thread_usage"), "usage": receipt,
                            "interrupted": (
                                metrics.get("codex_interrupted") is True
                                or kind == "external_call_unknown" or kind.endswith("_failed")
                            ),
                            "detail": detail, "stats": stats,
                        })
                continue
            if call:
                inputs[call] = metrics.get("input_tokens", usage.get("input_tokens"))
            for key in ("input_tokens", "output_tokens"):
                value = metrics.get(key)
                if value is None:
                    value = usage.get(key)
                if value is not None:
                    stats[key] += value
                    stats[key + "_observations"] += 1
            hit, miss = input_cache_split(metrics, usage)
            if hit is not None and miss is not None:
                stats["cache_split_observations"] += 1
                stats["cache_hit_tokens"] += hit
                stats["cache_miss_tokens"] += miss
    # A start with no terminal event has no confirmed dispatch or token count.
    for stats, _ in model_starts.values():
        stats["open_calls"] += 1
    if rollouts:
        # Interrupted turns can have a response prefix but no confirmed total.
        # Prefer the explicit identity. Any native callbacks must agree with it.
        for reading in readings:
            detail = reading["detail"]
            if reading["usage"] or not reading["interrupted"]:
                continue
            candidates = callback_turns.get(
                (detail["task"], detail["generation"], detail["call"]), ()
            )
            if not candidates:
                continue
            reading["interrupted"] = False
            if len(candidates) == 1:
                thread, turn = next(iter(candidates))
                if (isinstance(thread, str) and thread and isinstance(turn, str) and turn
                        and reading["thread"] in (None, thread)
                        and reading["turn"] in (None, turn)):
                    reading["thread"], reading["turn"] = thread, turn
                    reading["interrupted"] = True
        counters = match_rollouts(rollouts, readings)
        if receipt_audit is not None:
            receipt_audit.update(counters)
        for reading in readings:
            count = reading["model_responses"]
            reading["detail"]["model_responses"] = count
            if count is None:
                reading["stats"]["unconfirmed_response_counts"] += 1
                if "partial_usage" in reading:
                    reading["detail"]["partial_usage"] = reading["partial_usage"]
                    reading["detail"]["partial_responses"] = reading["partial_responses"]
                    reading["stats"]["partial_responses"] += reading["partial_responses"]
                    for key, value in reading["partial_usage"].items():
                        reading["stats"]["partial_" + key] += value
            else:
                reading["stats"]["model_responses"] += count
                # Alternate breakdown for reconciled responses only. Never add this to codex_*.
                for field in (
                    "model_usage",
                    "compaction_responses",
                    "compaction_usage",
                    "compaction_in_journal",
                ):
                    if field in reading:
                        reading["detail"][field] = reading[field]
                for key, value in reading["model_usage"].items():
                    reading["stats"]["reconciled_" + key] += value
                if "compaction_responses" in reading:
                    reading["stats"]["compaction_responses"] += reading["compaction_responses"]
                    if receipt_audit is not None:
                        # Both groups already belong to reconciled_*; this is a breakdown.
                        key = "included" if reading["compaction_in_journal"] else "excluded"
                        split = receipt_audit.setdefault("compaction_by_journal", {})
                        split.setdefault(key, Counter()).update(
                            responses=reading["compaction_responses"], **reading["compaction_usage"]
                        )
    result = {}
    for (research, task, generation), (stats, decisions, inputs) in tasks.items():
        for (call, callback), steps in decisions.items():
            # A CLI receipt is for the entire turn. Even one callback usually
            # precedes another model response. Never charge it the whole turn.
            native = (task, generation, call) in native_turns
            if native and not callback:
                continue
            attributable = not native and not callback and inputs.get(call) is not None
            if "tools" in steps:
                stats["steps_with_discovery"] += 1
                if steps <= {"tools", "skill"}:
                    stats["discovery_only_steps"] += 1
            if steps <= {"tools", "skill"}:
                stats["only_contract_or_skill"] += 1
                if attributable:
                    stats["only_contract_or_skill_inputs"] += inputs[call]
            if steps & {"unknown_tool", "error", "invalid_parameters"}:
                stats["model_steps_with_tool_feedback_error"] += 1
                if attributable:
                    stats["inputs_on_steps_with_tool_feedback_error"] += inputs[call]
        result[f"{task}/{generation}"] = stats
        if researches is not None:
            researches.setdefault(research, Counter()).update(stats)
    if researches is not None:
        for research, subtotal in unattributed.items():
            researches[research].update(subtotal)
    return result


def request_components(request):
    """Serialized components of the application request, excluding outer JSON punctuation."""
    for index, item in enumerate(request["input"]):
        kind = item.get("type")
        if kind is None:
            role = item.get("role", "unknown")
            kind = "opening_" + role if index < 3 else role + "_message"
        yield kind, item
    tools = request.get("tools") or []
    if isinstance(tools, dict):
        # A restored tool can also specify the previously seen set of fields.
        for action in ("restore", "remove"):
            for name in tools.get(action, []):
                yield "tool_" + action, name
        tools = tools["upsert"]
    for spec in tools:
        yield "tool_contract", spec
    if request.get("schema") is not None:
        yield "response_schema", request["schema"]


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def canonical_request(request):
    """Analysis order: declared tools, response schema, then input. Arrays keep their order."""
    contents = ",".join(
        f'"{field}":{canonical_json(request.get(field))}' for field in CANONICAL_REQUEST_FIELDS
    )
    return "{" + contents + "}"


def saved_request(compressed, inline):
    try:
        request = json.loads(
            zlib.decompress(compressed) if compressed is not None else inline or "{}"
        )
    except (TypeError, ValueError, zlib.error):
        return None
    if not isinstance(request, dict) or not isinstance(request.get("input"), list):
        return None
    if not all(isinstance(item, dict) for item in request["input"]):
        return None
    tools = request.get("tools")
    if isinstance(tools, dict):
        if not {"upsert", "remove"} <= tools.keys() <= {"upsert", "remove", "restore"}:
            return None
        for action, entries in tools.items():
            if not isinstance(entries, list):
                return None
            for entry in entries:
                if action == "restore" and isinstance(entry, dict):
                    if (set(entry) != {"name", "fields"} or not isinstance(entry["name"], str)
                            or not isinstance(entry["fields"], list) or not entry["fields"]
                            or not all(isinstance(field, str) for field in entry["fields"])):
                        return None
                elif not isinstance(entry, dict if action == "upsert" else str):
                    return None
    elif tools is not None and not isinstance(tools, list):
        return None
    return request


def request_carryover(database, users):
    """Measure unordered complete-item matches and a separate canonical ordered prefix."""
    condition = (
        " AND u.username COLLATE NOCASE IN (" + ",".join("?" for _ in users) + ")" if users else ""
    )
    rows = database.execute(
        f"""SELECT e.task_id, e.generation, r.compressed,
                  CASE WHEN r.event_id IS NULL THEN json_extract(e.payload,'$.data') END
           FROM workspace_task_events e JOIN workspace_tasks t ON t.id=e.task_id
           JOIN workspace_researches s ON s.id=t.research_id JOIN users u ON s.owner_id=u.id
           LEFT JOIN workspace_model_requests r ON r.event_id=e.id
           WHERE {RECEIPT_KIND_SQL}='model_started'"""
        + condition
        + " ORDER BY e.task_id,e.generation,e.id",
        users,
    )
    generations = database.execute(
        """SELECT DISTINCT e.task_id, e.generation
           FROM workspace_task_events e JOIN workspace_tasks t ON t.id=e.task_id
           JOIN workspace_researches s ON s.id=t.research_id JOIN users u ON s.owner_id=u.id
           WHERE 1=1"""
        + condition
        + " ORDER BY e.task_id,e.generation",
        users,
    ).fetchall()
    missing_generation_numbers = 0
    noncontiguous_transitions = 0
    for (task, generation), (next_task, next_generation) in pairwise(generations):
        if task == next_task and next_generation > generation + 1:
            noncontiguous_transitions += 1
            missing_generation_numbers += next_generation - generation - 1
    report = {
        "available": 0,
        "unavailable": 0,
        "adjacent_pairs": 0,
        "comparable_pairs": 0,
        "pairs_with_unavailable_requests": 0,
        "components": {},
        "canonical_forward_prefix": {
            "field_order": list(CANONICAL_REQUEST_FIELDS),
            "scope": "canonical application JSON characters",
            "characters": 0,
            "comparable_characters": 0,
            "retained_characters": 0,
        },
    }
    request_generations = set()
    available_generations = set()
    unavailable_generations = set()
    previous_key = None
    previous = Counter()
    previous_payload = None
    prefix = report["canonical_forward_prefix"]
    for task, generation, compressed, inline in rows:
        key = task, generation
        same_generation = key == previous_key
        report["adjacent_pairs"] += same_generation
        if not same_generation:
            previous_payload = None
        previous_key = key
        request_generations.add(key)
        request = saved_request(compressed, inline)
        if request is None:
            report["unavailable"] += 1
            unavailable_generations.add(key)
            previous_payload = None
            continue
        report["available"] += 1
        available_generations.add(key)
        payload = canonical_request(request)
        comparable = previous_payload is not None
        prefix["characters"] += len(payload)
        if comparable:
            report["comparable_pairs"] += 1
            prefix["comparable_characters"] += len(payload)
            prefix["retained_characters"] += len(commonprefix((previous_payload, payload)))
        current = Counter()
        for kind, item in request_components(request):
            encoded = canonical_json(item)
            fingerprint = (kind, hashlib.sha256(encoded.encode()).digest())
            counts = report["components"].setdefault(
                kind, {"characters": 0, "comparable_characters": 0, "carried_characters": 0}
            )
            counts["characters"] += len(encoded)
            if comparable:
                counts["comparable_characters"] += len(encoded)
                if current[fingerprint] < previous[fingerprint]:
                    counts["carried_characters"] += len(encoded)
            current[fingerprint] += 1
        previous = current
        previous_payload = payload
    report["pairs_with_unavailable_requests"] = (
        report["adjacent_pairs"] - report["comparable_pairs"]
    )
    component_totals = Counter(
        {"characters": 0, "comparable_characters": 0, "carried_characters": 0}
    )
    for counts in report["components"].values():
        component_totals.update(counts)
    report["component_totals"] = component_totals
    report["generation_coverage"] = {
        "recorded": len(generations),
        "with_model_start": len(request_generations),
        "without_model_start": len(generations) - len(request_generations),
        "with_available_request": len(available_generations),
        "with_unavailable_request": len(unavailable_generations),
        "noncontiguous_transitions": noncontiguous_transitions,
        "missing_generation_numbers": missing_generation_numbers,
    }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--user", action="append", default=[])
    parser.add_argument(
        "--rollout", type=Path, action="append", default=[],
        help="Reconcile model response counts with explicitly selected CLI JSONL logs. "
             "Does not add their tokens to the journal totals.",
    )
    parser.add_argument(
        "--compaction-rollout", action="append", type=Path, default=[],
        help="Read an explicit CLI rollout for separate compaction receipts in selected threads. "
             "Never adds them to the journal totals.",
    )
    parser.add_argument(
        "--researches", action="store_true", help="Include totals by research across tasks"
    )
    parser.add_argument(
        "--tasks", action="store_true", help="Include totals by task and generation"
    )
    parser.add_argument(
        "--codex-steps", action="store_true", help="Include individually attributable CLI receipts"
    )
    parser.add_argument(
        "--wire",
        action="store_true",
        help=(
            "Measure unordered component reuse and ordered canonical prefixes in characters. "
            "These are application-side counts, not provider HTTP bytes or cached tokens."
        ),
    )
    args = parser.parse_args(argv)
    codex_steps = [] if args.codex_steps else None
    selected_threads = set() if args.compaction_rollout else None
    unattributed = {}
    receipt_audit = {}
    researches = {}
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        tasks = read_tasks(
            db, args.user, codex_steps=codex_steps,
            unattributed=unattributed, researches=researches, selected_threads=selected_threads,
            rollouts=args.rollout, receipt_audit=receipt_audit,
        )
        wire = request_carryover(db, args.user) if args.wire else None
    total = Counter()
    for stats in researches.values():
        total.update(stats)
    report = {"task_generations": len(tasks), "totals": total}
    if args.rollout:
        report["receipt_audit"] = receipt_audit
    if args.compaction_rollout:
        report["compaction_receipts"] = compaction_receipts(
            args.compaction_rollout, selected_threads
        )
    if args.researches:
        report["researches"] = researches
    if unattributed:
        report["unattributed_by_research"] = unattributed
    if wire is not None:
        report["wire"] = wire
    if args.tasks:
        report["tasks"] = tasks
    if codex_steps is not None:
        report["codex_steps"] = codex_steps
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
