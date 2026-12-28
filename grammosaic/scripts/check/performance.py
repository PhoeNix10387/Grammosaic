"""Read a single study's host timeline. No query text, prompts, outputs or files."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from grammosaic.assistant.tasks.usage import (
    CURRENT_RECEIPT_SQL,
    RECEIPT_KIND_SQL,
    codex_usage_delta,
    first_receipt,
)


def _ms(start, end):
    if not start or not end:
        return None
    return round(
        (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() * 1000
    )


def occupied(intervals):
    """Wall time covered by at least one interval, including concurrent work once."""
    total, previous = 0, None
    for start, end in sorted((s, e) for s, e in intervals if s and e and e >= s):
        if previous is None or end > previous:
            total += _ms(max(start, previous or start), end)
            previous = end
    return total


def timeline(db, study, task=None):
    """Follow only background deliveries of the selected attempt, not later user questions."""
    tasks = db.execute(
        """
        SELECT id, generation, json_extract(payload, '$.created_at'),
            json_extract(payload, '$.background_from.task_id'),
            json_extract(payload, '$.background_from.generation')
        FROM workspace_tasks WHERE research_id=? ORDER BY 3
    """,
        (study,),
    ).fetchall()
    selected = {}
    for identity, generation, created, parent, attempt in tasks:
        if not task or identity == task or (parent, attempt) in selected:
            selected[identity, generation] = created
    if task and not selected:
        raise ValueError("Task not found in the selected research")
    calls, opened, deliveries, tools = [], {}, [], []
    threads, receipts = {}, set()
    for identity, generation, at, kind, call, outcome, data in db.execute(
        f"""
        SELECT e.task_id, e.generation, json_extract(e.payload, '$.at'),
            {RECEIPT_KIND_SQL} AS kind,
            json_extract(e.payload, '$.data.call_id'),
            json_extract(e.payload, '$.data.outcome'),
            CASE WHEN json_extract(e.payload, '$.kind')='tool_completed'
                THEN json_extract(e.payload, '$.data')
                ELSE json_extract(e.payload, '$.data.metrics') END
        FROM workspace_task_events e JOIN workspace_tasks t ON t.id=e.task_id
        WHERE t.research_id=? AND {RECEIPT_KIND_SQL} IN
            ('model_started','model_completed','model_failed','late_model_completed',
             'late_model_failed','external_call_unknown','result','tool_completed')
        AND {CURRENT_RECEIPT_SQL} ORDER BY e.id
    """,
        (study,),
    ):
        info = json.loads(data or "{}")
        # Thread counters are cumulative across requests. Keep the previous
        # turns as baselines even when reporting only a single follow-up.
        key = identity, generation, call
        delta = None
        if kind not in {"model_started", "result", "tool_completed"}:
            if not first_receipt(receipts, key, {} if outcome == "not_sent" else info):
                opened.pop(key, None)
                continue
            if outcome == "not_sent" or info.get("codex_not_sent"):
                kind = "not_sent"
            else:
                delta = codex_usage_delta(info, threads, kind=kind)
        if task and (identity, generation) not in selected:
            continue
        if kind == "model_started":
            if call and key not in receipts:
                opened.setdefault(key, at)
        elif kind == "result":
            deliveries.append({"task": identity, "at": at})
        elif kind == "tool_completed":
            tools.append(
                {
                    "task": identity,
                    "at": at,
                    "tool": info.get("tool"),
                    **{k: v for k, v in info.items() if k.endswith("_ms") and type(v) is int},
                }
            )
        else:
            start = opened.pop(key, None)
            # Discovery during recovery says nothing about when the remote call ended.
            end = None if kind == "external_call_unknown" else at
            calls.append(
                {
                    "task": identity,
                    "generation": generation,
                    "call": call,
                    "start": start,
                    "end": end,
                    "status": kind,
                    "elapsed_ms": _ms(start, end),
                    "tokens": delta.tokens if delta and not delta.spans_gap else None,
                    "spans_gap": bool(delta and delta.spans_gap),
                    **{
                        k: v
                        for k, v in info.items()
                        if k in {"codex_process_reused", "codex_branch_reused", "codex_resumed"}
                        or (k.endswith(("_ms", "_characters")) and type(v) is int)
                    },
                }
            )
    runs = []
    for (
        run,
        status,
        origin,
        generation,
        child,
        created,
        queued,
        start,
        end,
        data,
        files,
    ) in db.execute(
        """
        SELECT id, json_extract(payload,'$.status'), json_extract(payload,'$.task_context.task_id'),
            json_extract(payload,'$.task_context.generation'),
            json_extract(payload,'$.continuation_task_id'), json_extract(payload,'$.created_at'),
            json_extract(payload,'$.queued_at'),json_extract(payload,'$.started_at'),
            json_extract(payload,'$.finished_at'),json_extract(payload,'$.timing'),
            json_array_length(payload,'$.artifacts')
        FROM workspace_code_runs WHERE research_id=? ORDER BY 6
    """,
        (study,),
    ):
        if task and (origin, generation) not in selected:
            continue
        measures = json.loads(data or "{}")
        registered = measures.get("registered_at")
        next_task = next((v for (t, _), v in selected.items() if t == child and t != origin), None)
        runs.append(
            {
                "run": run,
                "task": origin,
                "status": status,
                "created": created,
                "queued": queued,
                "start": start,
                "end": end,
                "files": files,
                **measures,
                "freeze_ms": _ms(created, queued),
                "dependency_ms": _ms(queued, measures.get("dependencies_ready_at")),
                "queue_ms": _ms(
                    measures.get("dependencies_ready_at") or queued, measures.get("dequeued_at")
                ),
                "execution_ms": _ms(start, end),
                "registration_ms": _ms(end, registered),
                "continuation_ms": _ms(registered, next_task)
                if next_task and registered and next_task >= registered
                else None,
            }
        )
    compute = [(r["start"], r["end"]) for r in runs]
    model = [(c["start"], c["end"]) for c in calls if c["status"] != "not_sent"]
    first = min(
        (
            r["registered_at"]
            for r in runs
            if r.get("registered_at") and r["files"] and r["status"] == "succeeded"
        ),
        default=None,
    )
    # A manual calculation can precede the first assistant task. A study-wide
    # timeline starts with its earliest recorded activity, not a later question.
    beginnings = [at for at in selected.values() if at]
    if task is None:
        beginnings.extend(run["created"] for run in runs if run["created"])
    start = min(beginnings, default=None)
    return {
        "study": study,
        "task": task,
        "started_at": start,
        "runs": runs,
        "calls": calls,
        "tools": tools,
        "deliveries": deliveries,
        "open_calls": len(opened),
        "first_registered_artifact_at": first,
        "first_artifact_ms": _ms(start, first),
        "last_reply_ms": _ms(start, max((d["at"] for d in deliveries), default=None)),
        "execution_wall_ms": occupied(compute),
        "model_wall_ms": occupied(model),
        "overlap_ms": occupied(compute) + occupied(model) - occupied(compute + model),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("study")
    parser.add_argument("--task")
    args = parser.parse_args()
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.execute("BEGIN")
        print(json.dumps(timeline(con, args.study, args.task), indent=2))
