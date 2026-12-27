"""Identical membership, different questions. The numbers are independently derivable."""

import json
from fractions import Fraction
from math import fsum

import pytest

from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def test_language_shares_restriction_and_scripts_use_the_same_unsimplified_rows(
    foundation_app, tmp_path
):
    client, service = foundation_app
    source = ["grambank:GB043", "dplace:EA076"]
    study, root, owner, materials = setup_study(client, service, source)
    x, g = [materials[k]["id"] for k in source]
    target = {
        "outcome_id": x,
        "category": "GB043-1",
        "contrast": {"column": g, "reference": "EA076-7", "comparison": "EA076-1"},
    }
    design = client.post(
        root + "/samples/form",
        json={
            "mode": "freeze",
            "uses": [{"label": "两组的双数标记", "material_ids": [x, g], **target}],
        },
    )
    design.raise_for_status()
    ref = design.json()["joint"]["sample_ref"]

    def read(weighting="equal_language", *, exact=False, **estimate):
        reply = client.post(
            root + "/samples/read",
            json={
                "view": "members",
                "sample_ref": ref,
                "exact_only": exact,
                "limit": 1000,
                "weighting": weighting,
                "estimate": {**target, **estimate},
            },
        )
        assert reply.is_success, reply.text[:300]
        return reply.json()

    for weighting, n, d, m, den, delta, shares in [
        ("members", 29, 85, 18, 244, 0.26740597878495664, [1]),
        (
            "equal_language",
            Fraction(53, 12),
            Fraction(2743, 60),
            Fraction(185, 12),
            Fraction(3418, 15),
            0.02895302730264835,
            [12],
        ),
        ("equal_language_within_group", 5, 48, 17, 235, 0.03182624113475177, [1, 11]),
    ]:
        result = read(weighting)
        estimate = result["estimate"]
        assert (result["count"], result["language_count"]) == (530, 447)
        assert estimate["estimate"] == pytest.approx(delta, abs=1e-14)
        assert estimate["allocation_rows"] == 530 and estimate["other_group"] == 201
        assert estimate["shared_languages"] == estimate["shared_observations"] == 4
        assert estimate["selected_rows"] == estimate["compared_rows"] == 329
        reference, comparison = estimate["groups"]
        assert (reference["rows"], comparison["rows"]) == (244, 85)
        assert [r["weighted_numerator"] for r in estimate["groups"]] == pytest.approx([m, n])
        assert [r["weight_denominator"] for r in estimate["groups"]] == pytest.approx([den, d])
        shoshoni = read(weighting, search="shoshoni")
        assert shoshoni["estimate"]["selected_rows"] == 12
        expected = {
            "members": ("1", "11"),
            "equal_language": ("1/12", "11/12"),
            "equal_language_within_group": ("1", "1"),
        }
        assert shoshoni["estimate"]["selected_language"] == {
            "name": "Shoshoni",
            "reference": expected[weighting][0],
            "comparison": expected[weighting][1],
        }
        assert shoshoni["estimate"]["estimate"] == estimate["estimate"]
        assert sorted({r["share_denominator"] for r in shoshoni["members"]}) == shares
        assert sum(r["side"] == "comparison" for r in shoshoni["members"]) == 11
        if weighting == "equal_language":
            assert fsum(
                r["weight"] for r in shoshoni["members"] if r["side"] == "comparison"
            ) == pytest.approx(11 / 12)
        actual = read(weighting, part="comparison_event")
        assert len(actual["members"]) == 29
        assert all(r["event"] and r["side"] == "comparison" for r in actual["members"])
        assert fsum(r["weight"] for r in actual["members"]) == pytest.approx(n)
        item = CommonSampleInput(
            kind="common_sample", name="frozen.json", sample_ref=ref, **actual["sample_reading"]
        )
        folder = tmp_path / weighting
        (mounted,) = resolve_files(service, owner, study, [item], folder)
        table = json.loads((folder / item.name).read_text())
        assert len(table["members"]) == 530
        assert table["estimate"] == actual["estimate"] == mounted.provenance["estimate"]
        assert [table["members"][idx] for idx in table["selection_parent_indices"]] == actual[
            "members"
        ]
        again = client.post(
            root + "/references/read",
            json={
                "kind": "common_sample",
                "sample_ref": ref,
                "sample_reading": actual["sample_reading"],
            },
        )
        assert again.is_success, again.text[:160]
        assert again.json()["value"]["estimate"] == actual["estimate"]

    exact = read(exact=True, part="reweighted")
    retained = read(exact=True, retain_parent_weights=True)
    assert (exact["count"], exact["language_count"]) == (409, 397)
    assert len(exact["members"]) == 3
    assert all(
        r["weight"] == r["selected_weight"] != r["original_weight"] for r in exact["members"]
    )
    effect = exact["estimate"]["restriction"]
    assert effect == retained["estimate"]["restriction"]
    assert (effect["removed"], effect["reweighted"]) == (121, 3)
    assert retained["estimate"]["estimate"] == pytest.approx(0.008082037020943782)
    assert exact["estimate"]["estimate"] == pytest.approx(0.0175)
    removed = read(exact=True, part="removed")
    assert len(removed["members"]) == 121
    assert all(row["selected_weight"] is None for row in removed["members"])
    assert len(read(exact=True, part="removed", search="Shoshoni")["members"]) == 12
    for changes in ({"category": "unknown"}, {"outcome_id": g}, {"part": "removed"}):
        assert client.post(
            root + "/samples/read", json={"sample_ref": ref, "estimate": {**target, **changes}}
        ).status_code in (400, 422)


