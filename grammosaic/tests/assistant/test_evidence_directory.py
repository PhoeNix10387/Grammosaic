"""Reading directory metadata keeps scientific scope separate from exact evidence."""

from copy import deepcopy

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.workflows.tool_feedback import compact, evidence_reading


def receipt(ref, tool, value, **arguments):
    return {
        "result_ref": ref,
        "status": "ok",
        "tool": tool,
        "input": arguments,
        "data": {"value": value},
    }


def test_embedded_source_envelopes_survive_without_loading_original_receipts():
    original = receipt(
        "result:source",
        "literature.contents",
        {
            "source": {"document_id": "thesis", "title": "Studies"},
            "offset": 797,
            "total": 820,
            "units": [
                {"page": 96, "section_path": ["Studies", "Erratum"], "text": "Original prose"},
                {"page": 98, "section_path": ["Studies", "Erratum"], "text": "More prose"},
            ],
        },
        view="units",
        offset=797,
        limit=23,
    )
    first = receipt("result:first", "evidence.result", original, result_ref=original["result_ref"])
    second = receipt("result:second", "evidence.result", first, result_ref=first["result_ref"])
    before = deepcopy(second)
    reading = evidence_reading(second, {second["result_ref"]: second})
    assert reading["original_ref"] == "result:source"
    assert reading["source"]["document_id"] == "thesis"
    assert reading["reading"]["scope"] == "selected_source_units"
    assert reading["reading"]["location"] == {
        "offset": 797,
        "count": 2,
        "pages": [96, 98],
        "sections": [["Studies", "Erratum"]],
    }
    assert "Original prose" not in str(reading)
    assert second == before


def test_fragment_does_not_establish_an_unloaded_parent_envelope():
    envelope = receipt("result:source", "literature.read", {"source": {"title": "Unrelated"}})
    fragment = receipt(
        "result:fragment", "evidence.result", envelope, result_ref="result:missing#/data/value"
    )
    reading = evidence_reading(fragment, {fragment["result_ref"]: fragment})
    assert reading["reading_kind"] == "located_receipt"
    assert "source" not in reading


def test_pairing_decision_coverage_table_and_family_composition_stdout_stay_distinct():
    assignment = receipt("result:match", "data.connections", {"kind": "matching"})
    table = receipt("result:table", "code.artifact", {"run_id": "counts", "name": "joint.csv"})
    run = receipt("result:run", "code.read", {"id": "families", "title": "Family composition"})
    log = receipt("result:log", "evidence.result", "counts by family",
                  result_ref="result:run#/data/value/stdout")
    results = {r["result_ref"]: r for r in (assignment, table, run, log)}
    assert evidence_reading(assignment, results)["reading_kind"] == "connection_matching"
    assert evidence_reading(table, results)["artifact"] == {"run_id": "counts", "name": "joint.csv"}
    assert evidence_reading(log, results)["run"] == {
        "id": "families", "title": "Family composition",
    }


def test_unique_frozen_matching_inputs_have_a_reachable_scoped_example():
    provenance = {
        "language_source": "grambank", "society_collection_id": "sccs",
        "foundation": {
            "language-society": {"matching_rule": "qualification-first-nearest-language-v2"},
        },
    }
    run = receipt("result:inputs", "code.read", {
        "id": "run", "title": "Prior study", "resolved_files": [
            {"name": "pair", "sha256": "original", "kind": "matching", "provenance": provenance},
            {"name": "matrix", "sha256": "another", "kind": "artifact", "provenance": provenance},
        ],
    })
    seen = set()
    directory = evidence_reading(run, {}, supplied_matching=seen)["bound_matching_rules"]
    policy, = directory.values()
    assert "Glottocode" in policy["rule"]
    profile, = policy["inputs"]
    assert profile["example_read"] == {
        "tool": "code.read", "arguments": {"run_id": "run", "matching_file": "pair"},
    }
    assert "bound_matching_rules" not in evidence_reading(run, {}, supplied_matching=seen)


def test_successful_expansion_does_not_turn_a_failed_read_into_source_evidence():
    original = receipt("result:failed", "literature.read", {})
    original["status"] = "error"
    original["error"] = {"code": "invalid_reference"}
    wrapped = receipt("result:wrap", "evidence.result", original, result_ref="result:failed")
    reading = evidence_reading(wrapped, {wrapped["result_ref"]: wrapped})
    assert reading["reading_kind"] == "failed_receipt"
    assert reading["read"]["arguments"]["result_ref"] == "result:failed"


