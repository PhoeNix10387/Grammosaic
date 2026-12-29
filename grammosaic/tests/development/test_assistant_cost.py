import json
import sqlite3
import zlib

import pytest

from scripts.check.assistant_cost import (
    canonical_json,
    canonical_request,
    compaction_receipts,
    read_tasks,
    request_carryover,
    saved_request,
)


def test_cost_distinguishes_failed_sent_and_blocked_requests_and_mixed_decisions():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE users (id, username);
        CREATE TABLE workspace_researches (id, owner_id);
        CREATE TABLE workspace_tasks (id, research_id);
        CREATE TABLE workspace_task_events (task_id, generation, id, payload);
        INSERT INTO users VALUES ('u', 'Reader');
        INSERT INTO workspace_researches VALUES ('r','u');
        INSERT INTO workspace_tasks VALUES ('t','r');
    """)
    events = [
        ("message", {}),
        ("model_started", {"call_id": "a"}),
        (
            "model_completed",
            {"metrics": {"input_tokens": 100, "cache_hit_tokens": 80, "output_tokens": 4}},
        ),
        ("decision", {"model_call_id": "a", "decision": {"step": {"kind": "skill"}}}),
        ("decision", {"model_call_id": "a", "decision": {"step": {"kind": "tool"}}}),
        ("model_started", {"call_id": "b"}),
        ("model_failed", {"metrics": {"queue_ms": 0, "latency_ms": 220}}),
        ("model_failed", {"outcome": "not_sent"}),
        ("tool_completed", {"duration_ms": 14, "status": "error", "retrieval_ms": 5,
                            "retrieval_wait_ms": 7}),
        ("evidence_reused", {"duration_ms": 3, "status": "ok"}),
        ("evidence_inherited", {"from_task": "previous", "result_refs": ["a", "b"]}),
        ("result", {}),
    ]
    for i, (kind, data) in enumerate(events):
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',1,?,?)",
            (i, json.dumps(dict(kind=kind, data=data, at=f"2026-01-01T00:00:{i:02d}+00:00"))),
        )
    assert read_tasks(db, ["Elsewhere"]) == {}
    data = read_tasks(db, ["reader"])["t/1"]
    assert data["model_terminal_events"] == 2 and data["not_sent"] == 1
    assert data["cache_miss_tokens"] == 20 and data["input_tokens_observations"] == 1
    assert data["latency_ms"] == 220 and data["only_contract_or_skill"] == 0
    assert data["tool_errors"] == 1 and data["tool_ms"] == 14
    assert data["retrievals_timed"] == 1 and data["retrieval_ms"] == 5
    assert data["retrieval_wait_ms"] == 7
    assert data["evidence_reused"] == 1 and data["reuse_ms"] == 3
    assert data["evidence_inherited"] == 2
    assert data["message_to_result_ms"] == (len(events) - 1) * 1000
    db.close()


def request_archive():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE users (id, username);
        CREATE TABLE workspace_researches (id, owner_id);
        CREATE TABLE workspace_tasks (id, research_id);
        CREATE TABLE workspace_task_events (task_id, generation, id, payload);
        CREATE TABLE workspace_model_requests (event_id, compressed);
        INSERT INTO users VALUES ('u','Reader');
        INSERT INTO workspace_researches VALUES ('r','u');
        INSERT INTO workspace_tasks VALUES ('t','r');
    """)
    return db


@pytest.mark.parametrize(("usage", "expected"), [
    ({"input_tokens_details": {"cached_tokens": 95}}, 5),
    ({"prompt_cache_hit_tokens": 95, "prompt_cache_miss_tokens": 5}, 5),
    ({"input_tokens_details": {"cached_tokens": 95}, "prompt_cache_hit_tokens": 90}, None),
    ({"prompt_cache_miss_tokens": 101}, None),
])
def test_archived_cache_counts(usage, expected):
    db = request_archive()
    data = {"response": {"usage": {"input_tokens": 100, **usage}}}
    db.execute(
        "INSERT INTO workspace_task_events VALUES ('t',1,1,?)",
        (json.dumps({"kind": "model_completed", "data": data}),),
    )
    task = read_tasks(db, [])["t/1"]
    db.close()
    assert task.get("cache_miss_tokens") == expected