def test_original_axes_and_denominators_follow_the_reading_in_both_orders(foundation_app):
    from grammosaic.assistant.workflows.object_facts import common_sample_locator
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.common_samples import read_sample_location

    client, service = foundation_app
    columns = ["grambank:GB059", "wals:81A"]
    study, root, owner, m = setup_study(client, service, columns)
    a, b = (m[k]["id"] for k in columns)
    ref = None
    sightings = []
    for order in ([b, a], [a, b]):
        reply = client.post(root + "/exploration/read", json={"variables": order, "limit": 1})
        reply.raise_for_status()
        value = reply.json()
        where = common_sample_locator("exploration.read", value)
        args = where["table_read"]["arguments"]
        assert args["column_ids"] == order
        ref = ref or args["sample_ref"]
        assert ref == args["sample_ref"]
        response = client.post(root + "/samples/read", json=args)
        response.raise_for_status()
        result = response.json()
        assert result["table"]["axes"] == result["sample_reading"]["axes"] == order
        receipt = {"tool": "exploration.read", "data": {"value": value}}
        cells = value["descriptive"]["pair"]["cells"]
        i, cell = next((i, c) for i, c in enumerate(cells) if c["weight"])
        (position,) = cited_objects(
            receipt, f"/data/value/descriptive/pair/cells/{i}/row_proportion"
        )
        assert position.sample_reading.axes == tuple(order) and position.id == ref
        sightings.append((position, cell))
    default = client.post(root + "/samples/read", json={"sample_ref": ref, "view": "table"}).json()
    assert default["table"]["axes"] == [a, b]
    for position, cell in sightings:
        page = read_sample_location(service, owner, study, ref, position.sample_reading)
        assert page["selected_cell"]["row_proportion"] == cell["row_proportion"]
        assert page["sample_reading"]["metric"] == "row_proportion"
    for order in (columns, columns[::-1]):
        pair = client.post(
            root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": order}
        ).json()["summary"]["matched_sample"]
        assert pair["table_read"]["column_ids"] == order
        assert (
            client.post(root + "/samples/read", json=pair["table_read"]).json()["table"]["axes"]
            == order
        )


