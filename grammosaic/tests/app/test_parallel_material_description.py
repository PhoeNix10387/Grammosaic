"""Saved uses of one source remain separate descriptive columns over original records."""
# ruff: noqa: F401,F811

from copy import deepcopy

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.parallel_materials import (  # noqa: F401
    adopt,
    duplicate,
    ok,
    read,
    scope,
    unknown_present,
)
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, create, op


def test_parallel_meanings_keep_two_columns_and_exact_frozen_reading(journey):
    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    retained = deepcopy(other)
    for m, name in [(original, "Original Y"), (other, "Uncertain Y")]:
        ok(f.a.patch(f.root + "/materials/" + m["id"], json=op(name=name)))
    unknown_present(f, other)
    result = read(f, [original, other])
    assert [v["variable_id"] for v in result["variables"]] == ["grambank:Y1"] * 2
    assert [v["column_id"] for v in result["variables"]] == [original["id"], other["id"]]
    assert [v["column_name"] for v in result["variables"]] == ["Original Y", "Uncertain Y"]
    for v, m in zip(result["variables"], [original, other], strict=True):
        assert v["scope"] == m["scope"]
        assert v["adoption"]["id"] == m["id"]
    distributions = result["descriptive"]["variables"]
    assert [d["valid_units"] for d in distributions] == [4, 2]
    assert distributions[1]["exclusion_reasons"] == {"unknown": 2}
    assert result["descriptive"]["common_units"] == 2
    pair = result["descriptive"]["pair"]
    assert pair["variables"] == ["grambank:Y1"] * 2
    assert pair["column_ids"] == [original["id"], other["id"]]
    assert all(set(p["values"]) == set(pair["column_ids"]) for p in pair["points"])
    assert {r["variable_id"] for r in result["observations"]} == {"grambank:Y1"}
    assert {r["column_id"] for r in result["observations"]} == set(pair["column_ids"])
    frozen = read(f, [retained], input_materials=[retained])
    assert frozen["descriptive"]["variables"][0]["valid_units"] == 4
    assert read(f, [other])["descriptive"]["variables"][0]["valid_units"] == 2
    tools = ResearchTools(f.service.research, f.config)
    response = tools.call(
        tools.begin(f.owner, f.research["id"]),
        "exploration.read",
        {"query": {"variables": pair["column_ids"]}},
    )
    assert response.status == "ok", response
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.workflows.tool_feedback import compact, evidence_reading

    receipt = response.model_dump(mode="json")
    projected = compact(receipt)
    assert "observations" not in projected["data"]["value"]
    assert [v["column_id"] for v in projected["data"]["value"]["variables"]] == pair["column_ids"]
    directory = evidence_reading(receipt, {})
    assert directory["saved_scope"]["sample_column_ids"] == pair["column_ids"]
    assert [c["availability"]["valid_units"] for c in directory["saved_columns"]] == [4, 2]
    assert directory["saved_columns"][1]["availability"]["exclusion_reasons"] == {"unknown": 2}
    for column in directory["saved_columns"]:
        detail = resolve(
            {receipt["result_ref"]: receipt}, column["column_read"]["arguments"]["result_ref"]
        )
        assert detail["adoption"] == column["adoption"]
        assert detail["column_id"] == column["column_id"]
        assert detail["adopted_interpretations"]
    agent = response.data["value"]["descriptive"]
    assert {k: v for k, v in agent.items() if k != "grouped_coverage"} == {
        k: v for k, v in result["descriptive"].items() if k != "grouped_coverage"
    }
    expected_coverage = deepcopy(result["descriptive"]["grouped_coverage"])
    for dimension in expected_coverage:
        for row in dimension["rows"]:
            row.pop("candidate_site_indices", None)
            for cell in row["cells"]:
                for key in list(cell):
                    if key.endswith("_site_indices"):
                        cell.pop(key)
    assert agent["grouped_coverage"] == expected_coverage
    assert (
        f.b.post(f.root + "/exploration/read", json={"variables": pair["column_ids"]}).status_code
        == 404
    )
    another = create(f.a)
    assert f.a.post(
        f"/api/researches/{another['id']}/exploration/read", json={"variables": pair["column_ids"]}
    ).status_code in {400, 404, 422}