def test_worker_directory_distinguishes_successful_read_from_historical_running_state():
    original = receipt(
        "result:worker",
        "research.worker.read",
        {
            "id": "reviewer",
            "title": "Scientific review",
            "generation": 1,
            "status": "running",
            "disposition": None,
            "worker_output": None,
        },
        worker_id="reviewer",
    )
    wrapped = receipt("result:wrap", "evidence.result", original, result_ref=original["result_ref"])
    reading = evidence_reading(wrapped, {wrapped["result_ref"]: wrapped})
    assert reading["reading_kind"] == "worker_snapshot"
    assert reading["worker"]["status"] == "running"
    assert reading["current_read"]["arguments"] == {"worker_id": "reviewer"}
    assert original["status"] == "ok"


@pytest.mark.parametrize("section", ["body", "draft", "figures", "details", "html", None])
def test_report_directory_identifies_actual_saved_read(section):
    args = {"reading": section} if section else {}
    original = receipt(
        "result:report",
        "workspace.report.read",
        {"id": "report", "title": "Findings", "narrative": {"text": "Draft prose"}},
        report_id="report",
        **args,
    )
    reading = evidence_reading(original, {original["result_ref"]: original})
    assert reading["reading_kind"] == "report_" + (section or "snapshot")
    assert reading["report"]["id"] == "report"
    assert "Draft prose" not in str(reading)


def exploration(ref, scope, collection, *, current=False):
    descriptive = {
        "sample_variables": ["GB051", "MammalRichness", "BirdRichness"],
        "basis": "language_equal_paired",
        "candidate_units": 812,
        "common_units": 584,
        "language_count": 584,
        "society_count": 602,
        "contribution_count": 620,
        "matching": {
            "language_source": "grambank",
            "society_collection_id": collection,
            "population_id": f"population:{scope}",
            "matching_id": f"matching:{scope}",
        },
        "family_composition": [{"root": "fami0001", "units": 584}],
        "grouped_coverage": [
            {
                "dimension": "family",
                "unit": "language",
                "rows": [
                    {"key": "fami0001", "candidate_count": 702, "common_count": 584, "cells": []}
                ],
            }
        ],
    }
    if current:
        descriptive["common_language_categories"] = [
            {
                "variable_id": "GB051",
                "language_counts_by_code": {"0": 468, "1": 116},
                "named_families_with_one_code": 127,
                "named_families_with_multiple_codes": 17,
                "mixed_family_roots": ["fami0001", "fami0002"],
                "unassigned_languages": 0,
            }
        ]
    return receipt(
        ref,
        "exploration.read",
        {
            "descriptive": descriptive,
            "query": {
                "variables": ["GB051", "MammalRichness"],
                "sample_variables": descriptive["sample_variables"],
                "society_collection_id": collection,
                "family_roots": ["fami0001"],
            },
            "read_assets_id": "assets:original",
            "topology": {"glottolog_table_content_id": "glottolog:original"},
        },
        query={
            "variables": [f"material:{scope}-language", f"material:{scope}-environment"],
            "sample_variables": [
                f"material:{scope}-language",
                f"material:{scope}-environment",
                f"material:{scope}-bird",
            ],
            "society_collection_id": collection,
            "matching_language_source": "grambank",
            "offset": 20,
            "limit": 10,
        },
    )


def test_old_overviews_keep_exact_original_material_and_collection_for_current_reads():
    first = exploration("result:first", "first", "dplace-dataset-ea")
    second = exploration("result:second", "second", "dplace-dataset-sccs")
    saved = deepcopy([first, second])
    results = {item["result_ref"]: item for item in (first, second)}
    for original in (first, second):
        view = evidence_reading(original, results)
        assert view["reading_kind"] == "exploration_overview"
        assert view["saved_counts"]["common_units"] == 584
        assert view["saved_counts"]["contribution_count"] == 620
        assert view["saved_scope"]["basis"] == "language_equal_paired"
        assert view["saved_scope"]["glottolog_table_content_id"] == "glottolog:original"
        assert view["saved_scope"]["matching"]["matching_id"].startswith("matching:")
        assert (
            view["saved_scope"]["society_collection_id"]
            == original["input"]["query"]["society_collection_id"]
        )
        read = view["current_overview"]
        assert read["tool"] == "exploration.read"
        assert read["arguments"]["query"] == {
            **original["input"]["query"],
            "offset": 0,
            "limit": 1,
        }
        assert "common_language_categories" in read["answers"]
        assert "mixed_family_roots" in read["answers"]
        assert "cite the new result" in read["note"]
        assert "common_language_categories" not in view["saved_counts"]
        assert "fami0001" not in repr(view)
    assert [first, second] == saved


