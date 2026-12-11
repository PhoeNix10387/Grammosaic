"""The explanation view indexes every saved direction without changing original facts."""

from copy import deepcopy
from itertools import permutations

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.app.research.discussions import selected_category_differences
from grammosaic.assistant.workflows.result_reading import model_result
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import ConflictError
from grammosaic.research.objects import CategoryDifferenceSelection


def category_result():
    codes = [f"X-{i}" for i in range(1, 6)]
    return {
        "version": "relationship-result-view-v3",
        "facts": [{"pointer": "/input/sample", "value": {"languages": 5}}],
        "input": {
            "sample": {"languages": 5},
            "terms": [
                {
                    "kind": "nominal",
                    "variable_id": "X",
                    "index_variable_mapping": [{"code_id": code} for code in codes],
                },
                {"kind": "continuous", "variable_id": "continuous-X"},
            ],
        },
        "ess": {"status": "not_computed", "estimates": []},
        "contrasts": [
            {
                "definition": {
                    "kind": "category_comparison",
                    "variable_id": "X",
                    "numerator_code_id": a,
                    "denominator_code_id": b,
                },
                "odds_ratio": {"q025": 0.5, "median": 1.2, "q975": 2.0},
                "source": {"artifact": "result", "pointer": f"/contrasts/{i}"},
            }
            for i, (a, b) in enumerate(reversed(list(permutations(codes, 2))))
        ],
    }


def test_all_pairs_and_both_original_directions_remain_located():
    value = category_result()
    original = deepcopy(value)
    ref = "result:original"
    view = model_result(value, ref)
    scope = view["category_comparisons"][0]
    assert (scope["pair_count"], scope["saved_direction_count"], scope["complete"]) == (
        10,
        20,
        True,
    )
    assert len(view["category_comparisons"]) == 1  # Continuous increments are not category pairs.
    pair = next(p for p in scope["pairs"] if p["code_ids"] == ["X-3", "X-5"])
    assert len(pair["directions"]) == 2
    assert {(d["numerator_code_id"], d["denominator_code_id"]) for d in pair["directions"]} == {
        ("X-3", "X-5"),
        ("X-5", "X-3"),
    }
    results = {ref: {"status": "ok", "data": {"value": value}}}
    for group in scope["pairs"]:
        for direction in group["directions"]:
            saved = resolve(results, direction["evidence_ref"])
            index = int(direction["contrast_name"].rsplit("/", 1)[1])
            assert saved == value["contrasts"][index]
            assert saved["definition"]["numerator_code_id"] == direction["numerator_code_id"]
            assert saved["odds_ratio"]["q025"] < 1 < saved["odds_ratio"]["q975"]
    assert value == original
    assert view["contrasts"] == original["contrasts"]
    assert view["ess"] == original["ess"]  # No invented or substituted ESS.
    assert value["facts"][0]["pointer"] == "/input/sample"


def test_missing_saved_reverse_is_a_gap_not_an_invented_comparison():
    value = category_result()
    value["contrasts"].pop()
    scope = model_result(value, "result:original")["category_comparisons"][0]
    assert scope["pair_count"] == 10
    assert scope["expected_direction_count"] == 20
    assert scope["saved_direction_count"] == 19 and not scope["complete"]
    assert sum(len(p["directions"]) for p in scope["pairs"]) == 19


def test_whole_contrast_and_matched_ess_handles_preserve_different_array_orders():
    value = category_result()
    value["ess"]["estimates"] = [
        {"definition": deepcopy(contrast["definition"]), "ess": 500}
        for contrast in reversed(value["contrasts"])
    ]
    result = {
        "result_ref": "original",
        "status": "ok",
        "tool": "analysis.result",
        "data": {"value": value},
    }
    handles = EvidenceHandles()
    handles.register(result)
    view = handles.encode(model_result(value, "original"))
    pair = next(
        p for p in view["category_comparisons"][0]["pairs"] if p["code_ids"] == ["X-3", "X-5"]
    )
    for direction in pair["directions"]:
        assert direction["evidence_ref"].startswith("E1.contrast")
        assert direction["ess_evidence_ref"].startswith("E1.ess")
        contrast = resolve({"original": result}, handles.decode(direction["evidence_ref"]))
        ess = resolve({"original": result}, handles.decode(direction["ess_evidence_ref"]))
        assert ess["definition"] == contrast["definition"]
        assert direction["saved_estimates"]["odds_ratio"] == contrast["odds_ratio"]
        assert direction["matched_ess"] == ess