def test_citations_reopen_the_original_contribution_and_difference(foundation_app):
    from grammosaic.assistant.workflows.object_facts import cell_actions
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.evidence_trace import read_trace
    from grammosaic.research.quantity_readings import cited_quantities, quantity_text

    client, service = foundation_app
    x, g = cols = ["grambank:GB043", "dplace:EA076"]
    study, root, owner, _ = setup_study(client, service, cols)
    ref = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": cols}
    ).json()["summary"]["matched_sample"]["sample_ref"]
    args = dict(
        sample_ref=ref,
        view="members",
        weighting="equal_language_within_group",
        offset=3,
        limit=1,
        estimate=dict(
            outcome_id=x,
            category="GB043-1",
            search="Shoshoni",
            contrast=dict(column=g, comparison="EA076-1", reference="EA076-7"),
        ),
    )
    value = client.post(root + "/samples/read", json=args).json()
    item = value["members"][0]
    receipt = {"tool": "exploration.sample", "data": {"value": value}}
    routes = cell_actions(value, "E1#/data/value")
    assert routes["code_file"]["estimate"] == value["sample_reading"]["estimate"]
    assert routes["members_read"]["arguments"]["weighting"] == args["weighting"]
    (member,) = cited_objects(receipt, "/data/value/members/0/weight")
    assert member.sample_reading.estimate.parent_index == item["parent_index"] > 0
    original = read_trace(service, owner, study, member).original
    assert original["members"][0]["parent_index"] == item["parent_index"]
    assert original["source_records"][g]["observation_id"] == item["observation_ids"][g]
    for name, n, part in [
        ("weighted_numerator", 29, "comparison_event"),
        ("weight_denominator", 85, "comparison"),
    ]:
        (target,) = cited_objects(receipt, "/data/value/estimate/groups/1/" + name)
        assert target.sample_reading.estimate.part == part
        assert target.sample_reading.estimate.search is None
        assert read_trace(service, owner, study, target).original["estimate"]["selected_rows"] == n
    (reading,) = cited_quantities("E1", receipt, "/data/value/estimate/estimate")
    assert reading.values["point"] == pytest.approx(5 / 48 - 17 / 235)
    assert reading.values["reference_denominator_weight"] == 235
    assert reading.values["focal_denominator_weight"] == 48
    assert "17 / 235" in quantity_text(reading)
    assert "5 / 48" in quantity_text(reading)
    assert "先分组" in quantity_text(reading)
    invalid = {**args, "estimate": {**args["estimate"], "parent_index": 111000}}
    assert client.post(root + "/samples/read", json=invalid).status_code in (400, 422)


def test_exact_citations_keep_the_parent_row_original_observations_and_weight_rule(foundation_app):
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.common_samples import CommonSampleRead, read_sample
    from grammosaic.research.evidence_trace import read_trace
    from tests.fixtures.foundation import saved_sample

    outcome, group = "grambank:GB043", "dplace:EA076"
    *context, ref = saved_sample(foundation_app, [outcome, group])
    target = dict(
        outcome_id=outcome,
        category="GB043-1",
        contrast=dict(column=group, reference="EA076-7", comparison="EA076-1"),
    )
    parent = read_sample(*context, CommonSampleRead(sample_ref=ref, view="members", limit=1000))
    for part, index, name, retained, weight in (
        ("other_group", 0, "Abkhaz", True, 1),
        ("reweighted", 153, "Hausa", True, 1 / 4),
        ("reweighted", 153, "Hausa", False, 1),
        ("removed", 387, "Shoshoni", True, 1 / 12),
    ):
        query = CommonSampleRead(
            sample_ref=ref,
            view="members",
            weighting="equal_language",
            exact_only=True,
            limit=1000,
            estimate=dict(**target, part=part, retain_parent_weights=retained),
        )
        result = read_sample(*context, query)
        position = next(
            i for i, row in enumerate(result["members"]) if row["parent_index"] == index
        )
        receipt = {"tool": "exploration.sample", "data": {"value": result}}
        (address,) = cited_objects(receipt, f"/data/value/members/{position}/weight")
        assert address.id == ref + "/exact_glottocode"
        assert address.sample_reading.weighting == "equal_language"
        assert address.sample_reading.estimate == query.estimate.model_copy(
            update={"parent_index": index}
        )
        trace = read_trace(*context, address)
        assert f"原表第 {index + 1} 条" in trace.title
        actual = trace.original
        (member,) = actual["members"]
        assert member == result["members"][position]
        assert member["language_name"] == name and member["weight"] == pytest.approx(weight)
        assert actual["estimate"]["estimate"] == pytest.approx(
            0.008082037020943782 if retained else 0.0175
        )
        for key in (outcome, group):
            source = actual["source_records"][key]
            original = parent["members"][index]
            assert source["observation_id"] == original["observation_ids"][key]
            assert source["object_key"] == original["object_keys"][key]