def test_fresh_overview_reuses_saved_defaults_for_collection_and_matching_anchor():
    original = exploration("result:old", "first", "dplace-dataset-ea")
    original["input"]["query"].pop("society_collection_id")
    original["input"]["query"]["matching_language_source"] = None
    saved = deepcopy(original)
    read = evidence_reading(original, {})["current_overview"]
    assert read["arguments"]["query"] == {
        **original["input"]["query"],
        "society_collection_id": "dplace-dataset-ea",
        "matching_language_source": "grambank",
        "offset": 0,
        "limit": 1,
    }
    assert original == saved


@pytest.mark.parametrize("categorical", [True, False])
def test_current_overview_indexes_saved_category_counts_without_family_lists(categorical):
    original = exploration("result:current", "first", "dplace-dataset-ea", current=True)
    if not categorical:
        original["data"]["value"]["descriptive"]["common_language_categories"] = []
    view = evidence_reading(original, {})
    assert "current_overview" not in view
    categories = view["saved_counts"]["common_language_categories"]
    if categorical:
        assert categories[0]["language_counts_by_code"] == {"0": 468, "1": 116}
        assert categories[0]["named_families_with_multiple_codes"] == 17
        assert "mixed_family_roots" not in categories[0]
    else:
        assert categories == []


def test_grouped_coverage_wrapper_points_to_original_overview_and_keeps_exact_rows():
    original = exploration("result:exploration", "first", "dplace-dataset-ea")
    ref = original["result_ref"]
    results = {ref: original}
    group = ref + "#/data/value/descriptive/grouped_coverage/0"
    wrapped = receipt("result:group", "evidence.result", resolve(results, group), result_ref=group)
    results[wrapped["result_ref"]] = wrapped
    nested_ref = wrapped["result_ref"] + "#/data/value/rows"
    rows = resolve(results, nested_ref)
    nested = receipt("result:rows", "evidence.result", rows, result_ref=nested_ref)
    saved = deepcopy(nested)

    entry = evidence_reading(nested, results)
    assert entry["reading_kind"] == "grouped_coverage"
    assert "availability and missingness" in entry["answers"]
    assert "outside the common sample" in entry["answers"]
    assert "within-family category variation" in entry["answers"]
    assert entry["overview_ref"] == ref
    assert entry["original_ref"] == group + "/rows"
    assert "current_overview" not in entry
    assert (
        evidence_reading(results[entry["overview_ref"]], results)["current_overview"]["arguments"][
            "query"
        ]["variables"]
        == original["input"]["query"]["variables"]
    )
    assert compact(nested, result_lookup=results.__getitem__)["data"]["value"] == rows
    assert resolve(results, entry["original_ref"]) == rows
    assert nested == saved

    direct = receipt("result:direct", "evidence.result", rows, result_ref=group + "/rows")
    assert evidence_reading(direct, {}) == entry
    assert evidence_reading(nested, {})["reading_kind"] == "located_receipt"


def test_stdout_wrapper_carries_location_without_copying_process_output():
    log = "original process log\n" * 2000
    run = receipt("result:run", "code.execute", {"status": "succeeded", "stdout": log})
    results = {run["result_ref"]: run}
    wrapped = receipt("result:wrapped", "evidence.result", run, result_ref=run["result_ref"])
    results[wrapped["result_ref"]] = wrapped
    pointer = wrapped["result_ref"] + "#/data/value/data/value/stdout"
    leaf = receipt("result:log", "evidence.result", resolve(results, pointer), result_ref=pointer)
    assert evidence_reading(run, results)["reading_kind"] == "execution_receipt"
    entry = evidence_reading(leaf, results)
    assert entry["reading_kind"] == "execution_log"
    assert entry["original_ref"] == run["result_ref"] + "#/data/value/stdout"
    assert "original process log" not in repr(entry)
    assert compact(leaf, result_lookup=results.__getitem__) == {
        **leaf, "input": {"result_ref": entry["original_ref"]},
    }
    assert resolve(results, entry["original_ref"]) == log