def test_default_result_context_defers_point_arrays_without_losing_original_values():
    value = category_result()
    value["version"] = "relationship-result-view-v3"
    value["input"]["design"] = {"rank": 5, "fixed_part_prior_predictive": [{"point": 1}]}
    value["ess"]["conditions"] = {"point_rule": "original rule", "language_points": [{"p": 0.5}]}
    original = deepcopy(value)
    result = {
        "result_ref": "saved",
        "tool": "analysis.result",
        "status": "ok",
        "data": {"value": value},
    }
    view = compact(result)["data"]
    for parent, field in (
        (view["input"]["design"], "fixed_part_prior_predictive"),
        (view["ess"]["conditions"], "language_points"),
    ):
        deferred = parent[field]
        assert deferred["state"] == "not_expanded" and deferred["records"] == 1
        assert len(resolve({"saved": result}, deferred["evidence_ref"])) == 1
    assert view["input"]["design"]["rank"] == 5
    assert view["ess"]["conditions"]["point_rule"] == "original rule"
    assert resolve({"saved": result}, view["contrasts"]["evidence_ref"]) == original["contrasts"]
    assert value == original


def test_result_overview_locates_frozen_detail_and_each_original_probability_direction():
    value = category_result()
    frozen = value["input"]
    frozen["input_id"] = "original-input-id"
    frozen["specification"] = {"scope": {"family_roots": ["original-family"]}, "terms": ["term"]}
    term = frozen["terms"][0]
    term["levels"] = [{"code_id": "X-1", "label": "Category X-1", "source": "original-source"}]
    term["category_support"] = [
        {"code_id": "X-1", "languages": 2, "contribution_indices": [0, 2]},
    ]
    saved_probability = {"mean": 0.6, "sd": 0.15, "q025": 0.2, "median": 0.6, "q975": 0.8}
    value["category_probabilities"] = {
        "status": "complete",
        "result": {
            "categories": [{"variable_id": "X", "code_id": "X-1", "posterior": saved_probability}],
            "differences": [
                {
                    "variable_id": "X",
                    "from_code_id": "X-2",
                    "to_code_id": "X-1",
                    "posterior": {"median": 0.126, "q025": -0.038, "q975": 0.271},
                },
                {
                    "variable_id": "X",
                    "from_code_id": "X-1",
                    "to_code_id": "X-2",
                    "posterior": {"median": -0.126, "q025": -0.271, "q975": 0.038},
                },
            ],
            "provenance": {"fit_sha256": "original-fit"},
        },
    }
    ref = "result:original"
    saved = {"tool": "analysis.result", "status": "ok", "result_ref": ref, "data": {"value": value}}
    original = deepcopy(saved)
    results = {ref: saved}

    def read(reference, receipt_id):
        receipt = {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": receipt_id,
            "input": {"result_ref": reference},
            "data": {"value": resolve(results, reference)},
        }
        results[receipt_id] = receipt
        return compact(receipt, result_lookup=results.__getitem__)["data"]["value"]

    shown = compact(saved)
    assert shown["projection"] == "analysis_result_overview"
    result = shown["data"]
    assert result["input"]["input_id"] == "original-input-id"
    assert result["input"]["specification"] == {"scope": frozen["specification"]["scope"]}
    assert result["input"]["terms"][0]["levels"] == [{"code_id": "X-1", "label": "Category X-1"}]
    probabilities = result["category_probabilities"]["result"]
    assert probabilities["categories"][0]["posterior"] == saved_probability
    directions = probabilities["differences"]
    assert directions["direction_fields"] == ["variable_id", "from_code_id", "to_code_id", "estimate_ref"]
    assert [d[:3] for d in directions["directions"]] == [["X", "X-2", "X-1"], ["X", "X-1", "X-2"]]
    for row in directions["directions"]:
        estimate = resolve(results, row[3])
        assert [estimate[k] for k in directions["direction_fields"][:3]] == row[:3]
    assert "category_probabilities" not in result["category_comparisons"][0]

    base = ref + "#/data/value"
    for index, (path, expected) in enumerate([
        ("", result),
        ("/input", result["input"]),
        ("/category_probabilities", result["category_probabilities"]),
        ("/category_probabilities/result", probabilities),
    ]):
        receipt = f"result:parent-read-{index}"
        assert read(base + path, receipt) == expected
        assert read(receipt + "#/data/value", f"result:nested-read-{index}") == expected

    for index, (pointer, detail) in enumerate(shown["detail_reads"].items()):
        reference = detail["arguments"]["result_ref"]
        assert reference == base + pointer
        if pointer != "/facts":  # Fact reads add their citation IDs.
            assert read(reference, f"result:detail-read-{index}") == resolve(results, reference)
    original_differences = value["category_probabilities"]["result"]["differences"]
    for index, raw_difference in enumerate(original_differences):
        reference = directions["evidence_ref"] + f"/{index}"
        assert read(reference, f"result:direction-read-{index}") == raw_difference
    assert saved == original


