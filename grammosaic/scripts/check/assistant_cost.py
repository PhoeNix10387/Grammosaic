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
    RECEIPT_KIND_SQL,
    codex_usage_delta,
    input_cache_split,
    is_codex_receipt,
    weighted_receipt,
)

CANONICAL_REQUEST_FIELDS = ("tools", "schema", "input")


def read_tasks(database, users, *, codex_steps=None, unattributed=None, researches=None,
               selected_threads=None):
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
          json_array_length(e.payload,'$.data.result_refs')
        FROM users u JOIN workspace_researches r ON r.owner_id=u.id
        JOIN workspace_tasks t ON t.research_id=r.id JOIN workspace_task_events e ON e.task_id=t.id
        {filters if users else ""}
        {"AND" if users else "WHERE"} receipt_kind IN
          ('model_started','model_completed','late_model_completed','model_failed','late_model_failed',
           'external_call_unknown','tool_completed','evidence_reused','evidence_inherited','decision','message','result')
        AND (receipt_kind <> 'external_call_unknown' OR NOT EXISTS (
          SELECT 1 FROM workspace_task_events terminal
          WHERE terminal.task_id=e.task_id AND terminal.generation=e.generation
            AND json_extract(terminal.payload,'$.data.call_id')=json_extract(e.payload,'$.data.call_id')
            AND coalesce(json_extract(terminal.payload,'$.call_kind'), json_extract(terminal.payload,'$.kind')) IN
              ('model_completed','late_model_completed','model_failed','late_model_failed')
        ))
        ORDER BY e.id
        """,
        users,
    )
    tasks = defaultdict(lambda: (Counter(), defaultdict(set), {}))
    threads = defaultdict(dict)
    first_message = {}
    model_starts = {}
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
    ) in rows:
        stats, decisions, inputs = tasks[(research, task, generation)]
        if kind == "message":
            if at:
                first_message.setdefault((task, generation), at)
        elif kind == "model_started":
            stats["model_started"] += 1
            if call and at:
                model_starts[task, generation, call] = at
        elif kind == "evidence_inherited":
            stats["evidence_inherited"] += inherited_count
        elif kind == "evidence_reused":
            stats["evidence_reused"] += 1
            if duration is not None:
                stats["reuse_ms"] += duration
        elif kind == "tool_completed":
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
            if decision_call:
                decisions[decision_call].add(step or feedback or "other")
        elif kind == "result":
            stats["deliveries"] += 1
            start = first_message.pop((task, generation), None)
            if start and at and not stats["message_to_result_observations"]:
                elapsed = datetime.fromisoformat(at) - datetime.fromisoformat(start)
                if elapsed.total_seconds() >= 0:
                    stats["message_to_result_ms"] = round(elapsed.total_seconds() * 1000)
                    stats["message_to_result_observations"] = 1
        elif outcome == "not_sent":
            stats["not_sent"] += 1
        else:
            metrics = json.loads(raw or "{}")
            usage = json.loads(used or "{}")
            if kind == "external_call_unknown" and not is_codex_receipt(metrics):
                continue
            stats["model_terminal_events"] += 1
            if kind.endswith("failed"):
                stats["model_failed"] += 1
            # The journal includes dispatch and persistence around the client. Keep
            # this interval separate from any latency reported by the transport.
            start = model_starts.pop((task, generation, call), None)
            terminal = kind != "external_call_unknown" and not metrics.get("codex_not_sent")
            if start and at and terminal:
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
                if metrics.get("codex_not_sent"):
                    stats["not_sent"] += 1
                    continue
                thread = metrics.get("codex_thread_id")
                if selected_threads is not None and isinstance(thread, str) and thread:
                    selected_threads.add(thread)
                for key in ("codex_retry_notices", "codex_prompt_characters", "request_characters"):
                    if type(metrics.get(key)) is int and metrics[key] >= 0:
                        stats[key] += metrics[key]
                        stats[key + "_observations"] += 1
                if metrics.get("codex_context_compacted"):
                    stats["codex_compaction_signals"] += 1
                interval = codex_usage_delta(metrics, threads[research])
                receipt = interval.tokens if interval and not interval.spans_gap else None
                if interval and interval.spans_gap:
                    # These tokens belong to the research, possibly across several tasks.
                    subtotal = unattributed.setdefault(research, Counter())
                    subtotal["codex_intervals"] += 1
                    subtotal["codex_weighted_tokens"] += weighted_receipt(interval.tokens, None)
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
                    stats["codex_weighted_tokens"] += weighted_receipt(receipt, None)
                if codex_steps is not None:
                    codex_steps.append({
                        "task": task, "generation": generation, "call": call, "kind": kind,
                        "usage": receipt, "weighted_tokens": weighted_receipt(receipt, None),
                        **{k: metrics[k] for k in (
                            "codex_prompt_characters", "request_characters", "codex_retry_notices",
                            "codex_process_reused", "codex_context_compacted", "codex_resumed",
                        ) if k in metrics},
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
    result = {}
    for (research, task, generation), (stats, decisions, inputs) in tasks.items():
        for call, steps in decisions.items():
            if steps <= {"tools", "skill"}:
                stats["only_contract_or_skill"] += 1
                if inputs.get(call) is not None:
                    stats["only_contract_or_skill_inputs"] += inputs[call]
            if steps & {"unknown_tool", "error", "invalid_parameters"}:
                stats["model_steps_with_tool_feedback_error"] += 1
                if inputs.get(call) is not None:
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


def compaction_receipts(paths, selected_threads):
    """Audit explicit CLI rollouts separately. Cumulative counters may overlap these receipts."""
    receipts = {}
    counts = Counter()
    for path in paths:
        with path.open("rb") as stream:
            for line in stream:
                if b'"compacted"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    counts["unreadable"] += 1
                    continue
                if not isinstance(row, dict) or row.get("type") != "compacted":
                    continue
                data = row.get("payload")
                record = data.get("latest_token_usage_record") if isinstance(data, dict) else None
                if not isinstance(record, dict):
                    counts["unidentified"] += 1
                    continue
                thread = record.get("thread_id")
                if not isinstance(thread, str) or thread not in selected_threads:
                    continue
                response = data.get("compaction_response_id")
                usage = record.get("usage")
                if (
                    not isinstance(response, str) or not response
                    or record.get("response_id") != response
                    or not isinstance(usage, dict)
                ):
                    counts["unconfirmed"] += 1
                    continue
                values = tuple(
                    usage.get(k) for k in ("input_tokens", "cached_input_tokens", "output_tokens")
                )
                if any(type(v) is not int or v < 0 for v in values) or values[1] > values[0]:
                    counts["unconfirmed"] += 1
                    continue
                if receipts.setdefault(response, values) != values:
                    receipts[response] = None
    for receipt in receipts.values():
        if receipt is None:
            counts["conflicting"] += 1
            continue
        inputs, cached, outputs = receipt
        counts.update(confirmed=1, input_tokens=inputs, cache_hit_tokens=cached,
                      cache_miss_tokens=inputs - cached, output_tokens=outputs)
    return {"included_in_totals": False, "observations": counts}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--user", action="append", default=[])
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
    researches = {}
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        tasks = read_tasks(
            db, args.user, codex_steps=codex_steps,
            unattributed=unattributed, researches=researches, selected_threads=selected_threads,
        )
        wire = request_carryover(db, args.user) if args.wire else None
    total = Counter()
    for stats in researches.values():
        total.update(stats)
    report = {"task_generations": len(tasks), "totals": total}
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