@pytest.mark.parametrize(
    ("tool", "kind"),
    [
        ("variables.read", "source_definition"),
        ("analysis.measurement", "source_definition"),
        ("literature.read", "source_text"),
        ("analysis.predictive", "predictive_check"),
        ("workspace.reduction.read", "reduction"),
        ("analysis.result", "model_result"),
    ],
)
def test_known_readers_keep_distinct_reading_scopes(tool, kind):
    assert evidence_reading(receipt("result:known", tool, {}), {})["reading_kind"] == kind


def test_located_chapter_differs_from_candidate_definition_and_unknown_tool():
    original = receipt("result:definitions", "variables.read", None)
    pointer = original["result_ref"] + "#/data/items/0/card/context/chapter_text"
    selected = receipt("result:chapter", "evidence.result", "Chapter", result_ref=pointer)
    assert evidence_reading(selected, {original["result_ref"]: original})["reading_kind"] == (
        "source_text"
    )
    assert evidence_reading(receipt("result:unknown", "unknown", {}), {}) == {}


def test_parallel_reading_directory_preserves_adoptions_and_exact_detail_locations():
    original = exploration("result:parallel", "first", "dplace-dataset-ea", current=True)
    value = original["data"]["value"]
    value["variables"] = [
        {
            "column_id": "material:A",
            "column_name": "Original reading",
            "variable_id": "GB051",
            "adoption": {"id": "material:A", "digest": "original"},
            "scope": {"kind": "language", "family_roots": None},
            "adopted_interpretations": [{"statement": "Preserve source categories"}],
        },
        {
            "column_id": "material:B",
            "column_name": "Expert reading",
            "variable_id": "GB051",
            "adoption": {"id": "material:B", "digest": "corrected"},
            "scope": {"kind": "language", "family_roots": ["family:B"]},
            "adopted_interpretations": [{"statement": "Treat mixed codes as unknown"}],
        },
    ]
    value["descriptive"]["sample_column_ids"] = ["material:A", "material:B"]
    value["descriptive"]["variables"] = [
        {
            "column_id": "material:A",
            "variable_id": "GB051",
            "units": 4,
            "valid_units": 4,
            "excluded_units": 0,
            "exclusion_reasons": {},
        },
        {
            "column_id": "material:B",
            "variable_id": "GB051",
            "units": 3,
            "valid_units": 2,
            "excluded_units": 1,
            "exclusion_reasons": {"unknown": 1},
        },
    ]
    value["descriptive"]["common_language_categories"] = [
        {"column_id": "material:A", "variable_id": "GB051", "language_counts_by_code": {"1": 2}},
        {"column_id": "material:B", "variable_id": "GB051", "language_counts_by_code": {"0": 2}},
    ]
    before = deepcopy(original)
    results = {original["result_ref"]: original}
    entry = evidence_reading(original, results)
    assert entry["saved_scope"]["sample_column_ids"] == ["material:A", "material:B"]
    assert [v["availability"]["valid_units"] for v in entry["saved_columns"]] == [4, 2]
    assert entry["saved_columns"][1]["adoption"]["digest"] == "corrected"
    assert entry["saved_columns"][1]["scope"]["family_roots"] == ["family:B"]
    assert [v["column_id"] for v in entry["saved_counts"]["common_language_categories"]] == [
        "material:A",
        "material:B",
    ]
    for column, expected in zip(entry["saved_columns"], value["variables"], strict=True):
        assert resolve(results, column["column_read"]["arguments"]["result_ref"]) == expected
        assert "adopted_interpretations" not in column
    assert "current_overview" not in entry
    assert original == before


def test_located_probability_read_distinguishes_levels_from_differences_without_loading_fit():
    base = "result:saved#/data/value/category_probabilities/result/"
    difference = receipt("result:diff", "evidence.result", [
        {"variable_id": "v", "from_code_id": "a", "to_code_id": "b", "posterior": {}}
    ], result_ref=base+"differences")
    level = receipt("result:prob", "evidence.result", [
        {"variable_id": "v", "code_id": "a", "posterior": {}}
    ], result_ref=base+"categories")
    assert evidence_reading(difference, {})["reading_kind"] == "category_probability_differences"
    assert evidence_reading(level, {})["reading_kind"] == "category_probability_levels"
    assert evidence_reading({**level, "input": difference["input"]}, {})["reading_kind"] == "located_receipt"