def test_parallel_scopes_use_union_candidates_and_intersection_common_sample(journey):
    f = journey
    original = adopt(f, "dplace:X1")
    other = duplicate(f, original)
    original = scope(f, original, {"kind": "society"})
    other = scope(f, other, {"kind": "society", "society_areas": []})
    result = read(f, [original, other])
    desc = result["descriptive"]
    assert desc["candidate_units"] == 5
    assert desc["common_units"] == 0
    assert desc["sample_column_ids"] == [original["id"], other["id"]]
    assert desc["sample_variables"] == ["dplace:X1", "dplace:X1"]
    assert [d["valid_units"] for d in desc["variables"]] == [4, 0]
    rows = {(r["column_id"], r["object_id"]): r for r in result["observations"]}
    assert not rows[(original["id"], "s2")]["unit_usable"]
    assert rows[(original["id"], "s2")]["status"] != "outside_material_scope"
    assert not any(r["column_id"] == other["id"] for r in result["observations"])
    assert all(
        site["reasons"][other["id"]] == "outside_material_scope" for site in desc["sample_sites"]
    )
    assert rows[(original["id"], "s4")]["status"] == "usable"
    assert all(r["object_id"] != "s6" for r in result["observations"])
    assert desc["pair"]["points"] == []


def test_duplicate_readings_preserve_mixed_sample_weights(journey):
    f = journey
    y = adopt(f, "grambank:Y1")
    x = adopt(f, "dplace:X1")
    other = duplicate(f, x)
    baseline = read(f, [y, x])["descriptive"]
    result = read(f, [y, x, other])
    desc = result["descriptive"]
    assert len(result["variables"]) == 3
    for field in [
        "candidate_units",
        "common_units",
        "language_count",
        "society_count",
        "contribution_count",
        "total_weight",
        "common_member_keys",
    ]:
        assert desc[field] == baseline[field], field
    assert desc["total_weight"] == 4
    assert desc["sample_column_ids"] == [y["id"], x["id"], other["id"]]
    repeated = read(f, [x, other])
    assert len(repeated["variables"]) == 2
    assert repeated["descriptive"]["total_weight"] == 4


def test_overlapping_language_scopes_keep_their_own_originals(journey):
    f = journey
    a = adopt(f, "grambank:Y1")
    b = duplicate(f, a)
    a = scope(f, a, {"kind": "language", "family_roots": ["lang0001", "lang0002"]})
    b = scope(f, b, {"kind": "language", "family_roots": ["lang0002", "lang0003"]})
    result = read(f, [a, b])
    desc = result["descriptive"]
    assert desc["candidate_units"] == 3
    assert desc["common_units"] == 1
    assert [d["valid_units"] for d in desc["variables"]] == [2, 2]
    assert result["topology"]["language_count"] == 3
    assert {r["object_id"] for r in result["observations"] if r["column_id"] == a["id"]} == {
        "l1",
        "l2",
    }
    assert {r["object_id"] for r in result["observations"] if r["column_id"] == b["id"]} == {
        "l2",
        "l3",
    }
    assert len(desc["pair"]["points"]) == 1
    assert desc["pair"]["points"][0]["values"] == {a["id"]: "Y1-0", b["id"]: "Y1-0"}


def test_hidden_sample_reading_keeps_its_binding_and_full_counts_when_paginated(journey):
    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    unknown_present(f, other)
    result = read(f, [original], sample_variables=[original["id"], other["id"]], offset=1, limit=1)
    assert result["total"] == 4
    assert len(result["observations"]) == 1
    assert result["observations"][0]["column_id"] == original["id"]
    assert {v["column_id"] for v in result["variables"]} == {original["id"], other["id"]}
    summary = result["descriptive"]
    assert [v["column_id"] for v in summary["variables"]] == [original["id"]]
    assert summary["variables"][0]["valid_units"] == 4
    assert summary["candidate_units"] == 4
    assert summary["common_units"] == 2
    assert summary["sample_column_ids"] == [original["id"], other["id"]]


