import json
import sqlite3
import zlib

from scripts.check.assistant_cost import canonical_request, read_tasks, request_carryover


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
        ("tool_completed", {"duration_ms": 14, "status": "error"}),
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
