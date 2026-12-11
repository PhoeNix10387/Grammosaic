import json
from types import SimpleNamespace

from grammosaic.assistant.tasks.session import SessionPrompt


def start():
    frame = {
        "current_request": {"source": "actual_user_message", "text": "Compare the observations."},
        "expert_guidance": [{"id": "expert", "text": "Use all observations."}],
    }
    session = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: []))
    session.messages("Guide", [], [])
    return session


def response(session, *ids):
    index = len(session.exchanges)
    session.extend(
        [
            {"type": "reasoning", "encrypted_content": "opaque-response-state" * 100},
            *(
                {
                    "type": "function_call",
                    "call_id": identity,
                    "name": "evidence__result",
                    "arguments": json.dumps({"result_ref": identity + "-original"}),
                }
                for identity in ids
            ),
        ]
    )
    return index


def receipt(session, identity, text):
    session.append_output(
        identity,
        {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": identity,
            "data": {"value": text},
            "original_read": {
                "tool": "evidence.result",
                "arguments": {"result_ref": identity + "-original"},
            },
        },
    )


def test_new_decision_keeps_question_evidence_and_current_expert_adoption():
    session = start()
    index = response(session, "A", "B")
    receipt(session, "B", "Complete source passage B")
    receipt(session, "A", {"denominator": 31, "scope": "paired languages"})
    session.close_read_batch(index)
    session.frame["expert_guidance"][0]["text"] = "Count each language once."
    request = session.messages("Guide", [], [])
    assert [item["role"] for item in request] == ["system", "developer", "user"]
    assert json.loads(request[1]["content"])["expert_guidance"] == session.frame["expert_guidance"]
    assert "Use all observations." not in str(request)
    question, packet = request[2]["content"]
    assert question["text"] == "Compare the observations."
    reads = {item["call_id"]: item for item in json.loads(packet["text"])["workbench_readings"]}
    assert reads["A"]["receipt"]["data"]["value"] == {
        "denominator": 31,
        "scope": "paired languages",
    }
    assert reads["B"]["receipt"]["data"]["value"] == "Complete source passage B"
    assert reads["B"]["receipt"]["original_read"]["arguments"] == {"result_ref": "B-original"}
    assert "opaque-response-state" not in str(request)
    assert "opaque-response-state" in str(session.exchanges)
    assert request == session.messages("Guide", [], [])


def test_unfinished_parallel_or_failed_reads_keep_their_native_dependencies():
    session = start()
    index = response(session, "A", "B")
    receipt(session, "B", 8)
    session.close_read_batch(index)
    partial = session.messages("Guide", [], [])
    assert "opaque-response-state" in str(partial)
    assert "workbench_readings" not in str(partial[-1])
    session.append_output("A", {"status": "error", "error": "unavailable"})
    session.close_read_batch(index)
    completed = session.messages("Guide", [], [])
    assert completed[-1]["call_id"] == "A"
    assert completed[-1]["type"] == "function_call_output"
    assert "opaque-response-state" in str(completed)


def test_fresh_read_segment_keeps_native_suffix_with_a_later_correction():
    session = start()
    index = response(session, "first")
    receipt(session, "first", "observation")
    session.close_read_batch(index)
    first = session.messages("Guide", [], [])
    index = response(session, "second")
    session.append_output("second", {"status": "error", "error": "need exact edition"})
    session.close_read_batch(index)
    session.frame["expert_guidance"] = [{"id": "expert", "text": "Use the revised edition."}]
    next_request = session.messages("Guide", [], [])
    assert next_request[:3] == first
    assert next_request[3:] == session.exchanges[index:]
    assert next_request[3]["type"] == "reasoning"
    assert "Use the revised edition." in next_request[-1]["content"]


def test_historical_state_reference_and_provider_annotations_stay_native():
    session = start()
    index = response(session, "memory")
    session.append_output(
        "memory",
        {
            "status": "ok",
            "result_ref": "E1",
            "supplied_context_entries": ["prior-judgment"],
        },
    )
    session.close_read_batch(index)
    session.frame["expert_guidance"] = [{"id": "expert", "text": "Revised interpretation"}]
    observed = session.messages("Guide", [], [])
    assert observed[-2]["call_id"] == "memory"
    assert "Revised interpretation" in observed[-1]["content"]

    session = start()
    cited = {
        "type": "message",
        "content": [
            {"type": "output_text", "text": "A source.", "annotations": [{"type": "url_citation"}]},
        ],
    }
    session.extend(
        [
            cited,
            {
                "type": "function_call",
                "call_id": "A",
                "name": "evidence__result",
                "arguments": "{}",
            },
        ]
    )
    receipt(session, "A", "Passage")
    session.close_read_batch(0)
    assert cited in session.messages("Guide", [], [])