def test_each_direction_locates_its_own_ess_without_using_category_marginals():
    value = category_result()
    estimates = [
        {
            "definition": deepcopy(contrast["definition"]),
            "status": "available",
            "ess": 500.0
            + sum(
                int(code.rsplit("-", 1)[1])
                for code in (
                    contrast["definition"]["numerator_code_id"],
                    contrast["definition"]["denominator_code_id"],
                )
            ),
            "source": {"artifact": "ess", "pointer": f"/estimates/{i}"},
        }
        for i, contrast in enumerate(reversed(value["contrasts"]))
    ]  # A different order from contrasts must not misassign a pair's ESS.
    value["ess"] = {
        "status": "available",
        "estimates": estimates,
        "parameter_estimates": [{"code_id": "X-3", "ess": 123.0}],
    }
    original = deepcopy(value)
    ref = "result:original"
    results = {ref: {"status": "ok", "data": {"value": value}}}
    scope = model_result(value, ref)["category_comparisons"][0]
    for pair in scope["pairs"]:
        saved = [resolve(results, d["ess_evidence_ref"]) for d in pair["directions"]]
        assert saved[0]["ess"] == saved[1]["ess"]
        for direction, estimate in zip(pair["directions"], saved, strict=True):
            contrast = resolve(results, direction["evidence_ref"])
            assert estimate["definition"] == contrast["definition"]
    pair = next(p for p in scope["pairs"] if p["code_ids"] == ["X-3", "X-5"])
    assert resolve(results, pair["directions"][0]["ess_evidence_ref"])["ess"] == 508.0
    assert value == original


def test_missing_or_ambiguous_ess_is_not_filled_from_reverse_or_other_pairs():
    value = category_result()
    first = value["contrasts"][0]
    estimate = {
        "definition": deepcopy(first["definition"]),
        "status": "unavailable",
        "ess": None,
        "reason": {"code": "singular", "message": "Original calculation unavailable"},
    }
    value["ess"]["estimates"] = [estimate]
    ref = "result:original"
    results = {ref: {"status": "ok", "data": {"value": value}}}
    scope = model_result(value, ref)["category_comparisons"][0]
    directions = [d for p in scope["pairs"] for d in p["directions"]]
    linked = [d for d in directions if d["ess_evidence_ref"]]
    assert len(linked) == 1
    assert resolve(results, linked[0]["ess_evidence_ref"]) == estimate
    value["ess"]["estimates"].append(deepcopy(estimate))
    scope = model_result(value, ref)["category_comparisons"][0]
    assert all(d["ess_evidence_ref"] is None for p in scope["pairs"] for d in p["directions"])