def test_codex_steps_attribute_input_deltas_and_keep_journal_spans_separate():
    db = request_archive()

    def receipt(call, total, resumed=True):
        return {"call_id": call, "metrics": {
            "codex_thread_id": "thread",
            "codex_resumed": resumed,
            "codex_thread_usage": {
                "input_tokens": total, "cached_input_tokens": 10, "output_tokens": 5,
            },
        }}

    rows = [
        (1, "model_started", {"call_id": "a"}),
        (1, "model_completed", receipt("a", 100, resumed=False)),
        (1, "decision", {"model_call_id": "a", "decision": {"step": {"kind": "tools"}}}),
        (1, "decision", {"model_call_id": "a", "decision": {"step": {"kind": "skill"}}}),
        (1, "model_started", {"call_id": "b"}),
        (1, "model_completed", receipt("b", 180)),
        (1, "decision", {"model_call_id": "b", "feedback": {"status": "error"}}),
        (1, "model_started", {"call_id": "c"}),
        (2, "model_completed", receipt("c", 230)),
        (2, "decision", {"model_call_id": "c", "decision": {"step": {"kind": "skill"}}}),
    ]
    for i, (generation, kind, data) in enumerate(rows):
        recorded = dict(kind=kind, data=data, at=f"2026-01-01T00:00:{i:02d}+00:00")
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',?,?,?)",
            (generation, i, json.dumps(recorded)),
        )
    tasks = read_tasks(db, [])
    db.close()
    first = tasks["t/1"]
    assert first["only_contract_or_skill_inputs"] == 100
    assert first["inputs_on_steps_with_tool_feedback_error"] == 80
    assert first["codex_input_tokens"] == 180
    assert first["model_event_span_observations"] == 2
    assert first["model_event_span_ms"] == 2000
    assert "latency_ms" not in first
    assert tasks["t/2"]["only_contract_or_skill_inputs"] == 50
    assert "model_event_span_ms" not in tasks["t/2"]


@pytest.mark.parametrize("event", ["external_call_unknown", "model_failed", "late_model_failed"])
def test_interrupted_native_turns_show_only_attested_observations(tmp_path, event):
    db = request_archive()

    def emit(kind, call, generation=1, **data):
        number = db.execute("SELECT count(*) FROM workspace_task_events").fetchone()[0]
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',?,?,?)",
            (generation, number, json.dumps(dict(kind=kind, data=dict(call_id=call, **data)))),
        )

    def callback(call, turn, generation=1):
        emit("native_request", call, generation, callback_id=call + "-read",
             codex_thread_id="thread", codex_turn_id=turn)

    def lost(call):
        emit(event, call, metrics={"codex_usage_incomplete": True})

    callback("first", "cut")
    callback("first", "cut")
    lost("first")
    callback("replaced", "next", 2)
    lost("replaced")
    callback("conflict", "left")
    callback("conflict", "right")
    lost("conflict")
    callback("double", "shared")
    callback("other", "shared")
    lost("double")
    lost("other")
    callback("late", "saved")
    # Startup can record a missing response before the retiring owner
    # supplies its one terminal event. A failure is itself terminal.
    emit("external_call_unknown", "late", metrics={"codex_usage_incomplete": True})
    counts = dict(input_tokens=30, cached_input_tokens=24, output_tokens=4)
    emit("late_model_completed", "late", metrics={
        "codex_thread_id": "thread", "codex_turn_id": "saved",
        "codex_thread_usage": counts, "codex_resumed": False,
    })
    path = tmp_path / "receipts.jsonl"
    path.write_text("\n".join(
        json.dumps(dict(type="token_usage_record", payload=dict(
            thread_id="thread", turn_id=name, response_id=str(i), usage=counts,
        ))) for i, name in enumerate(("cut", "cut", "next", "left", "right", "shared", "saved"))
    ))
    audit, steps = {}, []
    stats = read_tasks(db, [], codex_steps=steps, rollouts=[path, path], receipt_audit=audit)["t/1"]
    assert stats["codex_usage_unavailable"] == stats["unconfirmed_response_counts"] == 5
    assert stats["model_responses"] == 1
    assert stats["codex_input_tokens"] == stats["reconciled_input_tokens"] == 30
    assert stats["partial_responses"] == 2
    assert stats["partial_input_tokens"] == 60
    assert stats["partial_cache_miss_tokens"] == 12
    assert stats["partial_output_tokens"] == 8
    assert audit["partial_turns"] == 1 and audit["unpaired_rollout_turns"] == 4
    beginning, = [r for r in steps if "partial_usage" in r]
    assert beginning["call"] == "first" and beginning["model_responses"] is None
    assert beginning["usage"] is None and beginning["partial_responses"] == 2
    assert "partial_input_tokens" not in read_tasks(db, [])["t/1"]
    db.close()


