import json

import pytest

from grammosaic.assistant.tools.handlers.code import CodeExecute
from grammosaic.assistant.workflows.tool_feedback import compact, review_feedback
from grammosaic.research.evidence_readings import resolve


def receipt(tool, value, reference="result:original", **arguments):
    return {
        "tool": tool,
        "input": arguments,
        "result_ref": reference,
        "status": "ok",
        "data": {"value": value},
    }


def assert_bounded(value):
    assert len(json.dumps(value, ensure_ascii=False).encode()) < 16_384


def select(original, pointer, *, results=None):
    if results is None:
        results = {original["result_ref"]: original}
    reference = original["result_ref"] + ("#" + pointer if pointer else "")
    raw = receipt(
        "evidence.result", resolve(results, reference), "result:read", result_ref=reference
    )
    return raw, compact(raw, result_lookup=results.__getitem__)


def code_selection(directory, results):
    refs = directory["complete_page_for_code"]["arguments"]["input_refs"]
    args = CodeExecute.model_validate(
        {"title": "Read the saved page", "code": "pass", "language": "python", "input_refs": refs}
    )
    return resolve(results, args.input_refs[0].reference)


def test_formation_page_returns_addressable_rows_and_preserves_the_stage_denominator():
    rows = [
        {"language_key": f"L{i}", "exclusions": [{"column_id": "A", "reason": "no_observation"}]}
        for i in range(10)
    ]
    stages = {"stages": [{"stage": "candidate_pairs", "count": 180}]}
    original = receipt(
        "exploration.sample", {"formation_rows": rows, "formation": stages, "offset": 20}
    )
    view = compact(original)["data"]["value"]
    assert view["formation"] == stages
    directory = view["formation_rows"]
    assert directory["count"] == 10 and directory["offset"] == 20
    assert code_selection(directory, {original["result_ref"]: original}) == rows
    _, read = select(original, "/data/value/formation_rows/7")
    assert read["data"]["value"] == rows[7]


def test_bulk_connections_keep_saved_matching_rule_examples_and_code_rows():
    rows = [
        {
            "society_object_id": f"society:{i}",
            "language_object_id": f"language:{i}",
            "state": "matched",
            "source_attributes": {"a/b~c": "学" * (10000 if i == 999 else 10)},
        }
        for i in range(1000)
    ]
    summary = {
        "states": {"matched": 1400, "unmatched": 10},
        "selection_rule": {"id": "qualification-first", "seed": 0},
        "decision_example": {"name": "Name of saved society", "qualification": "exact"},
    }
    original = receipt(
        "data.connections",
        {
            "kind": "matching",
            "summary": summary,
            "items": rows,
            "offset": 200,
            "total": 1410,
            "limit": 1000,
            "next_offset": 1200,
        },
        kind="matching",
        offset=200,
        limit=1000,
    )
    view = compact(original)
    assert_bounded(view)
    page = view["data"]["value"]
    assert page["summary"] == summary
    assert page["total"] == 1410 and page["next_offset"] == 1200
    directory = page["items"]
    assert directory["count"] == 1000
    assert directory["offset"] + directory["preview"][0]["index"] == 200
    assert len(directory["preview"]) < len(rows)
    assert code_selection(directory, {original["result_ref"]: original}) == rows

    for pointer in ("", "/data", "/data/value", "/data/value/items"):
        raw, read = select(original, pointer)
        assert_bounded(read)
        assert raw["data"]["value"] != read["data"]["value"]

    for pointer, expected in (
        ("/data/value/items/999", rows[-1]),
        ("/data/value/items/999/source_attributes/a~1b~0c", "学" * 10000),
    ):
        _, read = select(original, pointer)
        assert read["data"]["value"] == expected

    first, _ = select(original, "/data/value/items")
    review = review_feedback(first, result_lookup={original["result_ref"]: original}.__getitem__)
    assert review["data"]["value"]["count"] == 1000
    assert_bounded(review)
    results = {original["result_ref"]: original, first["result_ref"]: first}
    _, repeated = select(first, "", results=results)
    assert repeated["data"]["value"]["count"] == 1000
    assert_bounded(repeated)
    assert original["data"]["value"]["items"] == rows


def test_small_connection_reads_preserve_source_details():
    for value in (
        {"kind": "coverage", "summary": {"matched_sample": {"language_count": 402}}},
        {
            "kind": "objects",
            "items": [{"name": "Named language", "geography": {"lat": 4, "long": -6}}],
        },
        {
            "kind": "object_features",
            "items": [
                {
                    "measurement_id": "grambank:GB051",
                    "observations": [
                        {
                            "value": 1,
                            "physical_state": "observed",
                            "raw_record": {"code_id": "GB051-1"},
                        },
                    ],
                }
            ],
        },
    ):
        original = receipt("data.connections", value)
        shown = compact(original)["data"]["value"]
        if "items" in value:
            ref = shown["items_ref"]
            assert ref == original["result_ref"] + "#/data/value/items"
            assert resolve({original["result_ref"]: original}, ref) == shown["items"] == value["items"]
            assert "items_ref" not in value
        else:
            assert shown == value


@pytest.mark.parametrize("kind,field", [("classification", "nodes"), ("phylogeny", "edges")])
def test_connections_keep_large_subtrees_browsable(kind, field):
    rows = [{"source": f"language:{i}", "target": "root"} for i in range(1000)]
    original = receipt("data.connections", {"kind": kind, "value": {field: rows}})
    assert_bounded(compact(original))
    _, read = select(original, f"/data/value/value/{field}")
    directory = read["data"]["value"]
    assert directory["count"] == 1000
    _, row = select(original, f"/data/value/value/{field}/900")
    assert row["data"]["value"] == rows[900]
