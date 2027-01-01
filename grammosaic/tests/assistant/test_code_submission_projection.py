"""Immutable execution declarations reuse only their actual supplied native call."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from grammosaic.assistant.tasks.session import SessionPrompt, reference_code_submission
from grammosaic.assistant.workflows.code_feedback import code_run_feedback


def test_inline_receipt_uses_portable_frames_and_defers_machine_identifiers():
    import sys

    import research_methods

    package = Path(research_methods.__file__).resolve().parent
    runtime = Path(sys.prefix).resolve()
    value = {
        "id": "X", "status": "failed",
        "environment": {
            "executable": str(runtime / "bin/python"), "python_version": "3.12",
            "runtime_sha256": "abc", "invocation_sha256": "def", "file_limit_bytes": 100,
            "runtime_matches_original": False,
        },
        "stderr": (
            '  File "/work/scripts/measure.py", line 15\n'
            f'  File "{package}/sampling.py", line 20\n'
            f'  File "{runtime}/lib/stdlib.py", line 44\n'
            'ValueError: unknown column\n'
        ),
    }
    before = deepcopy(value)
    result = code_run_feedback({"result_ref": "E3"}, "code.execute", {}, value)
    view = result["data"]["value"]
    assert view["environment"] == {
        "python_version": "3.12", "file_limit_bytes": 100, "runtime_matches_original": False,
    }
    assert view["stderr"] == (
        '  File "/work/scripts/measure.py", line 15\n'
        '  File "research_methods/sampling.py", line 20\n'
        '  File "<runtime>/lib/stdlib.py", line 44\n'
        'ValueError: unknown column\n'
    )
    for field in ("environment", "stderr"):
        assert result["detail_reads"][field]["arguments"]["result_ref"] == f"E3#/data/value/{field}"
    assert value == before


def test_failed_workspace_receipt_pins_traceback_reads_and_preserves_helper_bindings():
    value = {
        "id": "failed-run", "status": "failed", "title": "Calculate", "language": "python",
        "analysis": {"id": "analysis"},
        "workspace_snapshot": {"entry": "main.py", "files": {"main.py": "rev-a", "helper.py": "rev-b"}},
        "code": "from helper import calc\nresult = calc()\n",
        "stderr": "long log\n" * 1000 + (
            '  File "/work/scripts/main.py", line 2, in <module>\n'
            '  File "/work/scripts/helper.py", line 11, in calc\n'
            '  File "/work/scripts/not-in-snapshot.py", line 1, in calc\n'
            'ValueError: expected rows\n'
        ),
        "files": [{"name": "data.csv"}], "resolved_files": [{"name": "data.csv"}],
        "artifacts": [{"name": "intermediate.csv"}],
    }
    projected = code_run_feedback({"result_ref": "E1"}, "code.read", {}, value)
    view = projected["data"]["value"]
    failure = view["failure"]
    assert failure["message"] == "ValueError: expected rows"
    main, helper = failure["locations"]
    assert main["context"][-1] == {"line": 2, "text": "result = calc()"}
    assert helper["line"] == 11
    assert helper["context_read"]["arguments"] == {
        "action": "read", "name": "helper.py", "revision": "rev-b", "start_line": 8, "line_count": 7,
    }
    assert failure["retry"]["arguments"] == {
        "title": "Calculate", "language": "python", "analysis_id": "analysis",
        "workspace_snapshot": view["workspace_snapshot"], "inherit_inputs_from_run_id": "failed-run",
    }
    assert view["workspace_import"]["arguments"]["from_run_id"] == "failed-run"
    assert len(view["stderr"]) < len(value["stderr"])
    assert projected["detail_reads"]["stderr"]["arguments"] == {"result_ref": "E1#/data/value/stderr"}
    assert projected["artifact_reads"][0]["arguments"] == {"run_id": "failed-run", "name": "intermediate.csv"}


def test_failed_workspace_receipt_with_unresolved_files_explains_retry_block():
    value = {
        "id": "run", "status": "failed", "error": "The data file could not be mounted",
        "workspace_snapshot": {"entry": "main.R", "files": {"main.R": "rev"}},
        "files": [{"name": "data.csv"}], "resolved_files": [],
    }
    failure = code_run_feedback({"result_ref": "E1"}, "code.execute", {}, value)["data"]["value"]["failure"]
    assert "retry" not in failure
    assert "required inputs explicitly" in failure["input_block"]
    assert failure["message"] == value["error"]

    value.update(files=[], stderr="Error in source: /work/scripts/main.R:7:13: unexpected symbol")
    failure = code_run_feedback({"result_ref": "E2"}, "code.execute", {}, value)["data"]["value"]["failure"]
    assert failure["locations"][0]["line"] == 7
    assert failure["retry"]["arguments"] == {
        "workspace_entry": "main.R", "inherit_inputs_from_run_id": "run",
    }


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


def test_frozen_input_alias_reads_original_and_remounts_the_local_copy():
    receipt = code_run_feedback({"result_ref": "run-result"}, "code.read", {}, {
        "id": "comparison", "status": "succeeded",
        "files": [{"name": "prior", "input_name": "folds", "kind": "run_input", "run_id": "old"}],
        "resolved_files": [{"name": "prior", "sha256": "digest", "kind": "artifact"}],
    })
    value = receipt["data"]["value"]
    assert value["files"][0]["source_read"]["arguments"] == {"run_id": "old", "input_file": "folds"}
    assert value["resolved_files"][0]["mount_again"] == {
        "kind": "run_input", "run_id": "comparison", "name": "prior", "input_name": "prior",
    }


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


@pytest.mark.parametrize("tool", ["code.read", "code.execute"])
def test_run_overview_preserves_bound_shape_and_defers_row_examples(tool):
    from grammosaic.research.code_inputs import file_preview

    preview = file_preview(b'{"rows":[{"language":"eng","value":3}]}', "json")
    frozen = {"name": "data", "kind": "run_input", "sha256": "digest", "preview": preview}
    receipt = code_run_feedback({"result_ref": "E1"}, tool, {}, {
        "id": "run-a", "resolved_files": [frozen],
    })
    entry, = receipt["data"]["value"]["resolved_files"]
    rows = entry["preview"]["structure"]["collections"]["rows"]
    assert rows["count"] == 1 and rows["first_item"]["fields"] == ["language", "value"]
    assert "example_fields" not in rows["first_item"]
    assert entry["preview_read"]["arguments"] == {"run_id": "run-a", "input_file": "data"}
    assert preview["structure"]["collections"]["rows"]["first_item"]["example_fields"]["value"] == 3


@pytest.mark.parametrize(
    "suffix,trace",
    [
        ("py", '  File "/work/scripts/{path}", line 2'),
        ("R", 'Error in source: scripts/{path}:2:8: unexpected symbol'),
    ],
)
def test_workspace_traceback_requires_the_exact_mounted_path(suffix, trace):
    entry, helper = "a/main." + suffix, "b/deep/main." + suffix
    value = {
        "id": "run", "status": "failed",
        "workspace_snapshot": {"entry": entry, "files": {entry: "entry", helper: "helper"}},
        "stderr": "\n".join(trace.format(path=p) for p in (
            helper, "main." + suffix, "a/../" + helper, "missing/main." + suffix,
        )),
    }
    view = code_run_feedback({"result_ref": "E1"}, "code.execute", {}, value)["data"]["value"]
    site, = view["failure"]["locations"]
    assert (site["name"], site["revision"], site["line"]) == (helper, "helper", 2)
    assert site["context_read"]["arguments"]["name"] == helper
    assert "context" not in site