def test_open_dispatches_are_separate_from_completed_and_replayed_turns():
    db = request_archive()
    metrics = dict(
        codex_thread_id="th", codex_turn_id="one", codex_resumed=False,
        codex_thread_usage=dict(input_tokens=100, cached_input_tokens=70, output_tokens=9),
    )
    for i, (kind, call) in enumerate([
        ("model_started", "a"), ("model_completed", "a"),
        ("model_started", "replay"), ("late_model_completed", "replay"),
        ("model_started", "pending"), ("model_started", "pending"),
    ]):
        data = {"call_id": call}
        if kind != "model_started":
            data["metrics"] = metrics
        db.execute("INSERT INTO workspace_task_events VALUES ('t',1,?,?)",
                   (i, json.dumps(dict(kind=kind, data=data))))
    stats = read_tasks(db, [])["t/1"]
    db.close()
    assert stats["open_calls"] == 1
    assert stats["model_started"] == 3
    assert stats["codex_executions"] == stats["model_terminal_events"] == 1
    assert stats["codex_input_tokens"] == 100


def test_failed_echo_retries_and_host_continuations_are_not_new_questions(tmp_path):
    db = request_archive()
    db.execute("INSERT INTO workspace_tasks VALUES ('next','r')")
    count = dict(input_tokens=100, cached_input_tokens=70, output_tokens=9)
    again = dict(input_tokens=250, cached_input_tokens=190, output_tokens=26)

    def cli(turn, totals):
        return dict(codex_thread_id="th", codex_turn_id=turn, codex_resumed=turn != "a",
                    codex_thread_usage=totals)

    events = [
        ("t", 1, "message", dict(source="user_request", operation_id="op")),
        ("t", 1, "model_started", dict(call_id="a")),
        ("t", 1, "model_completed", dict(call_id="a", metrics=cli("a", count))),
        ("t", 1, "model_started", dict(call_id="b")),
        ("t", 1, "model_failed", dict(call_id="b", metrics={
            **cli("b", count), "codex_retry_notices": 3, "codex_usage_updates": 1,
        })),
        ("t", 1, "error", {}),
        ("t", 2, "message", dict(source="host_continuation")),
        ("t", 2, "message", dict(source="host_continuation")),
        ("t", 2, "model_started", dict(call_id="c")),
        ("t", 2, "model_completed", dict(call_id="c", metrics=cli("c", again))),
        ("t", 2, "late_model_completed", dict(call_id="c", metrics=cli("c", again))),
        ("next", 1, "message", dict(source="host_continuation")),
    ]
    for i, (task, generation, kind, data) in enumerate(events):
        db.execute("INSERT INTO workspace_task_events VALUES (?,?,?,?)",
                   (task, generation, i, json.dumps(dict(kind=kind, data=data))))
    path = tmp_path / "rollout.jsonl"
    path.write_text(json.dumps(dict(type="token_usage_record", payload=dict(
        thread_id="th", turn_id="a", response_id="ok", usage=count,
    ))))
    steps, audit, totals, intervals = [], {}, {}, {}
    tasks = read_tasks(db, [], codex_steps=steps, rollouts=[path], receipt_audit=audit,
                       researches=totals, unattributed=intervals)
    db.close()
    s = totals["r"]
    assert steps[1]["usage"] is steps[1]["weighted_tokens"] is None
    assert steps[2]["usage"] is None and steps[2]["spans_gap"]
    assert intervals["r"]["codex_input_tokens"] == 150
    assert s["codex_input_tokens"] == 250 and s["codex_usage_unavailable"] == 2
    assert s["user_questions"] == 1 and s["host_continuations"] == 2
    assert s["host_after_error"] == tasks["t/2"]["host_after_error"] == 1
    assert s["model_started"] == s["codex_executions"] == s["codex_retry_notices"] == 3
    assert s["model_failed"] == 1
    assert audit["model_responses"] == 1 and audit["unresolved"] == 2


@pytest.mark.parametrize("kind", ["model_completed", "model_failed", "late_model_failed"])
def test_interruption_with_turn_identity_keeps_partial_receipts_without_a_callback(tmp_path, kind):
    db = request_archive()
    event = dict(kind=kind, data=dict(call_id="x", metrics=dict(
        codex_thread_id="th", codex_turn_id="cut", codex_resumed=False,
        codex_interrupted=True, codex_usage_incomplete=True,
    )))
    db.execute("INSERT INTO workspace_task_events VALUES ('t',1,1,?)", (json.dumps(event),))
    path = tmp_path / "cut.jsonl"
    path.write_text(json.dumps(dict(type="token_usage_record", payload=dict(
        thread_id="th", turn_id="cut", response_id="one",
        usage=dict(input_tokens=150, cached_input_tokens=112, output_tokens=20),
    ))))
    steps, audit = [], {}
    stats = read_tasks(db, [], codex_steps=steps, rollouts=[path, path], receipt_audit=audit)["t/1"]
    db.close()
    assert steps[0]["model_responses"] is steps[0]["usage"] is None
    assert steps[0]["partial_responses"] == audit["partial_turns"] == 1
    assert stats["partial_cache_miss_tokens"] == 38
    assert stats["codex_usage_unavailable"] == 1
    assert "reconciled_input_tokens" not in stats and "codex_input_tokens" not in stats


