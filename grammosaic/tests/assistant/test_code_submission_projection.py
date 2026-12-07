"""Immutable execution declarations reuse only their actual supplied native call."""

import json
from copy import deepcopy

import pytest

from grammosaic.assistant.tasks.session import SessionPrompt, reference_code_submission


@pytest.mark.parametrize("tool", ["code.execute", "code.read"])
def test_stdout_requested_for_next_decision_is_delivered_whole_and_remains_addressable(tool):
    from grammosaic.assistant.workflows.code_feedback import code_run_feedback

    original = {"id": "saved", "status": "succeeded", "stdout": "observed: 105 of 321\n"}
    result = {"tool": tool, "status": "ok", "result_ref": "E1", "input": {"return_stdout": True}}
    projected = code_run_feedback(result, tool, {}, original)
    assert projected["data"]["value"]["stdout"] == original["stdout"]
    ordinary = code_run_feedback({**result, "input": {}}, tool, {}, original)
    assert "stdout" not in ordinary["data"]["value"]
    assert ordinary["detail_reads"]["stdout"]["arguments"] == {"result_ref": "E1#/data/value/stdout"}


def example(name="code__execute"):
    submitted = {
        "science_choices": {"method": "Exact estimator " * 40, "rationale": "Author reason"},
        "files": [{"name": "source.csv", "run_id": "earlier", "kind": "run_input"}],
        "operation_basis": {"reason": "Scientific reason " * 30},
        "code": "print('actual calculation')\n" * 40,
        "title": "Actual research",
        "background": True,
        "timeout_seconds": 30,
    }
    call = {
        "type": "function_call",
        "name": name,
        "call_id": "execute-1",
        "arguments": json.dumps(submitted),
    }
    value = {
        **deepcopy(submitted),
        "id": "run-1",
        "status": "failed",
        "error": "Actual exception",
        "stderr": "Actual traceback",
        "exit_code": 1,
        "artifacts": [{"name": "diagnostic.json", "sha256": "actual"}],
        "resolved_files": [{"name": "source.csv", "sha256": "bound-hash"}],
        "estimated_result": {"mean": 0.75},
    }
    receipt = {"tool": "code.execute", "status": "ok", "data": {"value": value}}
    return submitted, call, receipt


@pytest.mark.parametrize("name", ["code.execute", "code__execute"])
def test_projection_reconstructs_exact_declarations_without_hiding_calculation_or_failure(name):
    submitted, call, receipt = example(name)
    original = deepcopy(receipt)
    projected = reference_code_submission(receipt, "execute-1", [call])
    view = projected["data"]["value"]
    origin = view["submitted_fields_from_call"]
    assert origin["call_id"] == "execute-1"
    rebuilt = {k: v for k, v in view.items() if k != "submitted_fields_from_call"}
    rebuilt.update({key: submitted[key] for key in origin["fields"]})
    assert rebuilt == receipt["data"]["value"]
    for key in ("error", "stderr", "exit_code", "artifacts", "resolved_files", "estimated_result"):
        assert view[key] == receipt["data"]["value"][key]
    assert receipt == original


@pytest.mark.parametrize("change", ["redacted", "default", "json_type", "resolved_files"])
def test_changed_effective_fields_and_redacted_rationale_are_retained(change):
    _, call, receipt = example()
    value = receipt["data"]["value"]
    if change == "redacted":
        value["science_choices"].pop("rationale")
        key = "science_choices"
    elif change == "default":
        value["timeout_seconds"] = 120
        key = "timeout_seconds"
    elif change == "json_type":
        value["background"] = 1
        key = "background"
    else:
        value["files"][0]["kind"] = "resolved_source"
        key = "files"
    view = reference_code_submission(receipt, "execute-1", [call])["data"]["value"]
    assert key not in view["submitted_fields_from_call"]["fields"]
    assert view[key] == value[key]


