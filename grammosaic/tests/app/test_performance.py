"""Timing of actual sandboxed work and its persisted, text-free timeline."""

import json
import sqlite3
from contextlib import closing

from grammosaic.research import code
from scripts.check.performance import occupied, timeline
from tests.fixtures.workspace import clients, create, op  # noqa: F401


def test_overlap():
    a, b, c, d = [f"2026-02-01T12:00:0{i}+00:00" for i in range(4)]
    assert occupied([(b, d), (a, c), (b, c), (d, None)]) == 3000


def test_follow_up_uses_prior_thread_counter_without_billing_gaps_or_unrelated_turns():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE workspace_tasks(id, research_id, generation, payload);
            CREATE TABLE workspace_task_events(
                id INTEGER PRIMARY KEY, task_id, generation, payload
            );
            CREATE TABLE workspace_code_runs(id, research_id, payload);
        """)
        for name, parent in [
            ("first", None),
            ("follow", None),
            ("child", 1),
            ("obsolete", 0),
            ("later", None),
        ]:
            task = {"created_at": "2026-02-01T12:00:00+00:00"}
            if parent is not None:
                task["background_from"] = {"task_id": "follow", "generation": parent}
            db.execute(
                "INSERT INTO workspace_tasks VALUES (?, 'r', 1, ?)", (name, json.dumps(task))
            )

        def record(task, n, counts):
            metrics = {"codex_thread_id": "one", "codex_resumed": n > 1}
            if counts:
                metrics["codex_thread_usage"] = dict(
                    zip(
                        ("input_tokens", "cached_input_tokens", "output_tokens"),
                        counts,
                        strict=True,
                    )
                )
            payload = {
                "at": f"2026-02-01T12:00:0{n}+00:00",
                "kind": "model_completed" if counts else "model_failed",
                "data": {"call_id": str(n), "metrics": metrics},
            }
            db.execute(
                "INSERT INTO workspace_task_events VALUES (NULL, ?, 1, ?)",
                (task, json.dumps(payload)),
            )

        record("first", 1, (110, 70, 10))
        record("follow", 2, (130, 75, 11))
        record("follow", 3, None)
        record("child", 4, (170, 95, 17))
        record("child", 5, (190, 109, 21))
        record("obsolete", 6, (195, 111, 23))
        record("later", 7, (220, 130, 25))
        earlier = {
            "created_at": "2026-02-01T11:59:50+00:00",
            "timing": {"registered_at": "2026-02-01T11:59:53+00:00"},
            "status": "succeeded",
            "artifacts": [{"name": "before-the-question.csv"}],
        }
        db.execute(
            "INSERT INTO workspace_code_runs VALUES ('manual', 'r', ?)", (json.dumps(earlier),)
        )
        assert timeline(db, "r")["first_artifact_ms"] == 3000
        follow = timeline(db, "r", "follow")
        assert follow["first_artifact_ms"] is None
        calls = follow["calls"]

    assert [c["task"] for c in calls] == ["follow", "follow", "child", "child"]
    assert calls[0]["tokens"]["cache_miss_tokens"] == 15
    assert calls[1]["tokens"] is calls[2]["tokens"] is None
    assert calls[2]["spans_gap"]
    assert calls[3]["tokens"]["cache_miss_tokens"] == 6
    assert calls[3]["tokens"]["output_tokens"] == 4


def test_run_timeline(clients):  # noqa: F811
    a, *_ = clients
    service = a.app.state.research
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    script = """
import time
end = time.process_time() + 0.22
while time.process_time() < end:
    pass
print('private proof')
open('outputs/test.txt','w').write('data')
"""
    run = code.execute(service, owner, rid, op(title="Timing", language="python", code=script))
    assert run.status == "succeeded"
    t = run.timing
    assert run.queued_at <= t.dequeued_at <= run.started_at
    assert t.processes == 1 and t.process_ms > 0 and t.environment_ms >= 0
    if t.measured_processes:
        assert t.cpu_ms >= 190 and t.peak_rss_kib > 0
    else:
        import os

        assert not os.access("/usr/bin/time", os.X_OK) and t.cpu_ms is None
    assert t.registered_at >= run.finished_at
    with closing(sqlite3.connect(service.database.sqlite_path)) as db:
        data = timeline(db, rid)
    assert "private proof" not in json.dumps(data)
    assert data["first_registered_artifact_at"] == t.registered_at
    assert data["execution_wall_ms"] == data["runs"][0]["execution_ms"]
    assert data["overlap_ms"] == 0