def test_native_callbacks_have_distinct_decisions_but_no_per_callback_token_receipt():
    db = request_archive()
    rows = [("model_started", {"call_id": "a", "tool_exchange": "native"})]
    for callback, decision in (
        ("discover", {"decision": {"step": {"kind": "tools"}}}),
        ("lookup", {"feedback": {"status": "error"}}),
    ):
        pair = {"call_id": "a", "callback_id": callback}
        events = [
            ("native_request", pair),
            ("decision", {"model_call_id": "a", "callback_id": callback,
                          "function_call_id": "first", **decision}),
            ("native_feedback", pair),
        ]
        rows.extend(events * 2)
    rows.append(("model_completed", {"call_id": "a", "metrics": {
        "codex_thread_id": "thread", "codex_turn_id": "turn", "codex_resumed": False,
        "codex_native_callbacks": 2, "codex_feedback_characters": 650, "codex_usage_updates": 3,
        "codex_thread_usage": {"input_tokens": 900, "cached_input_tokens": 40, "output_tokens": 50},
    }}))
    for i, (kind, data) in enumerate(rows):
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',1,?,?)",
            (i, json.dumps({"kind": kind, "data": data})),
        )
    steps = []
    stats = read_tasks(db, [], codex_steps=steps)["t/1"]
    db.close()
    assert len(steps) == stats["codex_executions"] == stats["native_turn_starts"] == 1
    assert stats["native_requests"] == stats["native_feedback"] == 2
    assert stats["codex_native_callbacks"] == 2
    assert stats["codex_usage_updates"] == 3 and "model_responses" not in stats
    assert steps[0]["codex_feedback_characters"] == stats["codex_feedback_characters"] == 650
    assert stats["codex_input_tokens"] == 900
    assert stats["tool_discovery"] == stats["discovery_only_steps"] == 1
    assert stats["model_steps_with_tool_feedback_error"] == 1
    assert "only_contract_or_skill_inputs" not in stats
    assert "inputs_on_steps_with_tool_feedback_error" not in stats


def test_wire_carryover_counts_exact_items_with_multiplicity_and_resets_at_gaps():
    db = request_archive()
    receipt = {"type": "function_call_output", "call_id": "1", "output": "原值"}
    size = len(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")))
    single_request = canonical_request({"input": [receipt]})
    double_request = canonical_request({"input": [receipt] * 2})
    for event_id, (generation, n) in enumerate([(1, 1), (1, 2), (1, None), (1, 1), (3, 1)], 1):
        req = {} if n is None else {"input": [receipt] * n}
        envelope = {"kind": "model_started", "data": {} if event_id == 2 else req}
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',?,?,?)",
            (generation, event_id, json.dumps(envelope)),
        )
        if event_id == 2:
            db.execute(
                "INSERT INTO workspace_model_requests VALUES (?,?)",
                (event_id, zlib.compress(json.dumps(req).encode())),
            )
    db.execute(
        "INSERT INTO workspace_task_events VALUES ('t',5,6,?)",
        (json.dumps({"kind": "message", "data": {}}),),
    )
    report = request_carryover(db, ["reader"])
    components = {
        "characters": 5 * size,
        "comparable_characters": 2 * size,
        "carried_characters": size,
    }
    assert report == {
        "available": 4,
        "unavailable": 1,
        "adjacent_pairs": 3,
        "comparable_pairs": 1,
        "pairs_with_unavailable_requests": 2,
        "components": {"function_call_output": components},
        "component_totals": components,
        "canonical_forward_prefix": {
            "field_order": ["tools", "schema", "input"],
            "scope": "canonical application JSON characters",
            "characters": 3 * len(single_request) + len(double_request),
            "comparable_characters": len(double_request),
            "retained_characters": len(single_request.removesuffix("]}")),
        },
        "generation_coverage": {
            "recorded": 3,
            "with_model_start": 2,
            "without_model_start": 1,
            "with_available_request": 2,
            "with_unavailable_request": 1,
            "noncontiguous_transitions": 2,
            "missing_generation_numbers": 2,
        },
    }
    assert request_carryover(db, ["other"])["available"] == 0
    db.close()


def test_corrupt_request_archive_breaks_adjacent_comparisons():
    db = request_archive()
    for event_id in range(1, 4):
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',1,?,?)",
            (event_id, json.dumps({"kind": "model_started", "data": {"input": []}})),
        )
    db.execute("INSERT INTO workspace_model_requests VALUES (?,?)", (2, b"damaged"))
    report = request_carryover(db, [])
    assert report["available"] == 2 and report["unavailable"] == 1
    assert report["pairs_with_unavailable_requests"] == 2
    assert report["comparable_pairs"] == 0
    assert report["component_totals"]["comparable_characters"] == 0
    assert report["canonical_forward_prefix"]["comparable_characters"] == 0
    db.close()