def test_probability_directions_match_codes_not_array_order_and_locate_original_facts():
    value = category_result()
    codes = [item["code_id"] for item in value["input"]["terms"][0]["index_variable_mapping"]]
    for item in value["input"]["terms"][0]["index_variable_mapping"]:
        item["label"] = "Category " + item["code_id"]
    differences = [
        {
            "variable_id": "X",
            "from_code_id": a,
            "to_code_id": b,
            "posterior": {"median": i / 100, "mean": 0.9, "q025": -0.3, "q975": 0.3},
        }
        for i, (a, b) in enumerate(permutations(codes, 2))
    ]  # Deliberately opposite to the saved OR array ordering.
    value["category_probabilities"] = {
        "status": "available",
        "result": {
            "categories": [
                {
                    "variable_id": "X",
                    "code_id": code,
                    "posterior": {"median": 0.4, "mean": 0.5, "q025": 0.2, "q975": 0.6},
                }
                for code in reversed(codes)
            ],
            "differences": differences,
        },
    }
    for kind in ("categories", "differences"):
        for i, saved in enumerate(value["category_probabilities"]["result"][kind]):
            value["facts"].append(
                {
                    "pointer": f"/category_probabilities/result/{kind}/{i}/posterior",
                    "value": deepcopy(saved["posterior"]),
                }
            )
    original = deepcopy(value)
    ref = "result:original"
    results = {ref: {"status": "ok", "data": {"value": value}}}
    view = model_result(value, ref)
    scope = view["category_comparisons"][0]
    issued = {fact["id"] for fact in view["facts"]}
    for row in scope["category_probabilities"]:
        assert row["label"] == "Category " + row["code_id"]
        assert row["statistic"] == "posterior_median"
        assert row["median"] == 0.4  # Not the saved mean.
        assert row["evidence_ref"] in issued
        assert resolve(results, row["evidence_ref"])["median"] == row["median"]
        assert row["interval"] == {
            "mass": 0.95,
            "construction": "equal_tailed",
            "lower": 0.2,
            "upper": 0.6,
        }
    for pair in scope["pairs"]:
        for direction in pair["directions"]:
            row = direction["probability_difference"]
            saved = next(
                d
                for d in differences
                if d["from_code_id"] == direction["reference_code_id"]
                and d["to_code_id"] == direction["target_code_id"]
            )
            assert row["operation"] == "target_minus_reference"
            assert row["from_code_id"] == direction["denominator_code_id"]
            assert row["to_code_id"] == direction["numerator_code_id"]
            assert row["median"] == saved["posterior"]["median"]
            assert resolve(results, row["evidence_ref"]) == saved["posterior"]
            assert row["evidence_ref"] in issued
    assert value == original
    assert view["category_probabilities"] == original["category_probabilities"]


def test_missing_probability_direction_is_not_derived_from_reverse():
    value = category_result()
    definition = value["contrasts"][0]["definition"]
    value["category_probabilities"] = {
        "status": "available",
        "result": {
            "categories": [],
            "differences": [
                {
                    "variable_id": "X",
                    "from_code_id": definition["numerator_code_id"],
                    "to_code_id": definition["denominator_code_id"],
                    "posterior": {"median": 0.1, "q025": -0.2, "q975": 0.3},
                }
            ],
        },
    }
    scope = model_result(value, "result:original")["category_comparisons"][0]
    rows = [d for p in scope["pairs"] for d in p["directions"]]
    direction = next(d for d in rows if d["contrast_name"] == "/contrasts/0")
    assert direction["probability_difference"] is None
    assert sum(row["probability_difference"] is not None for row in rows) == 1