@pytest.mark.parametrize(
    "boundary", ["no_origin", "other_call", "other_tool", "read", "error", "invalid_arguments"]
)
def test_missing_or_unconfirmed_origins_do_not_replace_content(boundary):
    _, call, receipt = example()
    exchanges = [call]
    if boundary == "no_origin":
        exchanges = []  # A new invocation or dropped pre-handoff batch.
    elif boundary == "other_call":
        call["call_id"] = "another-execution"
    elif boundary == "other_tool":
        call["name"] = "code.read"
    elif boundary == "read":
        receipt["tool"] = "code.read"
    elif boundary == "error":
        receipt["status"] = "error"
    else:
        call["arguments"] = "not JSON"
    assert reference_code_submission(receipt, "execute-1", exchanges) is receipt


def test_prompt_projects_only_actual_current_segment_call_not_submitted_argument_hint():
    _, call, receipt = example()
    prompt = SessionPrompt({}, [], None)
    prompt.extend([call])
    prompt.append_output("execute-1", receipt, submitted={"science_choices": "incorrect hint"})
    value = json.loads(prompt.exchanges[-1]["output"])["data"]["value"]
    assert "science_choices" in value["submitted_fields_from_call"]["fields"]
    prompt = SessionPrompt({}, [], None)
    prompt.append_output("execute-1", receipt, submitted=json.loads(call["arguments"]))
    assert (
        "submitted_fields_from_call"
        not in json.loads(prompt.exchanges[-1]["output"])["data"]["value"]
    )


def test_handoff_keeps_paired_origin_and_dropped_batches_cannot_supply_later_read():
    _, call, receipt = example()
    prompt = SessionPrompt({}, [], None)
    prompt.extend([call])
    prompt.append_output("execute-1", receipt)
    first_output = deepcopy(prompt.exchanges[-1])
    prompt.handoff(0, [], "task", 1)
    assert prompt.exchanges[0] == call
    assert prompt.exchanges[1] == first_output
    start = len(prompt.exchanges)
    prompt.extend(
        [
            {
                "type": "function_call",
                "name": "code__read",
                "call_id": "read-1",
                "arguments": json.dumps({"run_id": "run-1"}),
            }
        ]
    )
    read = {**receipt, "tool": "code.read"}
    prompt.append_output("read-1", read)
    assert prompt.exchanges[1] == first_output
    prompt.handoff(start, [], "task", 1)
    assert all(item.get("call_id") != "execute-1" for item in prompt.exchanges)
    view = json.loads(prompt.exchanges[-1]["output"])["data"]["value"]
    assert "submitted_fields_from_call" not in view
    assert view == receipt["data"]["value"]


def test_evidence_directory_identifies_explicit_stdout_and_keeps_the_exact_reader():
    from grammosaic.assistant.workflows.evidence_directory import evidence_reading

    result = {"tool": "code.execute", "status": "ok", "result_ref": "E1",
              "input": {"return_stdout": True}, "data": {"value": {"id": "run", "status": "succeeded", "stdout": "12 of 45"}}}
    entry = evidence_reading(result, {"E1": result})
    assert entry["reading_kind"] == "execution_output"
    assert entry["stdout_read"]["arguments"]["result_ref"] == "E1#/data/value/stdout"
    result["input"] = {}
    assert evidence_reading(result, {"E1": result})["reading_kind"] == "execution_receipt"


def test_matching_input_overview_supplies_exact_read_and_database_scope():
    from grammosaic.assistant.workflows.code_feedback import code_run_feedback

    file = {"kind": "matching", "name": "renamed", "provenance": {
        "language_source": "grambank", "society_collection_id": "dplace-dataset-ea",
    }}
    receipt = code_run_feedback({"result_ref": "run-result"}, "code.read", {}, {
        "id": "run", "status": "succeeded", "resolved_files": [file],
    })
    entry, = receipt["data"]["value"]["resolved_files"]
    assert entry["assignment_read"] == {
        "tool": "code.read", "arguments": {"run_id": "run", "matching_file": "renamed"},
        **file["provenance"],
    }