def test_wire_separates_unordered_reuse_from_prefix_when_tools_reorder():
    db = request_archive()
    base = {
        "input": [{"role": "user", "content": "随访证据"}],
        "schema": {"description": "Full scientific response"},
    }
    requests = [
        {**base, "tools": [{"name": "alpha", "type": "function"}, {"name": "omega"}]},
        {**base, "tools": [{"name": "omega"}, {"type": "function", "name": "alpha"}]},
    ]
    for event_id, request in enumerate(requests, 1):
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',1,?,?)",
            (event_id, json.dumps({"kind": "model_started", "data": request})),
        )
    report = request_carryover(db, [])
    components = report["component_totals"]
    assert components["carried_characters"] == components["comparable_characters"]
    prefix = report["canonical_forward_prefix"]
    assert prefix["retained_characters"] == len('{"tools":[{"name":"')
    assert prefix["comparable_characters"] == len(canonical_request(requests[-1]))
    db.close()


def test_wire_counts_cli_tool_changes_without_replaying_restored_definitions():
    db = request_archive()
    source = {"type": "function", "name": "source", "description": "读取原件"}
    sample = {"type": "function", "name": "sample"}
    requests = [
        {"input": [], "tools": [source]},
        {"input": [], "tools": {"upsert": [sample], "remove": ["source"]}},
        {"input": [], "tools": {"upsert": [], "remove": [], "restore": ["source"]}},
        {"input": [], "tools": None},
    ]
    for event_id, request in enumerate(requests, 1):
        event = {"kind": "model_started"}
        if event_id == 2:
            db.execute(
                "INSERT INTO workspace_model_requests VALUES (?,?)",
                (event_id, zlib.compress(json.dumps(request).encode())),
            )
        else:
            event["data"] = request
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',1,?,?)", (event_id, json.dumps(event))
        )
    report = request_carryover(db, [])
    db.close()
    assert report["available"] == 4
    assert report["comparable_pairs"] == 3
    assert report["canonical_forward_prefix"]["characters"] == sum(
        len(canonical_request(request)) for request in requests
    )
    components = report["components"]
    assert components["tool_contract"] == {
        "characters": len(canonical_json(source)) + len(canonical_json(sample)),
        "comparable_characters": len(canonical_json(sample)),
        "carried_characters": 0,
    }
    assert components["tool_remove"]["characters"] == len('"source"')
    assert components["tool_restore"]["characters"] == len('"source"')
    assert report["component_totals"]["carried_characters"] == 0


def test_wire_rejects_unreadable_tool_changes_instead_of_counting_object_keys():
    for invalid in [
        {"upsert": [], "remove": [], "restore": "source"},
        {"upsert": [], "remove": [], "restore": [{"name": "read", "fields": [1]}]},
        {"upsert": ["source"], "remove": []},
        {"upsert": [], "remove": [{}]},
        {"other": []},
    ]:
        assert saved_request(None, json.dumps({"input": [], "tools": invalid})) is None


def test_check_compaction_usage_only_for_selected_matched_and_unambiguous_receipts(tmp_path):
    def event(id, n, thread="thread"):
        return {"type": "compacted", "payload": {
            "compaction_response_id": id,
            "latest_token_usage_record": {
                "thread_id": thread, "response_id": id,
                "usage": {"input_tokens": n, "cached_input_tokens": 60, "output_tokens": 4},
            },
            "replacement_history": ["not for the report"],
        }}
    stale = event("wrong", 100)
    stale["payload"]["compaction_response_id"] = "different"
    rows = [
        event("once", 100), event("once", 100), event("conflict", 500), event("conflict", 800),
        event("other", 2000, thread="not-selected"), stale, event("invalid", 1),
        {"type": "compacted", "payload": {}}, {"type": "event_msg", "payload": {}},
    ]
    path = tmp_path / "example.jsonl"
    path.write_text("\n".join(map(json.dumps, rows)))
    assert compaction_receipts([path], {"thread"}) == {
        "included_in_totals": False,
        "observations": {"confirmed": 1, "input_tokens": 100, "cache_hit_tokens": 60,
                         "cache_miss_tokens": 40, "output_tokens": 4, "conflicting": 1,
                         "unconfirmed": 2, "unidentified": 1},
    }


