"""PPC subtree readings preserve all scientific summaries and exact deep reads."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.types import Invocation, digest
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact


@pytest.fixture
def saved():
    groups = [
        {
            "dimension": "family" if i else "overall",
            "variable_id": None,
            "value": f"family-{i}" if i else None,
            "label": f"Original family {i}",
            "unit": "language",
            "denominator_kind": "distinct_languages",
            "denominator": 2,
            "language_object_keys": [f"l-{i}-a", f"l-{i}-b"],
            "society_object_keys": [f"s-{i}"],
            "contribution_indices": [i * 2, i * 2 + 1],
            "event_fraction": {
                "observed": 0.95,
                "median": 0.5,
                "interval50": [0.4, 0.6],
                "interval": [0.2, 0.8],
                "interval_probability": 0.95,
                "fraction_at_or_below_observed": 1.0,
                "fraction_at_or_above_observed": 0.0,
                "draws": [0.2, 0.4, 0.6, 0.8],
            },
            "warnings": ["Original group limitation"],
        }
        for i in range(12)
    ]
    groups[-1].update(
        dimension="society_area",
        unit="weighted_society_contribution",
        denominator_kind="original_contribution_weight_sum",
        denominator=1.5,
        unavailable_reason="Original partial support reason",
    )
    return {
        "tool": "analysis.predictive",
        "status": "ok",
        "result_ref": "result:original-predictive",
        "data": {
            "value": {
                "status": "complete",
                "kind": "posterior",
                "input_id": "original-input",
                "result_handle": "original-result-handle",
                "content_result_id": "original-content-result",
                "value": {
                    "groups": groups,
                    "checks": [],
                    "provenance": {"input_id": "original-input"},
                    "warnings": ["Original saved warning"],
                    "extreme_probability_share": {"draws": [0.1], "median": 0.1},
                    "probability_histogram": {"counts_by_draw": [[2]], "denominator": 2},
                },
            }
        },
    }


def read(saved, pointer):
    reference = saved["result_ref"] + "#" + pointer
    ctx = Invocation("owner", "research", {}, results={saved["result_ref"]: saved})
    data = EvidenceTools().result(ctx, SimpleNamespace(result_ref=reference))
    return {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:" + digest(reference),
        "input": {"result_ref": reference},
        "data": data,
    }


def assert_group_summary(summary, original, saved):
    members = {"language_object_keys", "society_object_keys", "contribution_indices"}
    for field, value in original.items():
        if field not in members | {"event_fraction"}:
            assert summary[field] == value
    assert not members & summary.keys()
    assert summary["event_fraction"] == {
        key: value for key, value in original["event_fraction"].items() if key != "draws"
    }
    assert summary["language_count"] == len(original["language_object_keys"])
    assert summary["society_count"] == len(original["society_object_keys"])
    assert summary["contribution_count"] == len(original["contribution_indices"])
    detail_ref = summary["detail_read"]["arguments"]["result_ref"]
    assert resolve({saved["result_ref"]: saved}, detail_ref) == original
    for pointer, detail in summary["detail_reads"].items():
        exact = read(saved, detail["arguments"]["result_ref"].partition("#")[2])
        expected = original
        for field in pointer.split("/"):
            expected = expected[field]
        assert exact["data"]["value"] == expected
        assert compact(exact) == exact


def test_group_directory_keeps_every_group_statistic_and_deep_read(saved):
    before = deepcopy(saved)
    raw = read(saved, "/data/value/value/groups")
    raw_before = deepcopy(raw)
    shown = compact(raw)
    assert {k: v for k, v in shown.items() if k != "data"} == {
        k: v for k, v in raw.items() if k != "data"
    }
    directory = shown["data"]["value"]
    assert directory["group_count"] == 12
    assert directory["dimensions"] == {"overall": 1, "family": 10, "society_area": 1}
    assert len(directory["groups"]) == len(raw["data"]["value"])
    for summary, original in zip(directory["groups"], raw["data"]["value"], strict=True):
        assert_group_summary(summary, original, saved)
    # The handler and invocation retain the actual full result, never this view.
    assert raw == raw_before
    assert saved == before


@pytest.mark.parametrize("index", [0, 4, 11])
def test_single_group_and_repeated_read_share_original_summary_and_identity(saved, index):
    raw = read(saved, f"/data/value/value/groups/{index}")
    summary = compact(raw)["data"]["value"]
    assert_group_summary(summary, raw["data"]["value"], saved)
    root_reread = read(raw, "")
    assert compact(root_reread)["data"]["value"] == summary
    subtree_reread = read(raw, "/data/value")
    parents = {item["result_ref"]: item for item in (saved, raw)}
    nested = compact(subtree_reread, result_lookup=parents.__getitem__)
    assert_group_summary(nested["data"]["value"], raw["data"]["value"], saved)
    assert nested["result_ref"] == subtree_reread["result_ref"]


def test_directory_rereads_and_short_handles_reach_exact_original_arrays(saved):
    raw = read(saved, "/data/value/value/groups")
    nested = read(raw, "/data/value")
    directory = compact(nested)["data"]["value"]
    assert directory["group_count"] == 12
    for summary, original in zip(directory["groups"], raw["data"]["value"], strict=True):
        assert_group_summary(summary, original, raw)
    handles = EvidenceHandles()
    handles.register(saved)
    assert handles.decode("E1.groups") == raw["input"]["result_ref"]
    for group in handles.encode(compact(raw))["data"]["value"]["groups"]:
        for detail in group["detail_reads"].values():
            ref = handles.decode(detail["arguments"])["result_ref"]
            assert isinstance(resolve({saved["result_ref"]: saved}, ref), list)


def test_overview_keeps_all_outside_interval_groups_and_same_support_summaries(saved):
    view = compact(saved)["data"]["value"]
    family = view["group_overview"]["family"]
    assert family["group_count"] == family["outside_saved_interval_count"] == 10
    assert len(family["outside_saved_interval"]) == 10
    assert family["display_order"] == "original saved group order"
    directory = compact(read(saved, "/data/value/value/groups"))["data"]["value"]
    assert view["groups"][0] == directory["groups"][0]
    assert family["outside_saved_interval"] == directory["groups"][1:11]


def test_parent_and_nested_check_reads_defer_draws_but_preserve_bindings(saved):
    check = {
        "check_id": "original-structure-check",
        "kind": "spatial_disagreement",
        "definition": "Original discrepancy definition",
        "unit": "disagreement_fraction",
        "statistic": {"observed": 0.4, "median": 0.6, "draws": [0.4, 0.5, 0.8]},
    }
    source = saved["data"]["value"]["value"]
    source["checks"] = [check]
    source["joint_probability_draws"] = [[0.1], [0.2]]
    results = {saved["result_ref"]: saved}
    owned = compact(saved)["data"]
    directory_entry = owned["value"]["checks"][0]
    check_base = saved["result_ref"] + "#/data/value/value/checks"
    shown_check = {
        **check,
        "statistic": {k: v for k, v in check["statistic"].items() if k != "draws"},
        "detail_read": {"tool": "evidence.result", "arguments": {"result_ref": check_base + "/0"}},
        "draws_read": {
            "tool": "evidence.result",
            "arguments": {"result_ref": check_base + "/0/statistic/draws"},
        },
    }
    assert directory_entry["detail_read"] == shown_check["detail_read"]
    assert not {"definition", "statistic", "highlight"} & directory_entry.keys()
    assert owned["value"]["check_detail_read"]["arguments"]["result_ref"] == check_base
    for pointer, expected in (
        ("/data", {"value": owned}),
        ("/data/value", owned),
        ("/data/value/value", owned["value"]),
        ("/data/value/value/checks", [shown_check]),
        ("/data/value/value/checks/0", shown_check),
        ("/data/value/value/checks/0/statistic", shown_check["statistic"]),
        (
            "/data/value/value/groups/0/event_fraction",
            owned["value"]["groups"][0]["event_fraction"],
        ),
    ):
        raw = read(saved, pointer)
        results[raw["result_ref"]] = raw
        projected = compact(raw, result_lookup=results.__getitem__)
        assert projected["data"]["value"] == expected
        if pointer == "/data/value/value":
            assert projected["owned_context"]["input_id"] == "original-input"
            assert projected["owned_context"]["result_handle"] == "original-result-handle"
        nested = read(raw, "/data/value")
        assert compact(nested, result_lookup=results.__getitem__)["data"]["value"] == expected
        nested_wrapper = read(raw, "/data")
        assert compact(nested_wrapper, result_lookup=results.__getitem__)["data"]["value"] == expected
    assert "draws" not in shown_check["statistic"]
    reference = shown_check["draws_read"]["arguments"]["result_ref"]
    exact = read(saved, reference.partition("#")[2])
    assert compact(exact, result_lookup=results.__getitem__) == exact
    assert resolve(results, reference) == check["statistic"]["draws"]
    assert resolve(results, saved["result_ref"] + "#/data/value/value") == source


def test_check_directory_preserves_all_ids_status_and_saved_interval_highlights(saved):
    source = saved["data"]["value"]["value"]
    checks = source["checks"] = [
        {
            "check_id": f"original-check-{i}",
            "kind": kind,
            "status": "available" if observed is not None else "unavailable",
            "label": f"Original check {i}",
            "unit": unit,
            "definition": "Original definition",
            "support": {"denominator": 2},
            "statistic": {
                "observed": observed,
                "median": 0.5,
                "interval50": [0.4, 0.6],
                "interval": [0.2, 0.8],
                "interval_probability": 0.95,
                "draws": [0.2, 0.4, 0.6, 0.8],
            } if observed is not None else None,
            "unavailable_reason": "Original reason" if observed is None else None,
        }
        for i, (kind, unit, observed) in enumerate([
            ("category_contrast", "rate_difference", 0.1),
            ("category_contrast", "rate_difference", 0.8),
            ("category_contrast", "rate_difference", None),
            ("spatial_disagreement", "disagreement_fraction", 0.9),
            ("group_dispersion", "weighted_rate_variance", 0.7),
        ])
    ]
    original = deepcopy(saved)
    view = compact(saved)["data"]["value"]
    assert view["check_overview"] == {
        "category_contrast": {
            "check_count": 3,
            "status_counts": {"available": 2, "unavailable": 1},
            "outside_saved_interval_count": 1,
        },
        "spatial_disagreement": {
            "check_count": 1,
            "status_counts": {"available": 1},
            "outside_saved_interval_count": 1,
        },
        "group_dispersion": {
            "check_count": 1,
            "status_counts": {"available": 1},
            "outside_saved_interval_count": 0,
        },
    }
    positions = ["below", None, None, "above", "within"]
    for check, summary, position in zip(checks, view["checks"], positions, strict=True):
        for key in ("check_id", "kind", "status", "label", "unit"):
            assert summary[key] == check[key]
        assert not {"definition", "support", "statistic"} & summary.keys()
        ref = summary["detail_read"]["arguments"]["result_ref"]
        assert resolve({saved["result_ref"]: saved}, ref) == check
        if position is None:
            assert "highlight" not in summary
        else:
            assert summary["highlight"] == {
                **{k: v for k, v in check["statistic"].items() if k != "draws"},
                "position_relative_to_saved_interval": position,
            }
    assert view["checks"][2]["unavailable_reason"] == "Original reason"
    assert view["report_figure_choices"]["check_ids"] == [
        "overall", *[check["check_id"] for check in checks]
    ]
    assert saved == original


def test_predictive_discussion_parent_reads_use_the_bound_overview(saved):
    owned = saved["data"]["value"]
    attachment = {
        "tool": "workspace.reference",
        "status": "ok",
        "result_ref": "result:attachment",
        "data": {"value": {"kind": "predictive", "value": owned}},
    }
    lookup = {attachment["result_ref"]: attachment}.__getitem__
    overview = compact(attachment)
    assert compact(read(attachment, ""))["data"]["value"] == overview
    for pointer, expected in (
        ("/data", overview["data"]),
        ("/data/value", overview["data"]["value"]),
        ("/data/value/value", overview["data"]["value"]["value"]),
        ("/data/value/value/value", overview["data"]["value"]["value"]["value"]),
    ):
        raw = read(attachment, pointer)
        assert compact(raw, result_lookup=lookup)["data"]["value"] == expected
    exact = read(attachment, "/data/value/value/value/extreme_probability_share/draws")
    assert compact(exact, result_lookup=lookup) == exact
    assert exact["data"]["value"] == [0.1]


def test_empty_directory_and_failed_read_retain_actual_values_and_reasons(saved):
    saved["data"]["value"]["value"]["groups"] = []
    empty = read(saved, "/data/value/value/groups")
    assert compact(empty) == empty
    failed = {
        **empty,
        "status": "error",
        "data": None,
        "error": {"code": "invalid_reference", "message": "Original saved reason"},
    }
    assert compact(failed) == failed