def test_selected_result_discussion_locates_the_saved_probability_difference():
    value = category_result()
    selected = value["contrasts"][0]
    definition = selected["definition"]
    difference = {
        "variable_id": definition["variable_id"],
        "from_code_id": definition["denominator_code_id"],
        "to_code_id": definition["numerator_code_id"],
        "posterior": {"median": 0.126, "q025": -0.038, "q975": 0.271},
    }
    reverse = {
        **difference,
        "from_code_id": difference["to_code_id"],
        "to_code_id": difference["from_code_id"],
        "posterior": {"median": -0.126, "q025": -0.271, "q975": 0.038},
    }
    probabilities = {"differences": [reverse, difference]}
    value["category_probabilities"] = {"status": "complete", "result": probabilities}
    semantics = {"operation": "target_minus_reference", "unit": "probability_difference"}
    value["quantity_semantics"] = {"category_probability_difference": semantics}
    ref = "result:discussion"
    saved = {
        "tool": "workspace.reference",
        "status": "ok",
        "result_ref": ref,
        "data": {"value": {
            "kind": "result",
            "request": {"contrast_index": 0},
            "value": {"id": "original-result-handle", "value": value},
        }},
    }
    original = deepcopy(saved)
    selection = compact(saved)["data"]["value"]["selection"]
    assert selection["contrast"]["value"] == selected
    assert selection["probability_difference"]["value"] == difference
    assert selection["probability_difference"]["quantity_semantics"] == semantics
    reference = selection["probability_difference"]["read"]["arguments"]["result_ref"]
    assert resolve({ref: saved}, reference) == difference
    assert reference.endswith("/differences/1")
    assert saved == original
    for unmatchable in ([reverse], [difference, difference]):
        probabilities["differences"] = unmatchable
        selection = compact(saved)["data"]["value"]["selection"]
        assert selection["contrast"]["value"] == selected
        assert "probability_difference" not in selection


def test_matrix_discussion_keeps_only_the_selected_saved_directions_and_intervals():
    value = category_result()
    value["result_id"] = "original-result"
    value["input"]["input_id"] = "original-input"
    value["input"]["terms"][0]["levels"] = [
        {"code_id": f"X-{n}", "label": f"类别 {n}"} for n in range(1, 4)
    ]
    differences = [
        {
            "variable_id": "X", "from_code_id": source, "to_code_id": target,
            "posterior": {"median": median, "q025": low, "q975": high},
        }
        for source, target, median, low, high in (
            ("X-1", "X-2", 0.2, 0.13, 0.25),
            ("X-2", "X-1", -0.17, -0.23, -0.1),
            ("X-2", "X-3", 0.09, -0.04, 0.16),
        )
    ]
    value["category_probabilities"] = {"status": "complete", "result": {
        "input_id": "original-input", "result_id": "original-result", "differences": differences,
    }}
    request = CategoryDifferenceSelection(
        variable_id="X", cells=[
            {"from_code_id": d["from_code_id"], "to_code_id": d["to_code_id"]}
            for d in [differences[1], differences[0]]
        ],
    )
    selected = selected_category_differences(value, request)
    assert selected == [differences[1], differences[0]]
    reference = "result:discussion"
    artifact = {"tool": "workspace.reference", "status": "ok", "result_ref": reference,
                "data": {"value": {
                    "kind": "result", "request": {"category_difference_selection": request.model_dump()},
                    "category_differences": selected,
                    "value": {"id": "original-handle", "value": value},
                }}}
    compacted = compact(artifact)["data"]["value"]["selection"]["category_differences"]
    assert compacted["direction"] == "target (column) minus reference (row)"
    assert [cell["value"] for cell in compacted["cells"]] == selected
    assert compacted["cells"][0]["target_label"] == "类别 1"
    assert compacted["cells"][0]["reference_label"] == "类别 2"
    assert resolve({reference: artifact}, compacted["cells"][0]["read"]["arguments"]["result_ref"]) == selected[0]
    probabilities = value["category_probabilities"]["result"]
    for invalid in (differences[1:], [differences[0], *differences]):
        probabilities["differences"] = invalid
        with pytest.raises(ConflictError):
            selected_category_differences(value, request)