def test_wire_counts_sent_requests_after_rewrite_but_keeps_generations_separate():
    db = request_archive()
    request = {"input": [{"role": "user", "content": "仅用于离线核对"}]}
    events = [
        (1, {"kind": "withdrawn", "call_kind": "model_started", "data": {"call_id": "a"}}),
        (1, {"kind": "withdrawn", "call_kind": "model_progress", "data": {}}),
        (1, {"kind": "withdrawn", "call_kind": "model_started", "data": {"call_id": "b"}}),
        (1, {"kind": "withdrawn", "data": {}}),
        (2, {"kind": "model_started", "data": request}),
    ]
    for event_id, (generation, event) in enumerate(events, 1):
        db.execute(
            "INSERT INTO workspace_task_events VALUES ('t',?,?,?)",
            (generation, event_id, json.dumps(event)),
        )
        if event.get("call_kind") == "model_started":
            db.execute(
                "INSERT INTO workspace_model_requests VALUES (?,?)",
                (event_id, zlib.compress(json.dumps(request).encode())),
            )
    totals = read_tasks(db, ["reader"])
    wire = request_carryover(db, ["reader"])
    assert wire["available"] == sum(row["model_started"] for row in totals.values()) == 3
    assert wire["unavailable"] == 0
    assert wire["comparable_pairs"] == wire["adjacent_pairs"] == 1
    assert wire["generation_coverage"]["with_model_start"] == 2
    assert "仅用于离线核对" not in json.dumps(wire, ensure_ascii=False)
    assert request_carryover(db, ["other"])["available"] == 0
    db.close()


@pytest.mark.parametrize("echo", [True, False])
def test_confirmed_interval_goes_to_research_once_without_guessing_per_task_cost(
    tmp_path, capsys, echo,
):
    from scripts.check.assistant_cost import main

    db = request_archive()
    db.execute("INSERT INTO workspace_tasks VALUES ('followup', 'r')")

    def save(seq, task, snapshot=None, **extra):
        metrics = {"codex_thread_id": "thread", "codex_resumed": seq != 1, **extra}
        if snapshot is not None:
            metrics["codex_thread_usage"] = dict(
                zip(("input_tokens", "cached_input_tokens", "output_tokens"), snapshot, strict=True)
            )
        event = {"kind": "model_completed", "data": {"call_id": str(seq), "metrics": metrics}}
        db.execute(
            "INSERT INTO workspace_task_events VALUES (?,1,?,?)",
            (task, seq, json.dumps(event)),
        )

    save(1, "t", (100, 60, 10))
    if echo:
        save(2, "t", (100, 60, 10), codex_interrupted=True)
    else:
        save(2, "t", (151, 90, 14), codex_usage_incomplete=True)
    save(3, "followup", (300, 210, 30))
    save(4, "followup", (320, 220, 40))
    save(5, "followup", codex_not_sent=True)
    db.commit()
    target = tmp_path / "cost.sqlite"
    with sqlite3.connect(target) as output:
        db.backup(output)
    output.close()
    db.close()

    main([str(target), "--researches", "--tasks", "--codex-steps"])
    data = json.loads(capsys.readouterr().out)
    assert data["researches"] == {"r": data["totals"]}
    assert data["totals"]["codex_input_tokens"] == 320
    assert data["totals"]["codex_cache_hit_tokens"] == 220
    assert data["totals"]["codex_cache_miss_tokens"] == 100
    assert data["totals"]["codex_output_tokens"] == 40
    assert data["totals"]["codex_weighted_tokens"] == 260
    assert data["totals"]["not_sent"] == 1
    assert data["tasks"]["t/1"]["codex_weighted_tokens"] == 80
    assert data["tasks"]["followup/1"]["codex_weighted_tokens"] == 50
    assert data["unattributed_by_research"]["r"]["codex_weighted_tokens"] == 130
    assert [step["weighted_tokens"] for step in data["codex_steps"]] == [80, None, None, 50]


def test_research_totals_keep_users_and_repeated_thread_names_separate():
    db = request_archive()
    db.executescript("""
        INSERT INTO users VALUES ('v','Other');
        INSERT INTO workspace_researches VALUES ('other','v');
        INSERT INTO workspace_tasks VALUES ('second','other');
    """)
    for index, task in enumerate(("t", "second"), 1):
        metrics = {
            "codex_thread_id": "test-thread",
            "codex_resumed": False,
            "codex_thread_usage": {
                "input_tokens": index * 100, "cached_input_tokens": 50, "output_tokens": 1,
            },
        }
        event = {"kind": "model_completed", "data": {"metrics": metrics}}
        db.execute(
            "INSERT INTO workspace_task_events VALUES (?,1,?,?)", (task, index, json.dumps(event))
        )
    all_studies, selected = {}, {}
    read_tasks(db, [], researches=all_studies)
    read_tasks(db, ["Reader"], researches=selected)
    db.close()
    usage = {k: v["codex_weighted_tokens"] for k, v in all_studies.items()}
    assert usage == {"r": 54, "other": 154}
    assert selected == {"r": all_studies["r"]}


