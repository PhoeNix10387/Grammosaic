"""Model receipts retain decisions/errors; original computation data stays addressable."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.runner import ResearchAgent
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.code_inputs import artifact_mount
from grammosaic.research.evidence_readings import resolve
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_failed_write_index_keeps_status_and_arguments_for_error_recovery():
    failure = {
        "tool": "code.execute",
        "status": "error",
        "result_ref": "result:failed-code",
        "input": {"code": "original script", "inputs": {"data": [1, 2]}},
        "error": {"code": "conflict", "message": "Missing source material"},
    }
    read = {
        "tool": "variables.read",
        "status": "error",
        "result_ref": "result:failed-read",
        "input": {"variable_id": "missing"},
        "error": {"code": "not_found", "message": "Variable not found"},
    }
    results = {item["result_ref"]: item for item in [failure, read]}
    before = deepcopy(results)
    agent = SimpleNamespace(
        _writing_literature=[],
        _writing_links={},
        ctx=SimpleNamespace(results=results, research={}),
        tools=SimpleNamespace(
            tools={
                "code.execute": SimpleNamespace(effect="write"),
                "variables.read": SimpleNamespace(effect="read"),
            }
        ),
    )
    index = ResearchAgent.evidence_index(agent)
    assert index[0]["status"] == "error" and index[0]["input"] == failure["input"]
    assert index[1]["input"] == read["input"]
    assert results == before


@pytest.mark.parametrize("cached", [True, False])
def test_evidence_directory_retains_original_exploration_after_permissions_and_materials_change(
    tools, cached, monkeypatch
):
    from grammosaic.assistant.workflows import runner

    calls = []
    evidence_reading = runner.evidence_reading

    def observe(result, results, **kwargs):
        calls.append(result["result_ref"])
        return evidence_reading(result, results, **kwargs)

    monkeypatch.setattr(runner, "evidence_reading", observe)
    from grammosaic.assistant.workflows.runner import TaskRequirements

    ctx = begin(tools)
    ctx.research["materials"] = [{"id": "original-y"}, {"id": "original-x"}]
    ctx.results["result:old"] = {
        "tool": "exploration.read",
        "status": "ok",
        "result_ref": "result:old",
        "input": {
            "query": {
                "variables": ["original-y", "original-x"],
                "society_collection_id": "dplace-dataset-ea",
                "matching_language_source": "grambank",
            }
        },
        "data": {
            "value": {
                "descriptive": {
                    "basis": "language_equal_paired",
                    "language_count": 2,
                    "contribution_count": 3,
                    "matching": {
                        "language_source": "grambank",
                        "society_collection_id": "dplace-dataset-ea",
                    },
                }
            }
        },
    }
    task = TaskRequirements(
        allowed_tools=["evidence.result"], discoverable_tools=["exploration.read"]
    )
    agent = ResearchAgent(tools, ctx, task)
    cache = {} if cached else None
    entry = agent.evidence_index(projection_cache=cache)[0]
    assert entry["saved_scope"]["materials"] == ["original-y", "original-x"]
    assert entry["saved_scope"]["matching"] == {
        "language_source": "grambank",
        "society_collection_id": "dplace-dataset-ea",
    }
    task.discoverable_tools.clear()
    assert agent.evidence_index(projection_cache=cache)[0] == entry
    task.discoverable_tools.append("exploration.read")
    ctx.research["materials"].pop()
    assert agent.evidence_index(projection_cache=cache)[0] == entry
    assert len(calls) == (1 if cached else 3)


def test_code_readers_follow_saved_artifacts_within_the_permitted_surface(tools):
    from grammosaic.assistant.tools.native_bindings import direct_readers
    from grammosaic.assistant.workflows.runner import TaskRequirements

    agent = ResearchAgent(
        tools,
        begin(tools),
        TaskRequirements(
            allowed_tools=["code.execute"],
            discoverable_tools=["code.read", "code.artifact"],
        ),
    )
    _, _, dispatch = agent.native_surface()
    assert "code__execute" in dispatch
    assert not {"code__read", "code__artifact"} & dispatch.keys()
    run = {"id": "saved", "status": "succeeded", "artifacts": [{"name": "table.csv"}]}
    receipt = compact({"tool": "code.execute", "status": "ok", "result_ref": "E1", "data": {"value": run}})
    agent.open_tools(direct_readers(agent.permitted_routes(), receipt))
    _, _, dispatch = agent.native_surface()
    assert {"code__execute", "code__read", "code__artifact"} <= dispatch.keys()
    assert "code__list" not in dispatch and "chart__save" not in dispatch

def test_memory_directory_keeps_retirement_and_correction_links():
    value = {
        "tool": "research.memory",
        "status": "ok",
        "result_ref": "result:memory",
        "data": {
            "value": {
                "version": 2,
                "entries": [
                    {
                        "id": "withdrawal",
                        "kind": "researcher_note",
                        "status": "active",
                        "title": "Reconsider the explanation",
                        "summary": "The original measure is a norm",
                        "action": "retire",
                        "supersedes": "original",
                        "superseded_by": "correction",
                        "content": "Full explanation remains an on-demand read",
                    }
                ],
            }
        },
    }
    entry = compact(value)["data"]["value"]["entries"][0]
    assert entry["action"] == "retire"
    assert entry["supersedes"] == "original" and entry["superseded_by"] == "correction"
    assert "content" not in entry
    assert entry["entry_read"] == "result:memory#/data/value/entries/0"


def test_execution_receipt_leaves_full_data_readable_without_replaying_it():
    original = {
        "tool": "code.read",
        "status": "ok",
        "result_ref": "result:run",
        "data": {
            "value": {
                "id": "run",
                "status": "failed",
                "code": "print(data)",
                "inputs": {"data": [1, 2, 3]},
                "stdout": '{"values":[1,2,3]}\n',
                "stderr": "Missing installed package",
                "exit_code": 1,
                "artifacts": [],
                "environment": {"python": "maintained"},
                "resolved_files": [
                    {
                        "name": "source",
                        "layout": {"columns": ["language"]},
                        "read_examples": ["source.head()"],
                        "rows": 3,
                        "path": "/work/files/source",
                        "provenance": {"definition": "Original measurement"},
                    }
                ],
            }
        },
    }
    before = deepcopy(original)
    shown = compact(original)
    value = shown["data"]["value"]
    assert "stdout" not in value and "inputs" not in value
    for field in ("status", "code", "stderr", "exit_code", "environment", "artifacts"):
        assert value[field] == original["data"]["value"][field]
    assert value["input_names"] == ["data"]
    refs = [x["arguments"]["result_ref"] for x in shown["detail_reads"].values()]
    file = value["resolved_files"][0]
    assert "layout" not in file and "read_examples" not in file
    assert set(file["detail_refs"]) == {"provenance", "layout", "read_examples"}
    action = file["file_read"]
    ref = original["result_ref"] + "#/data/value/resolved_files/0"
    assert action == {"tool": "evidence.result", "arguments": {"result_ref": ref}}
    assert file["detail_refs"] == {field: f"{ref}/{field}" for field in file["detail_refs"]}
    refs += [ref, *file["detail_refs"].values()]
    assert shown["run_read"] == {"tool": "code.read", "arguments": {"run_id": "run"}}
    for ref in refs:
        read = resolve({original["result_ref"]: original}, ref)
        assert (
            compact({"tool": "evidence.result", "data": {"value": read}})["data"]["value"] == read
        )
    assert original == before


@pytest.mark.parametrize("tool", ["code.execute", "code.read"])
@pytest.mark.parametrize(("stdout", "inline"), [
    pytest.param('{"count":2}', True, id="json"),
    pytest.param("row\n" * 81, True, id="short-rows"),
    pytest.param("多行\n" * 2316, True, id="multibyte-rows"),
    pytest.param("row\n" * 2000, True, id="at-inline-limit"),
    pytest.param("1" * 8001, False, id="over-inline-limit"),
    pytest.param("columns: " + "x" * 3_725_000, False, id="large-single-line"),
])
def test_requested_stdout_is_inline_only_when_complete_and_small(tool, stdout, inline):
    ref = "result:run"
    original = {
        "tool": tool, "status": "ok", "result_ref": ref, "input": {"return_stdout": True},
        "data": {"value": {"id": "run", "status": "succeeded", "stdout": stdout}},
    }
    receipt = compact(original)
    detail = receipt["detail_reads"]["stdout"]
    assert detail["inline"] == inline
    assert (detail["characters"], detail["lines"]) == (len(stdout), len(stdout.splitlines()))
    assert receipt["data"]["value"].get("stdout") == (stdout if inline else None)
    locator = detail["arguments"]["result_ref"]
    assert resolve({ref: original}, locator) == stdout
    assert _parent_read({ref: original}, original, "/data/value/stdout")["data"]["value"] == stdout


@pytest.mark.parametrize("tool", ["code.read", "code.execute"])
def test_table_delivery_separates_download_from_evidence_without_duplicating_urls(tool):
    base = "/api/researches/study/code-runs/test/files/"
    artifacts = [
        {"name": name, "media_type": "text/csv", "size": 174, "url": base + name}
        for name in ("export/a.csv", "internal/b.csv", ".hidden/c.csv")
    ]
    ref = "result:export"
    original = {"tool": tool, "status": "ok", "result_ref": ref, "data": {"value": {
        "status": "succeeded", "id": "test", "artifacts": artifacts,
    }}}
    shown, internal, hidden = compact(original)["data"]["value"]["artifacts"]
    assert shown["download_url"] == base + "export/a.csv#download"
    assert "url" not in shown
    assert resolve({ref: original}, shown["attach_ref"])["url"] == base + "export/a.csv"
    assert "download_url" not in internal and "download_url" not in hidden


@pytest.mark.parametrize("name", ["code.read", "code.execute"])
def test_saved_input_manifest_is_readable_without_repeating_its_object_keys(name):
    ref = "result:pairing"
    manifest = [{"name": "values", "layout": {"fields": {"source-object": "number"}}}]
    artifact = {"name": "coverage.pairing.csv", "pairing_counts": {"pending": 7}}
    run = {"id": "original", "status": "succeeded", "artifacts": [artifact],
           "science_choices": {"sample_selection": "adopted scope"}, "input_manifest": manifest}
    original = {"tool": name, "status": "ok", "result_ref": ref, "data": {"value": run}}
    shown = compact(original)
    view = shown["data"]["value"]
    assert shown["chart_source"] == {
        "tool": "chart.save", "run_id": "original", "csv_files": ["coverage.pairing.csv"]
    }
    assert shown["artifact_reads"] == [{
        "tool": "code.artifact",
        "arguments": {"run_id": "original", "name": "coverage.pairing.csv"},
    }]
    assert view["input_names"] == ["values"] and "input_manifest" not in view
    assert (view["id"], view["science_choices"]) == (run["id"], run["science_choices"])
    assert view["artifacts"] == [
        {**run["artifacts"][0], "attach_ref": ref + "#/data/value/artifacts/0"}
    ]
    assert resolve({ref: original}, view["artifacts"][0]["attach_ref"]) == run["artifacts"][0]
    assert "attach_ref" not in run["artifacts"][0]
    for pointer in ["/data/value", "/data/value/input_manifest"]:
        loc = ref + "#" + pointer
        raw = resolve({ref: original}, loc)
        envelope = {"tool": "evidence.result", "input": {"result_ref": loc}, "data": {"value": raw}}
        reread = compact(envelope, result_lookup=lambda _: original)
        if pointer.endswith("input_manifest"):
            assert loc == shown["detail_reads"]["input_manifest"]["arguments"]["result_ref"]
            assert reread["data"]["value"] == manifest
        else:
            assert reread["data"]["value"] == view


def test_exploration_retains_counts_and_scientific_summaries_not_drawing_arrays():
    summary = {
        "basis": "language_equal_paired",
        "common_units": 2,
        "contribution_count": 3,
        "variables": [{"variable_id": "X", "categories": [{"code": "a", "weight": 2}]}],
        "missing_patterns": [{"reasons": {"X": "missing"}, "units": 1}],
        "conditions": ["No pooling across societies"],
        "sample_sites": [{"language_key": "L1"}],
        "common_member_keys": ["L1", "L2"],
        "pair": {
            "cells": [{"row": "a", "column": "1", "weight": 2}],
            "points": [{"values": {"X": 1, "Y": 1}, "weight": 1}],
        },
    }
    definition = {
        "id": "X",
        "name": "Published question",
        "definition": "Original operating rule",
        "value_domain": {"categories": [{"code": "NA", "label": "Missing"}]},
    }
    counts = [
        {"code": "NA", "count": 1, "semantic": "source_missing", "reason": "source declaration"}
    ]
    original = {
        "tool": "exploration.read",
        "status": "ok",
        "result_ref": "result:sample",
        "data": {
            "value": {
                "descriptive": summary,
                "observations": [],
                "conditions": ["Saved scope"],
                "variables": [
                    {
                        "variable_id": "X",
                        "unit": "language",
                        "measurement": definition,
                        "source_code_counts": counts,
                    },
                ],
            }
        },
    }
    before = deepcopy(original)
    shown = compact(original)
    statistics = shown["data"]["value"]["descriptive"]
    for field in (
        "basis",
        "common_units",
        "contribution_count",
        "missing_patterns",
        "conditions",
    ):
        assert statistics[field] == summary[field]
    variable_distribution, = statistics["variables"]
    original_distribution, = summary["variables"]
    assert {k: variable_distribution[k] for k in original_distribution} == original_distribution
    categories_ref = variable_distribution["categories_read"]["arguments"]["result_ref"]
    assert resolve({original["result_ref"]: original}, categories_ref) == original_distribution["categories"]
    assert statistics["pair"]["cells"] == summary["pair"]["cells"]
    variable = shown["data"]["value"]["variables"][0]
    assert "definition" not in variable
    assert variable["measurement"] == {
        key: value for key, value in definition.items() if key != "definition"
    }
    assert variable["source_code_counts"] == counts
    results = {original["result_ref"]: original}
    for field in ("measurement", "source_code_counts"):
        read = variable[field + "_read"]
        pointer = read["arguments"]["result_ref"].partition("#")[2]
        assert _parent_read(results, original, pointer)["data"]["value"] == (
            definition if field == "measurement" else variable[field]
        )
    for detail in shown["detail_reads"].values():
        assert (
            len(resolve({original["result_ref"]: original}, detail["arguments"]["result_ref"]))
            == detail["records"]
        )
    assert original == before


def _parent_read(results, original, pointer):
    reference = original["result_ref"] + "#" + pointer
    raw = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:read-" + original["result_ref"] + pointer,
        "input": {"result_ref": reference},
        "data": {"value": resolve(results, reference)},
    }
    results[raw["result_ref"]] = raw
    return compact(raw, candidate_read=True, result_lookup=results.__getitem__)


def test_report_parent_reads_keep_overview_and_exact_html():
    original = {
        "tool": "workspace.report.read",
        "status": "ok",
        "result_ref": "result:report",
        "data": {"value": {"id": "report-id", "html": "<p>Original report</p>"}},
    }
    shown = compact(original)
    results = {original["result_ref"]: original}
    for pointer, expected in (
        ("/data", shown["data"]),
        ("/data/value", shown["data"]["value"]),
        ("/data/value/html", original["data"]["value"]["html"]),
    ):
        assert _parent_read(results, original, pointer)["data"]["value"] == expected


@pytest.mark.parametrize("status,exit_code", [("completed", 0), ("failed", 1)])
def test_execute_and_root_reread_do_not_echo_script_or_inline_inputs(status, exit_code):
    original = {
        "tool": "code.execute",
        "status": "ok",
        "result_ref": "result:execute",
        "input": {"code": "print(data)", "inputs": {"data": [1, 2, 3]}},
        "data": {
            "value": {
                "id": "run",
                "status": status,
                "code": "print(data)",
                "inputs": {"data": [1, 2, 3]},
                "stdout": "[1, 2, 3]",
                "stderr": "Missing package" if exit_code else "",
                "exit_code": exit_code,
                "artifacts": [{"name": "counts.csv", "rows": 3}],
                "warnings": ["Only complete observations were used"],
            }
        },
    }
    before = deepcopy(original)
    shown = compact(original)
    assert "input" not in shown
    assert not {"code", "inputs", "stdout"} & shown["data"]["value"].keys()
    for field in ("id", "status", "stderr", "exit_code", "artifacts", "warnings"):
        assert shown["data"]["value"][field] == original["data"]["value"][field]
    evidence = {original["result_ref"]: original}
    assert resolve(evidence, shown["input_read"]["arguments"]["result_ref"]) == original["input"]
    assert resolve(evidence, shown["detail_reads"]["code"]["arguments"]["result_ref"]) == "print(data)"
    for field, detail in shown["detail_reads"].items():
        raw = resolve(evidence, detail["arguments"]["result_ref"])
        assert raw == original["data"]["value"][field]
        assert compact({"tool": "evidence.result", "data": {"value": raw}})["data"]["value"] == raw
    reread = {
        "tool": "evidence.result", "status": "ok", "result_ref": "result:reread",
        "input": {"result_ref": original["result_ref"]}, "data": {"value": original},
    }
    assert compact(reread)["data"]["value"] == shown
    assert original == before


def test_saved_csv_numeric_ranges_only_summarize_exact_numeric_columns():
    from grammosaic.assistant.workflows.tabular_feedback import column_ranges

    n, ranges = column_ranges(["unlabeled", "empty", "mixed", "nonfinite"], [
        ["9007199254740993", "", "unavailable", "1"],
        ["9007199254740992", "", "2", "NaN"],
        ["", "", "3", "2"],
    ])
    assert n == 3
    assert ranges == {"unlabeled": {"min": "9007199254740992", "max": "9007199254740993", "nonblank_rows": 2}}
    assert column_ranges(["a", "a"], [["1", "2"]]) == (1, {})

def test_run_overview_only_links_inputs_with_declared_origins():
    from grammosaic.assistant.workflows.code_feedback import code_run_feedback

    files = [
        {"kind": "artifact", "run_id": "earlier", "artifact_name": "data.csv", "name": "sample"},
        {"kind": "run_input", "run_id": "earlier", "name": "input"},
        {"kind": "source_table", "name": "unrelated"},
    ]
    value = {"id": "view", "status": "succeeded", "files": files}
    result = {"result_ref": "E1", "tool": "code.read", "status": "ok", "data": {"value": value}}
    viewed = code_run_feedback(result, "code.read", result["data"], value)["data"]["value"]
    assert viewed["other_saved_runs"] == {"tool": "code.list", "arguments": {"view": "runs"}}
    artifact, frozen, unrelated = viewed["files"]
    assert artifact["source_read"] == {"tool": "code.artifact", "arguments": {"run_id": "earlier", "name": "data.csv"}}
    assert frozen["source_read"] == {"tool": "code.read", "arguments": {"run_id": "earlier", "input_file": "input"}}
    assert unrelated == files[2]
    assert all("source_read" not in row for row in files)


def test_saved_table_rows_reference_belongs_to_the_output_that_displayed_them():
    original = {
        "result_ref": "result:run", "tool": "code.execute", "status": "ok",
        "data": {"value": {"saved_tables": [
            {"name": "first.csv", "rows": [[1]]}, {"name": "second.csv", "rows": []}
        ]}},
    }
    rendered = compact(original)["data"]["value"]["saved_tables"]
    for table, saved in zip(rendered, original["data"]["value"]["saved_tables"], strict=True):
        assert resolve({"result:run": original}, table["rows_ref"]) == saved["rows"]
        assert "rows_ref" not in saved


def test_only_complete_embedded_arrays_can_be_presented_by_reference():
    import json

    full = json.dumps(list(range(300)))
    cells = [full[:-1], "[[[[" + "," * 60, json.dumps({"values": list(range(50))}), full]
    source = {"name": "data.csv", "rows": [cells]}
    record = {
        "result_ref": "result:run", "tool": "code.read", "status": "ok",
        "data": {"value": {"id": "run", "status": "succeeded", "saved_tables": [source]}},
    }
    before = deepcopy(record)
    view = compact(record)["data"]["value"]["saved_tables"][0]
    actual = view["rows"][0]
    assert actual[:-1] == cells[:-1]
    assert actual[-1]["json_array_items"] == 300
    ref = actual[-1]["original_read"]["arguments"]["result_ref"]
    assert resolve({"result:run": record}, ref) == full
    handles = EvidenceHandles()
    handles.register(record)
    encoded = handles.encode_receipt(compact(record))
    preview = encoded["data"]["value"]["saved_tables"][0]
    nested = preview["rows"][0][-1]["original_read"]["arguments"]["result_ref"]
    assert nested.startswith("E1#") and handles.decode(nested) == ref
    assert record == before


def test_selected_artifact_aliases_the_array_read_but_never_a_literal_cell():
    import json

    members = json.dumps(list(range(100)))
    selection = {
        "columns": ["result:artifact", "members"], "row_indices": [7, 3],
        "rows": [["result:artifact", members], ["result:artifact#/data/value", "[]"]],
    }
    record = {
        "result_ref": "result:artifact", "tool": "code.artifact", "status": "ok",
        "data": {"value": {"run_id": "r", "name": "result.csv", "selection": selection}},
    }
    handles = EvidenceHandles()
    handles.register(record)
    view = handles.encode_receipt(compact(record))["data"]["value"]["selection"]
    assert view["columns"] == selection["columns"]
    assert view["rows"][0][0] == "result:artifact"
    assert view["rows"][1] == selection["rows"][1]
    ref = view["rows"][0][1]["original_read"]["arguments"]["result_ref"]
    assert ref == "E1#/data/value/selection/rows/0/1"
    assert resolve({"result:artifact": record}, handles.decode(ref)) == members


def test_map_receipt_retains_labels_and_mount_but_does_not_resend_drawing_commands():
    import json

    rendering = (
        '<svg xmlns="http://www.w3.org/2000/svg"><title>语序与后置词</title>'
        '<text>主宾动<tspan> 374/408</tspan></text><style>path{fill:blue}</style>'
        + '<path d="M 1 2"><title>Point label</title></path>' * 21_000 + "</svg>"
    )
    value = {"run_id": "run", "name": "map.svg", "media_type": "image/svg+xml",
             "complete_file": artifact_mount("run", "map.svg"),
             "sha256": "a" * 64, "content": rendering}
    record = {"tool": "code.artifact", "status": "ok", "result_ref": "result:map",
              "data": {"value": value}}
    handles = EvidenceHandles()
    handles.register(record)
    view = handles.encode_receipt(compact(record))["data"]["value"]
    assert view["svg_labels"] == "语序与后置词\n主宾动 374/408"
    assert view["labels_truncated"] is False
    assert view["sha256"] == value["sha256"] and "content" not in view
    assert len(json.dumps(view)) < 2_000
    assert view["complete_file"] == artifact_mount("run", "map.svg")
    assert view["content_ref"] == "E1#/data/value/content"
    assert resolve({"result:map": record}, handles.decode(view["content_ref"])) == rendering
    parent = {"tool": "evidence.result", "status": "ok", "result_ref": "result:reread",
              "input": {"result_ref": "result:map#/data/value"}, "data": {"value": value}}
    reread = compact(parent, result_lookup={"result:map": record}.get)["data"]["value"]
    assert reread["svg_labels"] == view["svg_labels"] and "content" not in reread
    raw = {**parent, "input": {"result_ref": "result:map#/data/value/content"},
           "data": {"value": rendering}}
    projected = compact(raw, result_lookup={"result:map": record}.get)
    assert projected["projection"] == "artifact_overview"
    assert projected["data"]["value"]["complete_file"] == view["complete_file"]
    assert "content" not in projected["data"]["value"]


@pytest.mark.parametrize("content", [
    "<svg><text>unfinished", '<!DOCTYPE svg [<!ENTITY a "secret">]><svg><text>&a;</text></svg>',
    '<svg><path d="M0 1"/></svg>',
])
def test_unreadable_or_unlabelled_plot_has_only_the_original_file_reference(content):
    value = {"run_id": "run", "name": "map.svg", "content": content,
             "complete_file": artifact_mount("run", "map.svg")}
    record = {"tool": "code.artifact", "status": "ok", "result_ref": "result:map",
              "data": {"value": value}}
    view = compact(record)["data"]["value"]
    assert "svg_labels" not in view and "content" not in view
    assert view["complete_file"]["artifact_name"] == "map.svg"


def test_large_text_output_is_marked_as_a_preview_and_small_json_is_exact():
    content = "a" * 40_000
    value = {"run_id": "run", "name": "output.json", "content": content}
    record = {"tool": "code.artifact", "status": "ok", "result_ref": "result:output",
              "data": {"value": value}}
    view = compact(record)["data"]["value"]
    assert view["content_characters"] == len(content) > len(view["content_preview"]) > 0
    assert "content" not in view and "pointer" in view["reading_note"]
    assert resolve({"result:output": record}, view["content_ref"]) == content
    raw = {"tool": "evidence.result", "status": "ok", "result_ref": "result:reread",
           "input": {"result_ref": view["content_ref"]}, "data": {"value": content}}
    assert compact(raw, result_lookup={"result:output": record}.get)["data"]["value"] == content
    value["content"] = '{"answer":42}'
    assert compact(record)["data"]["value"]["content"] == value["content"]


def test_explicit_map_read_counts_escaped_text_without_losing_the_original():
    text = '<svg><text>语序</text><path d="' + "\n" * 530_000 + '"/></svg>'
    value = {"run_id": "run", "name": "map.svg", "content": text,
             "complete_file": artifact_mount("run", "map.svg")}
    record = {"tool": "code.artifact", "status": "ok", "result_ref": "result:map",
              "data": {"value": value}}
    ref = compact(record)["data"]["value"]["content_ref"]
    raw = {"tool": "evidence.result", "status": "ok", "result_ref": "result:reread",
           "input": {"result_ref": ref}, "data": {"value": text}}
    projected = compact(raw, result_lookup={"result:map": record}.get)
    assert projected["projection"] == "artifact_overview"
    assert projected["data"]["value"]["svg_labels"] == "语序"
    assert projected["data"]["value"]["complete_file"] == value["complete_file"]
    assert resolve({"result:map": record}, ref) == text


def test_csv_column_name_is_literal_in_the_overview_and_a_cited_quantity():
    handles = EvidenceHandles()
    handles.register({"tool": "research.files", "status": "ok", "result_ref": "result:prior"})
    column = "result:prior#/data/value"
    artifact = {"run_id": "run", "name": "values.csv"}
    overview = {
        "tool": "code.artifact", "status": "ok", "result_ref": "result:overview",
        "data": {"value": {**artifact, "content": column + "\n" + "15.1\n" * 34}},
    }
    handles.register(overview)
    view = handles.encode_receipt(compact(overview))["data"]["value"]
    assert view["columns"] == list(view["numeric_column_ranges"]) == [column]
    assert view["content_ref"] == "E2#/data/value/content"

    selection = {"columns": [column], "rows": [["15.1"]], "row_indices": [9]}
    original = {
        "tool": "code.artifact", "status": "ok", "result_ref": "result:selection",
        "data": {"value": {**artifact, "selection": selection}},
    }
    handles.register(original)
    saved = {original["result_ref"]: original}
    ref = "result:selection#/data/value/selection/rows/0/0"
    read = {
        "tool": "evidence.result", "status": "ok", "result_ref": "result:cell",
        "object_ref": ref, "data": {"value": resolve(saved, ref)},
    }
    handles.register(read)
    cell = handles.encode_receipt(compact(read, result_lookup=saved.get))
    quantity, = cell["quantity_readings"]
    assert quantity["reference"] == cell["object_ref"] == "E3#/data/value/selection/rows/0/0"
    assert quantity["values"]["value"] == cell["data"]["value"] == "15.1"
    assert quantity["semantics"] == {"label": column, "fields": {"value": column}}
    assert quantity["context"]["target"]["column"] == column


def test_saved_quantity_separates_scientific_labels_from_evidence_addresses():
    handles = EvidenceHandles()
    ref = "result:prior"
    handles.register({"tool": "research.files", "status": "ok", "result_ref": ref})
    quantity = {
        "kind": "sample_contrast", "reference": ref,
        "values": {"point": "0.25"}, "semantics": {"reference": ref, "focal": "E1"},
        "context": {"target": {"kind": "common_sample", "id": "sample:original"}},
    }
    record = {
        "tool": "research.record.read", "status": "ok", "result_ref": "result:record",
        "data": {"value": {"quantity_readings": [quantity]}},
    }
    handles.register(record)
    memory = {"entries": [{"id": "comparison", "text": "Contrast", **record["data"]["value"]}]}
    directory = {
        "tool": "research.memory", "status": "ok", "result_ref": "result:memory",
        "data": {"value": memory},
    }
    handles.register(directory)
    for entry in (
        handles.encode_receipt(record)["data"]["value"],
        handles.encode_receipt(directory)["data"]["value"]["entries"][0],
        handles.encode({"research_memory": memory})["research_memory"]["entries"][0],
        handles.encode(memory)["entries"][0],
    ):
        shown, = entry["quantity_readings"]
        assert shown["reference"] == "E1"
        assert shown["context"]["target"]["id"] == "sample.1"
        assert shown["semantics"] == quantity["semantics"]
    address = "result:record#/data/value/quantity_readings/0/semantics/reference"
    reread = {
        "tool": "evidence.result", "status": "ok", "result_ref": "result:label",
        "object_ref": address, "data": {"value": resolve({"result:record": record}, address)},
    }
    assert handles.encode_receipt(reread)["data"]["value"] == ref


@pytest.mark.parametrize("tool,field", [
    ("code.artifact", "selection"), ("code.read", "saved_tables"),
])
def test_unprojected_table_values_cannot_issue_aliases(tool, field):
    table = {"rows": [[{"sample_ref": "sample:literal", "result_ref": "result:table"}]]}
    value = {field: table if field == "selection" else [table]}
    record = {
        "tool": tool, "status": "ok", "result_ref": "result:table", "data": {"value": value},
    }
    handles = EvidenceHandles()
    handles.register(record)
    assert handles.encode(record)["data"]["value"] == value
    pointer = f"/data/value/{field}" + ("/0" if field == "saved_tables" else "") + "/rows/0/0"
    read = {
        "tool": "evidence.result", "status": "ok", "result_ref": "result:detail",
        "object_ref": "result:table#" + pointer, "data": {"value": table["rows"][0][0]},
    }
    assert handles.encode(read)["data"] == read["data"]
    assert not handles.thread_addresses()["objects"]


@pytest.mark.parametrize("tool,status", [
    ("code.execute", "succeeded"), ("code.read", "succeeded"), ("code.execute", "failed"),
])
def test_only_successful_execution_shares_equal_source_metadata_shapes(tool, status):
    files = [
        {
            "name": name, "kind": "source_table", "sha256": name,
            "provenance": {"source": "wals", "table": name, "population": name},
            "preview": {"status": "available", "structure": {
                "collections": {"rows": {"count": index}},
                "objects": {"metadata": {"type": "object", "fields": ["schema", key]}},
            }},
        }
        for index, (name, key) in enumerate([("a", "id"), ("b", "id"), ("c", "other")])
    ]
    receipt = {"tool": tool, "status": "ok", "result_ref": "result:run",
               "data": {"value": {"id": "run", "status": status, "resolved_files": files}}}
    before = deepcopy(receipt)
    shown = compact(receipt)["data"]["value"]["resolved_files"]
    for index, item in enumerate(shown):
        original = files[index]
        shape = item["preview"]["structure"]
        if tool == "code.execute" and status == "succeeded" and index == 1:
            assert shape == {"objects_same_as_input": "a", "collections": {"rows": {"count": 1}}}
        else:
            assert item["preview"] == original["preview"]
        assert item["source_table"] == original["provenance"]
        assert item["preview_read"]["arguments"]["input_file"] == original["name"]
        assert item["mount_again"]["input_name"] == original["name"]
        ref = item["file_read"]["arguments"]["result_ref"]
        assert resolve({"result:run": receipt}, ref) == original
    assert before == receipt
