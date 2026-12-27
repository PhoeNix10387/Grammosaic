"""Compact receipts preserve original evidence and scientific qualification."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve


def receipt(tool, value, *, reference="record-result", **extra):
    return {
        "tool": tool,
        "status": "ok",
        "result_ref": reference,
        "input": {"content": "Submitted body", "operation_id": "operation"},
        "data": {"value": value},
        **extra,
    }


def record(**changes):
    return {
        "id": "record-1",
        "text": "Submitted body",
        "content": "Submitted body",
        "summary": "Qualified finding",
        "status": "needs_review",
        "qualification": "Synthetic only",
        "limitations": ["Incomplete sample"],
        "basis": "inference",
        "origin": {"actor": "assistant"},
        "evidence_refs": ["source#/data/value"],
        "bindings": [{"analysis_result": "original-result"}],
        "targets": [{"kind": "result", "id": "original-result"}],
        "related_record_ids": ["prior"],
        "supersedes": "prior",
        "superseded_by": "correction",
        "action": "correct",
        **changes,
    }


@pytest.mark.parametrize("tool", ["research.record.save", "research.record.read"])
@pytest.mark.parametrize("different_text", [False, True])
def test_record_receipt_retains_scope_provenance_and_exact_original_readers(tool, different_text):
    value = record(
        **({"text": "Submitted body; applies only to original sample"} if different_text else {})
    )
    original = receipt(tool, value)
    stored = deepcopy(original)
    projected = compact(original)
    shown = projected["data"]["value"]
    assert original == stored
    assert "input" not in projected
    for key in value.keys() - {"text", "content"}:
        assert shown[key] == value[key]
    assert ("text" in shown) == different_text
    if different_text:
        assert shown["text"] == value["text"]
    if tool.endswith("save"):
        assert "content" not in shown
        assert (
            resolve(
                {original["result_ref"]: original},
                projected["detail_reads"]["content"]["arguments"]["result_ref"],
            )
            == value["content"]
        )
    else:
        assert shown["content"] == value["content"]
    assert projected["record_read"]["arguments"] == {"record_id": value["id"]}
    for field in ("content", "text", "summary"):
        ref = original["result_ref"] + "#/data/value/" + field
        leaf = receipt(
            "evidence.result",
            resolve({original["result_ref"]: original}, ref),
            input={"result_ref": ref},
        )
        assert compact(leaf) == leaf


@pytest.mark.parametrize(
    "tool,value",
    [
        (
            "research.ask",
            {
                "id": "question",
                "status": "waiting",
                "blocking": True,
                "options": [{"id": "a", "text": "Actual option"}],
            },
        ),
        (
            "workspace.requirement.save",
            {
                "id": "research",
                "version": 2,
                "requirements": [{"id": "guidance", "text": "Actual guidance", "status": "active"}],
            },
        ),
        (
            "workspace.requirement.remove",
            {"id": "research", "version": 3, "removed": {"requirements": ["guidance"]}},
        ),
    ],
)
def test_successful_question_and_guidance_receipts_keep_saved_changes(tool, value):
    original = receipt(tool, value)
    projected = compact(original)
    assert "input" not in projected
    assert projected["data"] == original["data"]
    assert "input" in original


@pytest.mark.parametrize(
    "tool",
    [
        "research.record.save",
        "research.record.read",
        "research.ask",
        "workspace.requirement.save",
        "workspace.requirement.remove",
    ],
)
def test_nested_evidence_projects_receipts_and_preserves_errors(tool):
    original = receipt(tool, record())
    nested = receipt(
        "evidence.result", original, reference="nested", input={"result_ref": "record-result"}
    )
    outer = receipt("evidence.result", nested, reference="outer", input={"result_ref": "nested"})
    saved = deepcopy(outer)
    projected = compact(outer)["data"]["value"]
    assert projected == compact(original)
    assert outer == saved
    error = {
        **original,
        "status": "error",
        "issues": [{"message": "Correct the submitted target", "path": "targets"}],
    }
    assert compact(error) == error
    assert compact(receipt("evidence.result", error))["data"]["value"] == error


@pytest.mark.parametrize(
    "tool", ["workspace.reduction.read", "literature.keyword", "literature.hybrid"]
)
def test_evidence_parent_rereads_keep_overview_and_detail_pointers_exact(tool):
    if tool == "workspace.reduction.read":
        original = receipt(
            tool,
            {
                "id": "fit",
                "method": "pca",
                "loadings": [{"variable_id": "v1", "loading": 0.8}],
                "scores": [{"language_id": "l1", "score": 2.0}],
                "estimation_members": [{"language_id": "l1"}],
            },
            input={},
        )
        expected = {
            "id": "fit",
            "method": "pca",
            "loadings": [{"variable_id": "v1", "loading": 0.8}],
            "estimation_object_count": 1,
            "application_object_count": None,
        }
        exact_pointers = ["#/data/value/scores/0"]
    else:
        hit = {"id": "passage", "text": "Original passage", "page": 2}
        context = {
            "hit": hit,
            "adjacent_blocks": [{"id": "nearby", "text": "Original adjacent passage"}],
            "relationship": "same_local_section_not_verified_semantic_link",
        }
        original = receipt(
            tool, None, input={}, data={"items": [{"hit": hit, "context": context, "score": 1.5}]}
        )
        exact_pointers = ["#/data/items/0/hit/text"]
    original_ref = original["result_ref"]
    saved = deepcopy(original)
    stored = {original_ref: original}

    def reread(reference, result_ref="reread"):
        return receipt(
            "evidence.result",
            resolve(stored, reference),
            reference=result_ref,
            input={"result_ref": reference},
        )

    root = reread(original_ref)
    stored[root["result_ref"]] = root
    root_view = compact(root, result_lookup=stored.__getitem__)["data"]["value"]
    assert root_view == compact(original)
    nested = compact(reread(root["result_ref"], "nested"), result_lookup=stored.__getitem__)
    assert nested["data"]["value"] == root_view
    nested_parent = compact(
        reread(root["result_ref"] + "#/data/value"), result_lookup=stored.__getitem__
    )
    assert nested_parent["data"]["value"] == root_view
    parent = compact(reread(original_ref + "#/data"), result_lookup=stored.__getitem__)
    assert parent["data"]["value"] == root_view["data"]
    if tool == "workspace.reduction.read":
        assert root_view["data"]["value"] == expected
        value_parent = compact(
            reread(original_ref + "#/data/value"), result_lookup=stored.__getitem__
        )
        assert value_parent["data"]["value"] == expected
        assert parent["detail_reads"] == value_parent["detail_reads"] == root_view["detail_reads"]
        for field, read in root_view["detail_reads"].items():
            detail = read["arguments"]["result_ref"]
            assert resolve(stored, detail) == original["data"]["value"][field]
            exact_pointers.append(detail.removeprefix(original_ref))
    else:
        shown = root_view["data"]["items"][0]
        assert shown["excerpt"] == (hit.get("source_text") or hit["text"])
        assert "context" not in shown
        assert resolve(stored, shown["source_ref"])["context"] == context
        exact_pointers.append(shown["source_ref"].removeprefix(original_ref) + "/context")

    exact_refs = [original_ref + pointer for pointer in exact_pointers]
    exact_refs.append(root["result_ref"] + "#/data/value" + exact_pointers[0][1:])
    for reference in exact_refs:
        located = reread(reference)
        view = compact(located, candidate_read=True, result_lookup=stored.__getitem__)
        expected_ref = reference.replace(root["result_ref"] + "#/data/value/", original_ref + "#/")
        assert view == {**located, "input": {"result_ref": expected_ref}}
    assert original == saved


def test_attached_reduction_shares_method_overview_and_keeps_exact_scores():
    fit = {
        "id": "pca",
        "components": [{"coefficients": [{"variable_id": "v1", "loading": 0.8}]}],
        "fixed_parameters": {
            "scaling": "population",
            "sign_orientation": "largest_absolute_encoded_coefficient_positive",
            "features": [{"mean": 10.0}],
        },
        "scores": [{"score": 2.0}],
        "input_interpretations": {"v1": [{"statement": "Actual adopted meaning"}]},
    }
    original = receipt(
        "workspace.reference",
        {"kind": "reduction", "request": {"calculation_id": "pca"}, "value": fit},
    )
    root = original["result_ref"]
    stored = {root: original}
    overview = compact(original)
    assert "scores" not in overview["data"]["value"]["value"]
    assert "input_interpretations" not in overview["data"]["value"]["value"]
    assert overview["method_overview"] == {
        "scaling": "population",
        "sign_orientation": "largest_absolute_encoded_coefficient_positive",
    }

    def read(ref):
        value = resolve(stored, ref)
        return compact(
            receipt("evidence.result", value, input={"result_ref": ref}),
            result_lookup=stored.__getitem__,
        )

    assert (
        read(overview["detail_reads"]["input_interpretations"]["arguments"]["result_ref"])["data"][
            "value"
        ]
        == fit["input_interpretations"]
    )
    assert read(root)["data"]["value"] == overview
    assert read(root + "#/data/value")["data"]["value"] == overview["data"]["value"]
    assert read(root + "#/data/value/value")["method_overview"] == overview["method_overview"]
    assert read(overview["detail_reads"]["scores"]["arguments"]["result_ref"])["data"] == {
        "value": fit["scores"]
    }


def test_exploration_root_evidence_uses_overview_and_exact_member_reads_stay_full():
    descriptive = {
        "basis": "common_sample",
        "common_units": 2,
        "contribution_count": 2,
        "sample_variables": [{"id": "X"}, {"id": "Y"}],
        "sample_sites": [{"language_id": "l1", "latitude": 1.0, "longitude": 2.0}],
        "common_member_keys": ["language:l1", "language:l2"],
        "pair": {
            "cells": [{"x": 1, "y": 0, "weight": 2}],
            "points": [{"language_id": "l1", "x": 1, "y": 0}],
        },
        "family_composition": [{"root": "family", "units": 2, "weight": 2}],
    }
    original = receipt(
        "exploration.read",
        {"id": "exploration", "descriptive": descriptive},
        reference="exploration-result",
    )
    wrapper = receipt(
        "evidence.result",
        original,
        reference="root-read",
        input={"result_ref": original["result_ref"]},
    )
    saved = deepcopy(wrapper)
    projected = compact(wrapper)["data"]["value"]
    assert projected == compact(original)
    shown = projected["data"]["value"]["descriptive"]
    assert "sample_sites" not in shown and "common_member_keys" not in shown
    assert "points" not in shown["pair"]
    for field in descriptive.keys() - {
        "sample_sites",
        "common_member_keys",
        "pair",
        "family_composition",
    }:
        assert shown[field] == descriptive[field]
    assert shown["pair"]["cells"] == descriptive["pair"]["cells"]
    stored = {original["result_ref"]: original}
    for pointer, detail in projected["detail_reads"].items():
        reference = detail["arguments"]["result_ref"]
        assert reference == original["result_ref"] + "#/data/value" + pointer
        full = resolve(stored, reference)
        leaf = receipt("evidence.result", full, input={"result_ref": reference})
        assert compact(leaf) == leaf
        assert detail["records"] == len(full)
        member_reference = reference + "/0"
        member = receipt(
            "evidence.result",
            resolve(stored, member_reference),
            input={"result_ref": member_reference},
        )
        assert compact(member) == member
    assert wrapper == saved


def test_exploration_overview_keeps_counts_and_retrievable_unexpanded_population():
    original = receipt(
        "exploration.read",
        {
            "total": 1001,
            "offset": 100,
            "limit": 50,
            "has_more": True,
            "observations": [{"object_key": "language:L", "raw_value": 1}],
            "topology": {"language_count": 1001, "roots": [{"name": "Family", "glottocode": "f"}]},
            "variables": [
                {
                    "variable_id": "X",
                    "coverage": {"units": 1001, "unobserved_units": 4},
                    "measurement": {
                        "id": "X",
                        "name": "Original measurement",
                        "definition": "Original definition",
                        "value_domain": {
                            "categories": [{"code": "1", "description": "Original code"}]
                        },
                    },
                }
            ],
            "descriptive": {
                "basis": "language_equal",
                "common_units": 997,
                "missing_patterns": [{"missing": ["X"], "units": 4}],
                "family_composition": [{"root": "f", "units": 997}],
                "grouped_coverage": [
                    {
                        "dimension": "family",
                        "unit": "language",
                        "rows": [
                            {
                                "key": "f",
                                "candidate_count": 1001,
                                "common_count": 997,
                                "cells": [{"variable_id": "X", "unavailable_count": 4}],
                            },
                            {"key": None, "candidate_count": 2, "common_count": 1, "cells": []},
                            {"key": "g", "candidate_count": 3, "common_count": 0, "cells": []},
                        ],
                    }
                ],
            },
        },
    )
    saved = deepcopy(original)
    projected = compact(original)
    view = projected["data"]["value"]
    assert [view[k] for k in ("total", "offset", "limit", "has_more")] == [1001, 100, 50, True]
    assert "observations" not in view and "roots" not in view["topology"]
    assert view["variables"][0]["coverage"]["unobserved_units"] == 4
    definition = view["variables"][0]["measurement"]
    assert "definition" not in definition
    assert definition["value_domain"]["categories"] == [
        {"code": "1", "description": "Original code"}
    ]
    refs = {original["result_ref"]: original}
    assert (
        resolve(refs, view["variables"][0]["measurement_read"]["arguments"]["result_ref"])
        == original["data"]["value"]["variables"][0]["measurement"]
    )
    for pointer, read in projected["detail_reads"].items():
        reference = read["arguments"]["result_ref"]
        assert reference.endswith(pointer)
        full = resolve(refs, reference)
        assert (
            compact(receipt("evidence.result", full, input={"result_ref": reference}))["data"][
                "value"
            ]
            == full
        )
    group = view["descriptive"]["grouped_coverage"][0]
    assert group["groups"] == 3 and "rows" not in group
    assert group["named_groups_with_common_units"] == 1
    assert group["unassigned_common_units"] == 1
    assert (
        view["descriptive"]["missing_patterns"]
        == saved["data"]["value"]["descriptive"]["missing_patterns"]
    )
    assert original == saved
