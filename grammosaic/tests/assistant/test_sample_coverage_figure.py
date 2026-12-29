from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.object_facts import common_sample_locator
from grammosaic.assistant.workflows.sample_coverage import CoverageChoice, coverage_figure
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok


def test_coverage_reopens_the_same_members_and_the_same_pairing_decisions(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["grambank:GB043", "dplace:EA076"])
    ids = [material["id"] for material in materials.values()]
    receipts = {}

    def read(key, **options):
        value = service.read_exploration(owner, study, {"variables": ids, **options}).model_dump(
            mode="json"
        )
        receipts[key] = dict(
            research_id=study, tool="exploration.read", status="ok", data={"value": value}
        )
        return value["descriptive"]

    full = read("full")
    sites = [site for site in full["sample_sites"] if site["common_usable"]]
    for i, site in enumerate(sites[:2]):
        saved = ok(
            client.post(
                root + "/member-lists",
                json={
                    "title": f"名单 {i}",
                    "source": {
                        "kind": "exploration",
                        "query": {"variables": ids},
                        "object_keys": [site["society_key"]],
                        "common_sample_ref": full["sample_ref"],
                    },
                },
            )
        )
        single = read(f"list{i}", member_list_ref=saved["summary"]["ref"])
        assert single["common_units"] == 1

    alt = ok(
        client.post(
            root + "/samples/pairing/compare",
            json={
                "sample_ref": full["sample_ref"],
                "changes": [
                    {
                        "society_key": sites[0]["society_key"],
                        "language_key": None,
                        "basis": "此处暂不采用原对应关系",
                    }
                ],
            },
        )
    )
    pairing = dict(sample_ref=full["sample_ref"], scenario_ref=alt["scenario_ref"])
    changed = read("changed", pairing_from=pairing)
    assert changed["common_units"] == full["common_units"] - 1
    read("page", offset=1, pairing_from=pairing)
    choice = CoverageChoice(result_refs=list(receipts), recommended_ref="page", caption="比较")
    figure = coverage_figure(choice, receipts.get, study)
    assert [r.result_ref for r in figure.rows] == ["full", "list0", "list1", "changed"]
    assert figure.recommended_ref == "changed"
    assert [r.member_list_title for r in figure.rows] == [None, "名单 0", "名单 1", None]
    for row in figure.rows:
        value = receipts[row.result_ref]["data"]["value"]
        original = value["descriptive"]
        locator = common_sample_locator("exploration.read", value)
        if row.member_list_title:
            assert locator["selection"]["member_list_ref"] == row.query.member_list_ref
        if row.result_ref == "changed":
            assert locator["matching"]["selection"] == "frozen"
            assert locator["matching"]["reused_from"] == pairing
        reopened = service.read_exploration(owner, study, row.query).descriptive
        assert reopened.sample_ref == original["sample_ref"]
        assert reopened.common_member_keys == original["common_member_keys"]


def test_coverage_keeps_units_scopes_and_recommendation_when_a_page_is_read_twice():
    columns = [
        dict(
            column_id=id_,
            variable_id=measure,
            column_name=name,
            included_codes=None,
            scope={"kind": side},
            adoption={"id": id_, "digest": "a" * 64},
            source_measurement={"id": measure, "sha256": "b" * 64},
        )
        for id_, measure, name, side in [
            ("m1", "lang:y", "Outcome", "language"),
            ("m2", "dplace:x", "Predictor", "society"),
        ]
    ]
    value = {
        "variables": columns,
        "read_assets_id": "release",
        "query": {"society_collection_id": "collection", "matching_language_source": "wals"},
        "descriptive": {
            "basis": "language_equal_paired",
            "sample_ref": "sample:a",
            "matching": {"society_collection_id": "collection", "language_source": "wals"},
            "sample_variables": ["lang:y", "dplace:x"],
            "sample_column_ids": ["m1", "m2"],
            "language_count": 2,
            "society_count": 3,
            "contribution_count": 4,
            "candidate_units": 37,
            "pair_coverage": {"pairs": 6},
        },
    }
    reads = {
        r: {
            "research_id": "study",
            "tool": "exploration.read",
            "status": "ok",
            "data": {"value": deepcopy(value)},
        }
        for r in ["a", "b", "c"]
    }
    reads["c"]["data"]["value"]["variables"][0]["scope"]["family_roots"] = ["subset"]
    reads["c"]["data"]["value"]["descriptive"]["sample_ref"] = "sample:c"
    reads["c"]["data"]["value"]["descriptive"]["pair_coverage"]["pairs"] = 5
    choice = CoverageChoice(
        result_refs=["a", "b", "c"], recommended_ref="b", caption="Read these together."
    )
    figure = coverage_figure(choice, reads.get, "study")
    assert figure.recommended_ref == "a"
    assert [r.result_ref for r in figure.rows] == ["a", "c"]
    assert [r.actual_pairs for r in figure.rows] == [6, 5]
    assert (figure.rows[0].languages, figure.rows[0].societies, figure.rows[0].contributions) == (
        2,
        3,
        4,
    )
    assert figure.rows[1].query.input_materials[0].scope.family_roots == ["subset"]
    with pytest.raises(ValueError):
        coverage_figure(choice, reads.get, "another study")
