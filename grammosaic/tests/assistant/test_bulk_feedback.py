import json

import pytest

from grammosaic.assistant.tools.handlers.code import CodeExecute
from grammosaic.assistant.workflows.tool_feedback import compact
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


def test_small_diagnostic_page_keeps_every_identity_but_not_observation_payloads():
    rows = [
        {
            "site_index": 700 + i, "label": f"Same language → Society {i}",
            "language_key": "key", "language_object_level": "dialect",
            "society_key": str(i), "usable": False, "unavailable": ["b"],
            "original": {"text": "long source note" * 2000},
        } for i in range(12)
    ]
    original = receipt("exploration.diagnose", {
        "sample_ref": "sample:a", "rows": rows, "view": "records", "offset": 100, "total": 112,
    })
    directory = compact(original)["data"]["value"]["rows"]
    assert_bounded(directory)
    assert "preview" not in directory and directory["offset"] == 100
    assert "count entries" in directory["reading_note"]
    table = directory["page_identities"]
    assert "original" not in table["columns"]
    assert [dict(zip(table["columns"], r, strict=True)) for r in table["rows"]] == [
        {k: v for k, v in row.items() if k != "original"} for row in rows
    ]
    assert code_selection(directory, {original["result_ref"]: original}) == rows
    _, read = select(original, "/data/value/rows")
    assert read["data"]["value"]["page_identities"] == table
    _, last = select(original, "/data/value/rows/11/site_index")
    assert last["data"]["value"] == 711
    rows[-1]["label"] = "x" * 20000
    assert "page_identities" not in compact(original)["data"]["value"]["rows"]


def test_small_pairing_page_separates_assignment_from_joint_support_in_both_readings():
    rows = []
    for i in range(12):
        keys = [f"s{i}"]
        side = {"society_keys": keys, "joint_society_keys": keys if i else []}
        rows.append({
            "language_key": f"l{i}", "language_name": "Name", "language_object_level": "dialect",
            "selected": side, "baseline": side,
        })
    original = receipt("exploration.pairing", {"view": "languages", "rows": rows, "offset": 0})
    page = compact(original)["data"]["value"]["rows"]["page_identities"]
    assert page["rows"][0] == ["l0", "Name", "dialect", ["s0"], []]
    assert not any(c.startswith("baseline.") for c in page["columns"])
    rows[-1]["selected"] = {"society_keys": [], "joint_society_keys": []}
    _, read = select(original, "/data/value/rows")
    table = read["data"]["value"]["page_identities"]
    last = dict(zip(table["columns"], table["rows"][-1], strict=True))
    assert last["baseline.joint_society_keys"] == ["s11"]
    assert last["selected.society_keys"] == []


def test_diagnostic_preview_and_reopening_distinguish_observations_from_rows():
    from grammosaic.assistant.workflows.object_facts import diagnosis_locator
    from grammosaic.research.cited_objects import cited_objects

    rows = [
        {"group": [str(i)], "base_units": 15, "units": 15, "observed": 1,
         "observed_rows": 15, "variation": "single_observation"}
        for i in range(8)
    ]
    rows.insert(1, {"group": ["none"], "base_units": 7, "units": 0, "observed": 0,
                    "observed_rows": 0, "variation": "unknown"})
    audit = {"base": "joint", "by": ["language_key"], "outcome": "grambank:GB043"}
    value = {
        "sample_ref": "sample:diagnosis", "audit": audit, "view": "groups", "rows": rows,
        "group_count": 8, "base_group_count": 9, "group_sources": {"language_key": "source"},
        "outcome": {"observed_rows": 120, "observed": 8},
    }
    original = receipt("exploration.diagnose", value)
    view = compact(original)["data"]["value"]
    assert_bounded(view)
    assert len(view["rows"]["preview"]) >= 2
    for expected, preview in zip(rows, view["rows"]["preview"], strict=False):
        assert all(preview[k] == v for k, v in expected.items())
    location = diagnosis_locator(view)
    assert location["records"]["arguments"]["audit"] == audit
    assert "rows" not in location
    for key in ("base_group_count", "group_count", "group_sources", "outcome"):
        assert location[key] == value[key]
        target, = cited_objects(original, f"/data/value/{key}")
        assert target.kind == "common_sample"
        assert target.sample_reading.audit.by == ["language_key"]
    row, = cited_objects(original, "/data/value/rows/1")
    assert row.kind == "observation"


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
            resolved = resolve({original["result_ref"]: original}, ref)
            assert resolved == shown["items"] == value["items"]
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


