"""Segment-local reuse preserves scientific differences and exact detail reads."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.segment_supply import (
    memory_prompt,
    segment_evidence_index,
    segment_feedback,
)
from grammosaic.assistant.workflows.tool_feedback import (
    compact,
)


def receipt(tool, value, reference):
    return {
        "tool": tool,
        "status": "ok",
        "result_ref": reference,
        "input": {},
        "data": {"value": value},
    }


def test_memory_reuse_handles_default_readers_and_preserves_a_different_origin():
    shared = {
        "id": "record-id",
        "source_task": "source",
        "origin": {"actor": "assistant", "task_id": "source", "message_event_id": 4},
        "summary": "An attested contrast",
        "read": {"tool": "research.record.read", "arguments": {"record_id": "record-id"}},
    }
    custom = {
        **shared,
        "id": "other-record",
        "origin": {**shared["origin"], "task_id": "earlier"},
        "read": {"tool": "workspace.activity.source", "arguments": {"id": "other-record"}},
    }
    opening = memory_prompt({"entries": [shared, custom]})
    assert opening["entries"][0] == {
        "id": "record-id",
        "source_task": "source",
        "origin": {"actor": "assistant", "same_task": True, "message_event_id": 4},
        "summary": "An attested contrast",
        "read_by_id": True,
    }
    assert opening["entries"][1] == custom
    changed = {**custom, "summary": "A qualified contrast"}
    reader = {"tool": "evidence.result", "arguments": {"result_ref": "original"}}
    explicit = receipt(
        "research.memory",
        {"entries": [{**shared, "entry_read": reader}, {**changed, "entry_read": reader}]},
        "result:memory",
    )
    shown = segment_feedback(explicit, context={"research_memory": opening}, supplied={})
    assert shown["data"]["value"]["entries"] == [
        {"id": "record-id", "supplied_from": "research_memory.entries", "entry_read": reader},
        {**changed, "entry_read": reader},
    ]
    assert "read" in explicit["data"]["value"]["entries"][0]


def readings():
    reference = {"id": "db:X", "sha256": "digest-a"}
    measurement = {
        "id": "db:X",
        "name": "Order",
        "definition": "Published definition",
        "value_domain": {"categories": [{"code": True, "description": "Present"}]},
    }
    interpretation = {
        "statement": "Presence means an attested construction.",
        "limitations": ["Absence is uncertain"],
        "category_rules": [{"code": True, "description": "Attested"}],
    }
    prior = receipt(
        "measurement.read",
        {
            "measurement_ref": reference,
            "measurement": measurement,
            "interpretations": [interpretation],
        },
        "result:measurement",
    )
    original = receipt(
        "exploration.read",
        {
            "variables": [
                {
                    "variable_id": "db:X",
                    "column_id": "X",
                    "column_name": "Named order",
                    "source_measurement": reference,
                    "measurement": measurement,
                    "adopted_interpretations": [interpretation],
                    "adoption": {"id": "adoption:1", "sha256": "saved"},
                    "scope": {"families": ["f"]},
                    "included_codes": [True],
                    "selected_units": 9,
                    "excluded_by_selection_units": 2,
                    "source_code_counts": [{"code": True, "units": 11}],
                    "coverage": {"units": 9, "unobserved_units": 3},
                }
            ],
            "total": 9,
            "descriptive": {"candidate_units": 12, "common_units": 6},
        },
        "result:exploration",
    )
    return compact(original), {
        prior["result_ref"]: {"call_id": "call-m", "result": deepcopy(prior)}
    }


def test_exact_meaning_reuse_preserves_column_science_and_inputs():
    result, supplied = readings()
    saved = deepcopy((result, supplied))
    shown = segment_feedback(result, context={}, supplied=supplied)
    column = shown["data"]["value"]["variables"][0]
    original_column = result["data"]["value"]["variables"][0]
    assert column["meaning_from"] == {
        "result_ref": "result:measurement",
        "call_id": "call-m",
        "fields": ["measurement", "interpretation_summary"],
    }
    assert "measurement" not in column and "interpretation_summary" not in column
    for key, value in original_column.items():
        if key not in {"measurement", "interpretation_summary"}:
            assert column[key] == value
    assert shown["data"]["value"]["descriptive"] == result["data"]["value"]["descriptive"]
    assert (result, supplied) == saved
    assert segment_feedback(result, context={}, supplied={}) == result


@pytest.mark.parametrize(
    "difference", ["interpretation", "identity", "typed_code", "failed", "other_tool"]
)
def test_different_or_unavailable_measurement_does_not_reuse_meaning(difference):
    result, supplied = readings()
    prior = supplied["result:measurement"]["result"]
    if difference == "interpretation":
        prior["data"]["value"]["interpretations"][0]["statement"] = "Different meaning"
    elif difference == "identity":
        prior["data"]["value"]["measurement_ref"]["id"] = "db:Other"
    elif difference == "typed_code":
        prior["data"]["value"]["measurement"]["value_domain"]["categories"][0]["code"] = 1
    elif difference == "failed":
        prior["status"] = "error"
    else:
        prior["tool"] = "variables.read"
    shown = segment_feedback(result, context={}, supplied=supplied)
    if difference in {"interpretation", "typed_code"}:
        column = shown["data"]["value"]["variables"][0]
        original_column = result["data"]["value"]["variables"][0]
        retained = "interpretation_summary" if difference == "interpretation" else "measurement"
        reused = "measurement" if difference == "interpretation" else "interpretation_summary"
        assert column[retained] == original_column[retained]
        assert column["effective_category_rules"] == original_column["effective_category_rules"]
        assert column["meaning_from"]["fields"] == [reused]
        assert reused not in column
    else:
        assert shown == result


def test_definition_and_product_hashes_do_not_prevent_exact_field_reuse():
    result, supplied = readings()
    supplied["result:measurement"]["result"]["data"]["value"]["measurement_ref"] = {
        "id": "db:X",
        "digest": "definition-digest",
    }
    shown = segment_feedback(result, context={}, supplied=supplied)
    column = shown["data"]["value"]["variables"][0]
    assert column["meaning_from"]["fields"] == ["measurement", "interpretation_summary"]
    assert column["source_measurement"] == {"id": "db:X", "sha256": "digest-a"}
    assert column["adoption"] == {"id": "adoption:1", "sha256": "saved"}
    assert "does not equate" in shown["supplied_meaning_note"]


def test_changed_counts_and_scope_remain_visible_during_exact_meaning_reuse():
    result, supplied = readings()
    column = result["data"]["value"]["variables"][0]
    column.update(
        scope={"families": ["another"]},
        selected_units=4,
        excluded_by_selection_units=7,
        included_codes=[False],
    )
    column["coverage"] = {"units": 4, "unobserved_units": 1}
    result["data"]["value"]["descriptive"]["common_units"] = 3
    shown = segment_feedback(result, context={}, supplied=supplied)
    observed = shown["data"]["value"]["variables"][0]
    assert "meaning_from" in observed
    for key in (
        "scope",
        "selected_units",
        "excluded_by_selection_units",
        "included_codes",
        "coverage",
    ):
        assert observed[key] == column[key]
    assert shown["data"]["value"]["descriptive"]["common_units"] == 3


def test_workspace_reuses_only_type_exact_context_fields_without_mutation():
    context = {"research_state": {"same": {"x": [1]}, "typed": True, "changed": "old"}}
    result = receipt(
        "workspace.read",
        {"same": {"x": [1]}, "typed": 1, "changed": "new", "extra": []},
        "result:workspace",
    )
    saved = deepcopy((context, result))
    shown = segment_feedback(result, context=context, supplied={})
    assert shown["supplied_context_fields"] == ["same"]
    assert shown["data"]["value"] == {"typed": 1, "changed": "new", "extra": []}
    assert shown["expand"]["arguments"]["result_ref"] == "result:workspace#/data/value"
    assert "tool call" in shown["reading_note"] and "later" in shown["reading_note"]
    assert (context, result) == saved
    assert segment_feedback(result, context={}, supplied={}) == result


def test_explicit_evidence_reads_do_not_apply_segment_omissions():
    result, supplied = readings()
    for value in (result, result["data"]["value"], result["data"]["value"]["variables"][0]):
        explicit = receipt("evidence.result", value, "result:detail")
        assert segment_feedback(explicit, context={}, supplied=supplied) == explicit


def test_memory_reuses_exact_visible_records_and_preserves_read_scope_and_changes():
    records = [
        {
            "id": "expert",
            "record_type": "expert_guidance",
            "summary": "Keep uncertain cases",
            "status": "active",
            "pending_impacts": [{"material_id": "m"}],
        },
        {
            "id": "finding",
            "record_type": "finding",
            "summary": "Evidence is limited",
            "status": "needs_review",
            "qualification": "Only in this sample",
        },
    ]
    shown = compact(receipt("research.memory", {"version": 3, "entries": records}, "memory"))
    entries = shown["data"]["value"]["entries"]
    known = [{key: val for key, val in entry.items() if key != "entry_read"} for entry in entries]
    context = {"research_memory": {"entries": deepcopy(known)}}
    # Same ID with a different scientific state must be returned, not referred away.
    context["research_memory"]["entries"][1]["status"] = "active"
    context["research_memory"]["entries"].append({"id": "outside-scope", "summary": "Other work"})
    original = deepcopy((shown, context))
    projected = segment_feedback(shown, context=context, supplied={})
    assert projected["supplied_context_entries"] == ["expert"]
    assert projected["data"]["value"]["entries"] == [
        {
            "id": "expert",
            "supplied_from": "research_memory.entries",
            "entry_read": "memory#/data/value/entries/0",
        },
        entries[1],
    ]
    assert projected["data"]["value"]["version"] == 3
    assert (shown, context) == original
    assert segment_feedback(shown, context={}, supplied={}) == shown
    explicit = receipt("evidence.result", records, "details")
    assert segment_feedback(explicit, context=context, supplied={}) == explicit


def test_memory_reuse_is_json_type_exact_and_does_not_hide_expert_corrections():
    raw = {
        "id": "r",
        "summary": "Correction",
        "targets": [{"kind": "material", "id": "m"}],
        "pending_impacts": [{"value": True}],
    }
    result = compact(receipt("research.memory", {"version": 2, "entries": [raw]}, "memory"))
    original = result["data"]["value"]["entries"][0]
    for field, value in (("summary", "Original opinion"), ("pending_impacts", [{"value": 1}])):
        known = {key: val for key, val in original.items() if key != "entry_read"}
        known[field] = value
        assert (
            segment_feedback(result, context={"research_memory": {"entries": [known]}}, supplied={})
            == result
        )


def test_native_call_input_projection_is_lossless_for_success_failure_and_host_defaults():
    from grammosaic.assistant.tasks.session import reference_call_input

    arguments = {"report": {"title": "Research", "sections": [{"body": "Scientific text " * 60}]},
                 "retired_field": "old", "selection": True, "measure": "E1"}
    for status in ("ok", "error", "no_matches"):
        result = {**receipt("workspace.report.generate", {"id": "saved-report"}, "report"),
                  "status": status, "input": dict(arguments)}
        projected = reference_call_input(result, "save", arguments)
        assert projected["input_from_call"] == "save"
        assert "input" not in projected and "input_overrides" not in projected
        effective = dict(arguments, selection=1, measure="E2", operation_id="host-bound")
        del effective["retired_field"]
        result["input"] = deepcopy(effective)
        projected = reference_call_input(result, "save", arguments)
        assert projected["input_overrides"] == {"selection": 1, "measure": "E2", "operation_id": "host-bound"}
        assert projected["omitted_input_fields"] == ["retired_field"]
        rebuilt = {k: v for k, v in arguments.items() if k not in projected["omitted_input_fields"]}
        rebuilt.update(projected["input_overrides"])
        assert type(rebuilt["selection"]) is int and rebuilt == effective
        assert result["input"] == effective
        assert reference_call_input(result, None, arguments) is result
        assert reference_call_input(result, "save", None) is result
    small = {"input": {}, "status": "error"}
    assert reference_call_input(small, "save", {}) is small


def test_evidence_directory_omits_only_successfully_supplied_same_exploration():
    result, supplied = readings()
    supplied[result["result_ref"]] = {"call_id": "call-e", "result": result}
    entries = [
        {
            "result_ref": ref,
            "tool": tool,
            "saved_columns": ["X"],
            "saved_scope": {"family": "f"},
            "saved_counts": {"units": 9},
            "input": {"variables": ["X"]},
            "reading_kind": "saved_exploration",
        }
        for ref, tool in [
            ("result:exploration", "exploration.read"),
            ("result:unknown", "exploration.read"),
            ("result:measurement", "measurement.read"),
            ("result:failed", "exploration.read"),
        ]
    ]
    supplied["result:failed"] = {
        "call_id": "call-f",
        "result": {"tool": "exploration.read", "status": "error"},
    }
    saved = deepcopy((entries, supplied))
    shown = segment_evidence_index(entries, supplied)
    assert shown[0] == {
        "result_ref": "result:exploration",
        "tool": "exploration.read",
        "reading_kind": "saved_exploration",
        "supplied_in_call": "call-e",
    }
    assert shown[1:] == entries[1:]
    assert segment_evidence_index(entries, {}) == entries
    assert (entries, supplied) == saved


def test_retained_plan_shares_exact_fields_while_versions_and_scopes_stay_inline():
    from grammosaic.assistant.workflows.segment_supply import share_retained_fields

    analysis = {"id": "analysis", "title": "Common research analysis title. " * 8}
    reasons = [{"reason": "Original decision rationale. " * 8}]
    first = receipt("workspace.plan.read", {
        "id": "p", "version": 1, "variables": [],
        "scope": {"families": ["original"]},
        "choice_reasons": reasons,
        "definition": {"parameters": {"phylogeny": None}},
    }, "E1")
    first["data"]["analysis"] = analysis
    second = deepcopy(first)
    second["result_ref"] = "E2"
    second["data"]["value"].update(version=2, scope={"families": ["changed"]})
    second["data"]["value"]["definition"]["parameters"]["phylogeny"] = {"sigma": 1.0}
    anchors = {}
    assert share_retained_fields(first, anchors) == first
    projected = share_retained_fields(second, anchors)
    assert projected["data"]["exact_fields_from"] == {"analysis": "E1#/data/analysis"}
    plan = projected["data"]["value"]
    assert plan["exact_fields_from"] == {"choice_reasons": "E1#/data/value/choice_reasons"}
    assert (plan["id"], plan["version"], plan["scope"]) == ("p", 2, {"families": ["changed"]})
    assert plan["definition"]["parameters"]["phylogeny"] == {"sigma": 1.0}
    assert second["data"]["value"]["choice_reasons"] == reasons


@pytest.mark.parametrize("status", ["queued", "running", "failed", "timed_out"])
def test_seen_code_status_keeps_repair_and_frozen_input_readers(status):
    import json

    from grammosaic.assistant.workflows.working_evidence import EvidenceWindow

    reader = {"tool": "code.read", "arguments": {"run_id": "r", "input_file": "observations"}}
    value = {"id": "r", "status": status, "background": True, "resolved_files": [{
        "kind": "run_input", "name": "observations", "preview": ["first row"] * 150,
        "preview_read": reader,
    }]}
    if status in {"failed", "timed_out"}:
        value.update(error="Execution failed", failure={"retry": {"tool": "code.execute"}})
    record = receipt("code.read", value, "result:run")
    original = json.dumps(record)
    window = EvidenceWindow()
    window.observe("call", record)
    assert window.project("call", original) == original
    window.begin_batch()
    projected = json.loads(window.project("call", original))
    window.select(["result:run"])
    assert window.project("call", original) == original
    kept = projected["data"]["value"]
    assert kept["status"] == status
    assert kept["files"][0]["preview_read"] == reader
    assert "preview" not in kept["files"][0]
    assert kept.get("failure") == value.get("failure")
    assert projected["original_read"]["arguments"]["result_ref"] == "result:run"


@pytest.mark.parametrize("tool", ["code.workspace", "code.edit"])
def test_previous_script_change_keeps_its_pinned_reader(tool):
    import json
    from grammosaic.assistant.workflows.working_evidence import EvidenceWindow

    pin = {"name": "analysis.R", "revision": "r1"}
    value = {**pin, "read": {"tool": "code.workspace", "arguments": {"action": "read", **pin}},
             "notes": "saved metadata " * 80}
    record = receipt(tool, value, "result:edit")
    window = EvidenceWindow()
    window.observe("write", record, is_read=False)
    window.begin_batch()
    carried = json.loads(window.project("write", json.dumps(record)))["data"]["value"]
    assert carried == {**pin, "read": value["read"]}