def test_replayed_steps_actual_calculations_and_unique_responses(tmp_path):
    db = request_archive()
    db.execute("INSERT INTO workspace_tasks VALUES ('followup','r')")
    sequence = 0

    def emit(kind, task="t", *, old=False, **data):
        nonlocal sequence
        sequence += 1
        row = {"kind": kind, "data": data}
        if old:
            row.update(kind="withdrawn", call_kind=kind)
        db.execute(
            "INSERT INTO workspace_task_events VALUES (?,1,?,?)",
            (task, sequence, json.dumps(row)),
        )

    fields = ("input_tokens", "cached_input_tokens", "output_tokens")

    def usage(n):
        return dict(zip(fields, (10*n, 6*n, 2*n), strict=True))

    def receipt(turn, n):
        return dict(codex_thread_id="same", codex_turn_id=turn, codex_resumed=n != 3,
                    codex_thread_usage=usage(n))

    for _ in range(2):
        emit("message", old=True, source="initial_question", operation_id="opening")
        emit("model_started", old=True, call_id="x")
        emit("model_completed", old=True, call_id="x", metrics=receipt("before", 3))
        emit("decision", function_call_id="discover", model_call_id="x",
             decision={"step": {"kind": "tools"}})
        emit("decision", function_call_id="read", model_call_id="x",
             decision={"step": {"kind": "tool"}})
        emit("tool_started", old=True, invocation_id="read")
        emit("tool_completed", old=True, invocation_id="read", result_ref="same")
        emit("code_work", old=True, run_id="a", status="running")
    emit("message", "followup", source="host")
    emit("evidence_reused", "followup", invocation_id="reread", result_ref="same")
    emit("code_work", "followup", run_id="a", status="succeeded")
    emit("code_work", "followup", run_id="a", status="succeeded")
    emit("code_work", "followup", run_id="b", status="queued")
    emit("model_completed", "followup", call_id="y", metrics=receipt("resumed", 4))
    emit("decision", "followup", function_call_id="discover", model_call_id="y",
         decision={"step": {"kind": "tools"}})
    emit("late_model_completed", "followup", call_id="y", metrics=receipt("resumed", 4))
    records = [
        json.dumps(dict(type="token_usage_record", payload=dict(
            thread_id="same", turn_id="resumed" if i == 4 else "before",
            response_id=f"response{i}", usage=usage(1), thread_token_usage=usage(i),
        ))) for i in range(1, 5)
    ]
    rollout = tmp_path / "usage.jsonl"
    rollout.write_text("\n".join(records[::-1]))
    summaries = {}
    steps = []
    audit = {}
    read_tasks(db, [], codex_steps=steps, researches=summaries, rollouts=[rollout, rollout],
               receipt_audit=audit)
    totals = summaries["r"]
    assert [s["model_responses"] for s in steps] == [3, 1]
    assert audit["duplicates"] == audit["model_responses"] == 4
    assert totals["codex_input_tokens"] == 40
    assert totals["model_started"] == totals["user_questions"] == 1
    assert totals["codex_executions"] == totals["tool_calls"] == 2
    assert totals["steps_with_discovery"] == totals["tool_discovery"] == 2
    assert totals["discovery_only_steps"] == 1
    assert totals["calculations"] == totals["successful_calculations"] == 1

    # One missing response must not silently change a three-response turn to two.
    rollout.write_text("\n".join(records[1:]))
    steps = []
    read_tasks(db, [], codex_steps=steps, rollouts=[rollout])
    assert [s["model_responses"] for s in steps] == [None, 1]
    assert steps[0]["usage"]["input_tokens"] == 30
    # An inconsistent copy cannot be used as an extra receipt or override either original.
    bad = json.loads(records[0])
    bad["payload"]["usage"] = usage(2)
    rollout.write_text("\n".join([*records, json.dumps(bad), "{\"token_usage_record\""]))
    steps = []
    audit = {}
    read_tasks(db, [], codex_steps=steps, rollouts=[rollout], receipt_audit=audit)
    assert audit["conflicting"] == audit["unreadable"] == 1
    assert [s["model_responses"] for s in steps] == [None, 1]
    # An invalid intermediate reading is not rescued by an exact final sum.
    bad = json.loads(records[1])
    bad["payload"]["thread_token_usage"]["input_tokens"] += 1
    rollout.write_text("\n".join([records[0], json.dumps(bad), *records[2:]]))
    steps = []
    read_tasks(db, [], codex_steps=steps, rollouts=[rollout], receipt_audit=audit)
    assert audit["inconsistent_turns"] == 1
    assert [s["model_responses"] for s in steps] == [None, 1]
    db.close()