def test_discussion_retains_selected_parallel_column_after_material_edit(journey):
    from grammosaic.app.research.discussion_contracts import ExplorationReference
    from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
    from grammosaic.research.objects import ResearchExplorationQuery

    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    other = scope(f, other, {"kind": "language", "family_roots": ["lang0001", "lang0002"]})
    unknown_present(f, other)
    query = {"variables": [original["id"], other["id"]]}
    data = read(f, [original, other])
    chosen = next(r["object_key"] for r in data["observations"] if r["object_id"] == "l2")
    request = ExplorationReference(
        query=query,
        object_keys=[chosen],
        reading={"view": "distribution", "column_id": other["id"], "variable_id": "grambank:Y1"},
    )
    frozen = freeze_reference(f.service.research, f.owner, f.research["id"], request)
    assert frozen["request"]["reading"]["column_id"] == other["id"]
    assert len(frozen["column_bindings"]) == 2
    assert frozen["value"]["column_ids"] == query["variables"]
    assert {r["column_id"] for r in frozen["members"]["observations"]} == set(query["variables"])
    with f.service.research.database.session() as session:
        record = f.service.research.owned(session, f.owner, f.research["id"])
        register_discussion_references(record, [frozen])
        session.commit()
    scope(f, other, {"kind": "language", "family_roots": []})
    retained = f.service.research.read_exploration(
        f.owner,
        f.research["id"],
        ResearchExplorationQuery.model_validate(frozen["read_query"]),
    ).model_dump(mode="json")
    column = frozen["column_bindings"][other["id"]]
    assert next(v for v in retained["variables"] if v["column_id"] == column)["scope"][
        "family_roots"
    ] == ["lang0001", "lang0002"]
    assert (
        next(v for v in retained["descriptive"]["variables"] if v["column_id"] == column)[
            "valid_units"
        ]
        == 1
    )


def test_coverage_selection_requires_specific_column_for_parallel_readings(journey):
    from grammosaic.app.research.discussion_contracts import ExplorationReference
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.errors import ConflictError

    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    unknown_present(f, other)
    query = {"variables": [original["id"], other["id"]]}
    selection = dict(
        dimension="family", group_key="fami0001", variable_id="grambank:Y1", status="usable"
    )
    request = ExplorationReference(query=query, coverage={**selection, "column_id": other["id"]})
    frozen = freeze_reference(f.service.research, f.owner, f.research["id"], request)
    assert frozen["members"]["coverage"]["count"] == 2
    assert frozen["members"]["coverage"]["selection"]["column_id"] == other["id"]
    with pytest.raises(ConflictError, match="具体材料列"):
        freeze_reference(
            f.service.research,
            f.owner,
            f.research["id"],
            ExplorationReference(query=query, coverage=selection),
        )


def test_discussion_keeps_separate_columns_with_identical_content(journey):
    from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
    from grammosaic.research.objects import ExplorationReference, ResearchExplorationQuery

    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    snapshot = freeze_reference(
        f.service.research,
        f.owner,
        f.research["id"],
        ExplorationReference(query={"variables": [original["id"], other["id"]]}),
    )
    assert len(set(snapshot["read_query"]["variables"])) == 2
    assert len(snapshot["materials"]) == 2
    with f.service.research.database.session() as session:
        record = f.service.research.owned(session, f.owner, f.research["id"])
        register_discussion_references(record, [snapshot])
        session.commit()
    value = f.service.research.read_exploration(
        f.owner,
        f.research["id"],
        ResearchExplorationQuery.model_validate(snapshot["read_query"]),
    )
    assert len(value.variables) == 2
    assert value.descriptive.common_units == 4
    assert value.descriptive.candidate_units == 4