def test_decomposition_readout_preserves_estimands_and_actual_joint_evidence():
    value = category_result()
    value["family_decomposition"] = {
        "focal_variable_id": "X",
        "contrasts": [
            {"contrast_id": "X-1→X-2", "estimand": estimand,
             "log_odds": {"q025": -2, "median": 0.1, "q975": 3},
             "identified_by_design": False, "information_reason": "No within variation"}
            for estimand in ("within_family", "between_family", "between_minus_within")
        ],
        "support": {
            "within_rank": 0,
            "between_rank": 1,
            "within_information_reason": "No within variation",
            "language_keys": ["a", "b"],
            "within_values": [[0], [0]],
            "family_support": [{"family_root": "f", "languages": 2}],
        },
        "reference_language_keys": ["a", "b"],
    }
    value["input"]["design"] = {
        "rank": 2,
        "family_decomposition": deepcopy(value["family_decomposition"]["support"]),
    }
    value["parameters"] = [{"variable_id": "X", "estimand": "within_family"}]
    original = deepcopy(value)
    parsed = model_result(value, "saved")
    assert parsed["category_comparisons"] == []
    readout = parsed["decomposition_readout"]
    assert parsed["family_decomposition"]["support"] == original["family_decomposition"]["support"]
    assert not {"support", "contrasts", "reference_language_keys"} & readout.keys()
    assert readout["contrast_readouts"][2]["estimand"] == "between_minus_within"
    assert readout["contrast_readouts"][2]["evidence_ref"] == (
        "saved#/data/value/family_decomposition/contrasts/2"
    )
    assert readout["parameter_readouts"][0]["evidence_ref"] == "saved#/data/value/parameters/0"
    assert value == original
    artifact = dict(tool="analysis.result", status="ok", result_ref="saved", data={"value": value})
    projected = compact(artifact)
    support = projected["data"]["family_decomposition"]["support"]
    assert support["within_rank"] == 0 and support["between_rank"] == 1
    assert support["within_information_reason"] == "No within variation"
    assert support["language_keys"]["records"] == 2
    assert projected["data"]["input"]["design"]["rank"] == 2
    assert projected["data"]["family_decomposition"]["contrasts"]["records"] == 3
    assert projected["data"]["decomposition_readout"] == readout
    assert resolve(
        {"saved": artifact},
        projected["detail_reads"]["/family_decomposition/contrasts"]["arguments"]["result_ref"],
    ) == original["family_decomposition"]["contrasts"]
    for pointer, reader in projected["detail_reads"].items():
        reference = reader["arguments"]["result_ref"]
        assert reader["tool"] == "evidence.result"
        assert reference == "saved#/data/value" + pointer
        assert isinstance(resolve({"saved": artifact}, reference), list)
    assert value == original


def test_interval_counts_distinguish_directions_from_pairs_and_missing_intervals():
    from grammosaic.assistant.workflows.model_feedback import pairwise_interval_counts
    def row(a, b, lo, hi, variable="x"):
        return {"variable_id": variable, "from_code_id": a, "to_code_id": b,
                "posterior": {"q025": lo, "q975": hi}}
    rows = [row("one","two",-.4,-.1),row("two","one",.1,.4),row("one","three",0,.2),
            row("one","four",None,None),row("one","two",-.3,.2,variable="z")]
    assert pairwise_interval_counts(rows) == [
        {"variable_id":"x","pairs_with_interval":2,"pairs_excluding_zero":1,
         "directions_with_interval":3,"directions_excluding_zero":2},
        {"variable_id":"z","pairs_with_interval":1,"pairs_excluding_zero":0,
         "directions_with_interval":1,"directions_excluding_zero":0},
    ]