def test_compaction_responses_count_once_for_both_transport_accounting_modes(tmp_path):
    # In a live CLI turn the compaction appeared as its own response AND as
    # latest_token_usage_record. Only the second response increased the journal.
    from scripts.check.assistant_receipts import match_rollouts

    def counts(n):
        return dict(input_tokens=10 * n, cached_input_tokens=n, output_tokens=n)

    def step(turn, delta, end):
        return dict(thread="t", turn=turn, total=counts(end), usage=dict(
            input_tokens=10 * delta, cache_hit_tokens=delta,
            cache_miss_tokens=9 * delta, output_tokens=delta,
        ))

    def record(turn, response, n, within, total):
        return dict(type="token_usage_record", payload=dict(
            thread_id="t", turn_id=turn, response_id=response,
            usage=counts(n), turn_token_usage=counts(within), thread_token_usage=counts(total),
        ))

    compact = record("b", "summary", 3, 3, 4)
    marker = dict(type="compacted", payload=dict(
        compaction_response_id="summary", latest_token_usage_record=compact["payload"],
    ))
    rows = [record("a", "first", 1, 1, 1), compact, marker, record("b", "reply", 2, 5, 6),
            record("c", "after", 4, 4, 10)]
    path = tmp_path / "compact.jsonl"
    path.write_text("\n".join(map(json.dumps, reversed(rows))))
    for included, n in ((True, 5), (False, 2)):
        steps = [step("a", 1, 1), step("b", n, n + 1), step("c", 4, n + 5)]
        audit = match_rollouts([path, path], steps)
        assert audit["model_responses"] == 4 and audit["compaction_responses"] == 1
        assert [row["model_responses"] for row in steps] == [1, 2, 1]
        assert steps[1]["compaction_in_journal"] is included
        assert steps[1]["compaction_usage"]["input_tokens"] == 30
        assert steps[1]["usage"]["input_tokens"] == 10 * n
        assert sum(s["model_usage"]["input_tokens"] for s in steps) == 100
        db = request_archive()
        for seq, entry in enumerate(steps):
            metrics = dict(codex_thread_id="t", codex_turn_id=entry["turn"],
                           codex_thread_usage=entry["total"], codex_resumed=bool(seq))
            event = dict(kind="model_completed", data=dict(call_id=str(seq), metrics=metrics))
            db.execute(
                "INSERT INTO workspace_task_events VALUES ('t',1,?,?)", (seq, json.dumps(event))
            )
        detail = {}
        stats = read_tasks(db, [], rollouts=[path, path], receipt_audit=detail)["t/1"]
        db.close()
        assert stats["codex_input_tokens"] == (100 if included else 70)
        assert stats["reconciled_input_tokens"] == 100
        assert detail["compaction_by_journal"] == {
            "included" if included else "excluded": {
                "responses": 1, "input_tokens": 30, "cache_hit_tokens": 3,
                "cache_miss_tokens": 27, "output_tokens": 3,
            }
        }

    # Do not infer a compaction from a coincidental delta or trust an incomplete turn.
    for missing in (compact, marker):
        path.write_text("\n".join(json.dumps(row) for row in rows if row != missing))
        attempt = step("b", 2, 3)
        match_rollouts([path], [attempt])
        assert attempt["model_responses"] is None

    # A matching grand total cannot fix an impossible intermediate turn reading.
    broken = json.loads(json.dumps(rows))
    broken[1]["payload"]["turn_token_usage"] = counts(2)
    path.write_text("\n".join(map(json.dumps, broken)))
    attempt = step("b", 5, 6)
    assert match_rollouts([path], [attempt])["inconsistent_turns"] == 1
    assert attempt["model_responses"] is None

    # Sorting the two series independently could accept contradictory sequences.
    for first, last in [(5, 2), (10, None)]:
        broken = json.loads(json.dumps(rows))
        broken[1]["payload"]["turn_token_usage"] = counts(first)
        broken[3]["payload"]["turn_token_usage"] = counts(last) if last else None
        path.write_text("\n".join(map(json.dumps, broken)))
        attempt = step("b", 5, 6)
        assert match_rollouts([path], [attempt])["inconsistent_turns"] == 1
        assert attempt["model_responses"] is None

    # The same token amount on a different turn cannot identify a compression.
    broken = json.loads(json.dumps(rows))
    broken[2]["payload"]["latest_token_usage_record"]["turn_id"] = "other"
    path.write_text("\n".join(map(json.dumps, broken)))
    attempt = step("b", 2, 3)
    assert match_rollouts([path], [attempt])["conflicting"] == 1
    assert attempt["model_responses"] is None

    # A marker without the corresponding response makes the whole turn uncertain,
    # even if its earlier prefix exactly matches the reported count.
    prefix = [record("b", "prefix", 1, 1, 1), marker]
    path.write_text("\n".join(map(json.dumps, prefix)))
    attempt = step("b", 1, 1)
    assert match_rollouts([path], [attempt])["unpaired_compactions"] == 1
    assert attempt["model_responses"] is None