@pytest.mark.parametrize("field", ["works", "matches", "observations"])
def test_source_evidence_and_its_rereads_do_not_inline_large_pages(field):
    rows = [{"key": str(i), "raw_code": str(i), "text": "long" * 500} for i in range(80)]
    evidence = {"offset": 17, field: rows}
    original = receipt("exploration.sample", {"observation_evidence": evidence})
    prefix = "/data/value/observation_evidence"
    directory = compact(original)["data"]["value"]["observation_evidence"][field]
    assert_bounded(directory)
    assert directory["offset"] == (0 if field == "works" else 17)
    assert code_selection(directory, {original["result_ref"]: original}) == rows
    assert select(original, prefix)[1]["data"]["value"][field] == directory
    assert select(original, prefix + "/" + field)[1]["data"]["value"] == directory
    assert select(original, prefix + "/" + field + "/71")[1]["data"]["value"] == rows[71]


def test_citations_are_visible_on_small_reads_and_addressable_for_large_pages():
    book = {"key": "K", "title": "A grammar", "status": "bibliographic_record"}
    value = {"kind": "object_features", "items": [], "offset": 4, "works": [book]}
    original = receipt("data.connections", value)
    assert compact(original)["data"]["value"]["works"] == [book]
    value["works"] = [dict(book, key=str(i), title="long" * 300) for i in range(100)]
    directory = compact(original)["data"]["value"]["works"]
    assert_bounded(directory)
    assert directory["offset"] == 0
    assert select(original, "/data/value/works")[1]["data"]["value"] == directory
    assert select(original, "/data/value/works/13")[1]["data"]["value"] == value["works"][13]


@pytest.mark.parametrize("measures", [1, 8])
def test_one_measure_can_hold_many_original_records(measures):
    observations = [
        {"observation_id": f"ob-{i}", "raw_record": {"comment": str(i) * 2000}}
        for i in range(46)
    ]
    items = [{"measurement_id": str(i), "observations": observations} for i in range(measures)]
    original = receipt("data.connections", {"kind": "object_features", "items": items})
    visible = compact(original)["data"]["value"]
    assert_bounded(visible)
    location = "/data/value/items/0"
    directory = select(original, location + "/observations")[1]["data"]["value"]
    assert directory["count"] == 46
    assert directory == select(original, location)[1]["data"]["value"]["observations"]
    if measures == 1:
        assert directory == visible["items"][0]["observations"]
        page = select(original, "/data/value/items")[1]["data"]["value"]
        assert directory == page[0]["observations"]
    assert code_selection(directory, {original["result_ref"]: original}) == observations
    assert select(original, location + "/observations/45")[1]["data"]["value"] == observations[45]


def test_cell_notes_keep_complete_pages_edition_and_exact_indices():
    table = {
        "sample_ref": "frozen",
        "sample_reading": {"axes": ["b", "a"], "weighting": "members", "cell": ["0", "1"]},
        "selected_cell": {"members": 4},
    }
    action = compact(receipt("exploration.sample", table))["observations_read"]
    assert action["arguments"] == dict(
        sample_ref="frozen", column_ids=["b", "a"], weighting="members",
        cell=["0", "1"], view="observations", limit=8,
    )
    works = [dict(source="book", version=str(i), key="K") for i in range(2)]
    rows = [
        dict(
            column_id="a", object_key="obj", observation_id=str(i),
            raw_code="0", source_works=["K"],
            source={"source": "book", "version": str(i % 2)},
            source_notes={"source_comment": "Title"},
        ) for i in range(8)
    ]
    rows[1]["source_notes"]["comment"] = "long" * 2000
    rows[7]["source_notes"]["comment"] = "conflicting code"
    evidence = dict(scope="selected_cell", observations=rows, works=works, offset=12)
    original = receipt("exploration.sample", {"observation_evidence": evidence})
    view = compact(original)["data"]["value"]["observation_evidence"]["observations"]
    notes = view["coding_notes"]
    assert notes["rows"] == [[7, "a", "obj", "7", "0", [1], "conflicting code"]]
    assert notes["omitted_indices"] == [1]
    assert notes["shared_on_page"] == [[0, [0, 2, 4, 6]], [1, [1, 3, 5, 7]]]
    assert not notes["shared_preview_limited"]
    assert_bounded(view)
    assert code_selection(view, {original["result_ref"]: original}) == rows
    path = "/data/value/observation_evidence/observations"
    assert select(original, path)[1]["data"]["value"] == view
    assert select(original, path + "/1/source_notes/comment")[0]["data"]["value"] == "long" * 2000
    oversized = dict(rows[1], source_notes={"comment": "long" * 5000})
    one = receipt(
        "exploration.sample",
        {"observation_evidence": dict(evidence, observations=[oversized])},
    )
    view = compact(one)["data"]["value"]["observation_evidence"]["observations"]
    assert view["coding_notes"]["omitted_indices"] == [0]
    assert code_selection(view, {one["result_ref"]: one}) == [oversized]