def test_explicit_selection_survives_across_reads_and_cold_detail_can_be_reopened():
    session = start()
    for identity in ["A", "B", "C", "D", "E"]:
        index = response(session, identity)
        receipt(session, identity, {"original_body": identity * 500})
        if identity == "A":
            assert session.readings.select(["A"]) == []
        session.close_read_batch(index)
        request = session.messages("Guide", [], [])
    packet = json.loads(request[2]["content"][1]["text"])["workbench_readings"]
    by_id = {item["call_id"]: item["receipt"] for item in packet}
    assert by_id["A"]["data"]["value"]["original_body"] == "A" * 500
    assert by_id["E"]["data"]["value"]["original_body"] == "E" * 500
    assert "data" not in by_id["B"]
    assert by_id["B"]["original_read"]["tool"] == "evidence.result"
    assert session.readings.select(["B"]) == []
    request = session.messages("Guide", [], [])
    packet = json.loads(request[2]["content"][1]["text"])["workbench_readings"]
    assert next(item for item in packet if item["call_id"] == "B")["receipt"]["data"]["value"] == {
        "original_body": "B" * 500
    }


def test_code_work_retires_closed_batches_with_saved_arguments_and_local_diagnostics():
    session = start()
    source = "x = 1\n" * 200
    session.extend([
        {"type": "reasoning", "encrypted_content": "write-deliberation" * 200},
        {"type": "function_call", "call_id": "write", "name": "code__workspace",
         "arguments": json.dumps({"action": "create", "name": "calc.py", "text": source})},
        {"type": "function_call", "call_id": "sibling", "name": "evidence__result",
         "arguments": '{"result_ref":"source"}'},
    ])
    session.append_output("write", {
        "tool": "code.workspace", "status": "ok", "result_ref": "E-write",
        "data": {"value": {"name": "calc.py", "revision": "rev-one"}},
    }, is_read=False)
    receipt(session, "sibling", "A rare source detail.")
    session.close_read_batch(0, code_work=True, read_only=False)
    session.frame["expert_guidance"][0]["text"] = "Limit the comparison to paired observations."
    request = session.messages("Guide", [], [])
    assert [item["role"] for item in request] == ["system", "developer", "user"]
    question, packet = request[2]["content"]
    assert question["text"] == "Compare the observations."
    assert "paired observations" in request[1]["content"]
    assert "Use all observations" not in str(request)
    reads = {entry["call_id"]: entry for entry in json.loads(packet["text"])["workbench_readings"]}
    assert reads["write"]["arguments_read"] == {
        "tool": "evidence.result", "arguments": {"result_ref": "E-write#/input"},
    }
    assert reads["write"]["receipt"]["data"]["value"]["revision"] == "rev-one"
    assert reads["sibling"]["receipt"]["data"]["value"] == "A rare source detail."
    assert "write-deliberation" not in str(request)
    assert "x = 1" not in str(request)
    assert "x = 1" in str(session.exchanges)

    index = len(session.exchanges)
    bad_json = '{"workspace_entry":"calc.py",}'
    session.extend([
        {"type": "reasoning", "encrypted_content": "retry-deliberation" * 200},
        {"type": "function_call", "call_id": "bad", "name": "code__execute",
         "arguments": bad_json},
    ])
    session.close_read_batch(index, read_only=False)
    assert any(item.get("type") == "reasoning" for item in session.messages("Guide", [], []))
    session.append_output("bad", {
        "status": "invalid_parameters", "diagnostic": "Trailing comma at column 30.",
    })
    session.close_read_batch(index, read_only=False)
    request = session.messages("Guide", [], [])
    assert len(request) == 3
    packet = json.loads(request[2]["content"][1]["text"])["workbench_readings"]
    assert packet[-1] == {
        "call_id": "bad", "tool": "code.execute", "arguments": bad_json,
        "receipt": {"status": "invalid_parameters", "diagnostic": "Trailing comma at column 30."},
    }
    assert "retry-deliberation" not in str(request)


def test_code_work_does_not_cross_an_unretired_operation_or_historical_context():
    session = start()
    index = response(session, "closed")
    receipt(session, "closed", "A prior observation.")
    session.close_read_batch(index, code_work=True, read_only=False)
    prefix = session.messages("Guide", [], [])

    index = len(session.exchanges)
    session.extend([
        {"type": "reasoning", "encrypted_content": "operation-state" * 200},
        {"type": "function_call", "call_id": "operation", "name": "research__actions",
         "arguments": '{"operation_id":"opaque"}'},
    ])
    session.append_output("operation", {
        "status": "ok", "tool": "research.actions", "result_ref": "E-action",
    }, is_read=False)
    session.close_read_batch(index, read_only=False, code_compatible=False)
    assert session.messages("Guide", [], [])[:3] == prefix

    after_operation = len(session.exchanges)
    response(session, "new-read")
    receipt(session, "new-read", "A later observation.")
    session.close_read_batch(after_operation)
    session.frame["expert_guidance"][0]["text"] = "Keep the later amendment."
    request = session.messages("Guide", [], [])
    assert request[:3] == prefix
    assert request[3:] == session.exchanges[index:]
    assert "operation-state" in str(request)
    assert "Keep the later amendment." in request[-1]["content"]
