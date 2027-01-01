"""End-to-end checks of native rosters, coding conditions and actual sample membership."""

from collections import Counter
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.research.sample_filters import ApplicabilityProbe
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok


def study(app, variables):
    client, service = app
    _, root, _, materials = setup_study(client, service, variables)

    def post(path, **data):
        return ok(client.post(root + "/" + path, json=data))

    return post, [materials[v]["id"] for v in variables]


def test_coding_prerequisite_does_not_turn_remaining_unknowns_into_missing_cases(foundation_app):
    post, (a, b) = study(foundation_app, ["wals:81A", "wals:81B"])
    plan = post(
        "samples/form",
        mode="freeze",
        uses=[
            dict(label="order", material_ids=[a]),
            dict(label="two orders", material_ids=[b]),
        ],
    )
    assert plan["target_population"] is None
    assert [use["members"] for use in plan["uses"]] == [1376, 67]
    ref = plan["joint"]["sample_ref"]
    summary = post("samples/read", sample_ref=ref)
    stages = {
        d["column_id"]: d
        for d in summary["formation"]["stages"]
        if d["stage"] == "enumerated_population"
    }
    assert stages[a]["count"] == stages[b]["count"] == 2662
    assert stages[a]["object_counts"] == dict(
        with_record=1376, with_value=1376, eligible=1376, contributing=67
    )
    assert stages[b]["object_counts"]["with_record"] == 67
    condition = dict(
        target=b,
        indicator=a,
        supporting_codes=["81A-7"],
        relation="prerequisite",
        contrary_codes=[f"81A-{i}" for i in range(1, 7)],
        basis="Dryer 2013, ch. 81 §3. Having no single dominant order is necessary only.",
    )
    audit = post("samples/diagnose", sample_ref=ref, audit=dict(condition=condition))
    assert audit["conditions"] == dict(
        unknown=1286, outside_condition=1187, prerequisite_met=122, attested=67
    )
    assert audit["selected"]["joint"] == 67
    assert audit["missing_by_column"][b] == 2662 - 67  # Physical gaps, not a missingness model.
    subset = post(
        "samples/diagnose",
        sample_ref=ref,
        view="members",
        audit=dict(condition=condition, condition_state="prerequisite_met"),
    )
    assert subset["total"] == 122
    obj = post(
        "samples/read",
        sample_ref=ref,
        view="observations",
        object_key=subset["rows"][0]["language_key"],
    )["observation_evidence"]
    paths = {entry["column_id"]: entry for entry in obj["object_paths"]}
    assert paths[b]["in_roster"] and paths[b]["records"] == 0
    assert paths[a]["eligible"] and paths[a]["contributions"] == []
    rows = post("samples/diagnose", **paths[a]["candidates_read"]["arguments"])
    assert rows["total"] == 1 and rows["rows"][0]["unavailable"] == [b]
    joint = post("samples/read", sample_ref=ref, view="members", limit=100)
    assert Counter(m["values"][b] for m in joint["members"])["81B-1"] == 29


def test_negative_value_and_absent_construction_are_question_scoped(foundation_app):
    post, (a, b) = study(foundation_app, ["grambank:GB026", "wals:87A"])
    with pytest.raises(ValidationError):
        ApplicabilityProbe(
            target=a,
            negative_codes=["x"],
            outside_construction_codes=["x"],
            basis="Conflicting classifications",
        )
    for col, kind, code, state, key in [
        (a, "negative_codes", "GB026-0", "observed_negative", "grambank:mono1275"),
        (b, "outside_construction_codes", "87A-4", "outside_construction", "wals:kut"),
    ]:
        ref = post("samples/form", mode="freeze", uses=[dict(label="a", material_ids=[col])])[
            "joint"
        ]["sample_ref"]
        question = dict(target=col, basis="As defined for this comparison", **{kind: [code]})
        out = post(
            "samples/diagnose",
            sample_ref=ref,
            view="members",
            limit=1000,
            audit=dict(condition=question, condition_state=state),
        )
        assert out["total"] == out["selected"]["joint"] > 0
        if col == b:
            assert out["total"] == 5
        direct = post("samples/read", sample_ref=ref, view="observations", object_key=key)
        (record,) = direct["observation_evidence"]["observations"]
        assert record["value"] == code
        assert record["semantic"] == "substantive"
        assert record["status"] == "usable"
        assert direct["observation_evidence"]["object_paths"][0]["total_weight"] == 1


def test_explicit_absence_can_agree_with_failure_of_a_coding_prerequisite(foundation_app):
    post, (number, basis) = study(foundation_app, ["wals:30A", "wals:31A"])
    ref = post(
        "samples/form",
        mode="freeze",
        uses=[dict(label="gender", material_ids=[number, basis])],
    )["joint"]["sample_ref"]
    condition = dict(
        target=basis,
        indicator=number,
        relation="prerequisite",
        supporting_codes=[f"30A-{i}" for i in range(2, 6)],
        contrary_codes=["30A-1"],
        outside_construction_codes=["31A-1"],
        basis="WALS 30A and 31A, no gender system",
    )
    result = post(
        "samples/diagnose",
        sample_ref=ref,
        audit=dict(base_codes=[dict(column_id=number, codes=["30A-1"])], condition=condition),
    )
    assert result["conditions"]["outside_construction"] == 145
    assert result["selected"]["joint"] == 145


def test_repeated_estimates_retain_their_meaning_without_becoming_one_measurement(foundation_app):
    post, (column,) = study(foundation_app, ["dplace:B018"])
    ref = post(
        "samples/form",
        mode="freeze",
        uses=[dict(label="monogamy", material_ids=[column])],
    )["joint"]["sample_ref"]
    probe = dict(target=column, negative_codes=["B018-1"], basis="Binford B018, Monogamous")
    for society, reading in [("B5", "observed_negative"), ("B374", "mixed_readings")]:
        matches = post(
            "samples/diagnose",
            sample_ref=ref,
            view="members",
            limit=1000,
            audit=dict(condition=probe, condition_state=reading),
        )
        (row,) = [r for r in matches["rows"] if r["society_key"].endswith(":" + society)]
        assert row["unavailable"] == [column]
        assert not row["usable"]
        assert any(r["reason"] == "multiple_observations" for r in row["causes"])


def test_each_use_maps_fixed_pairs_before_selecting_values(foundation_app):
    ids = ["wals:81A", "dplace:B001", "dplace:B010", "dplace:B021"]
    post, (lng, gathering, size, marriage) = study(foundation_app, ids)
    pairs = dict(label="pair", material_ids=[lng, gathering], outcome_id=lng)
    parent = post("samples/form", mode="freeze", uses=[pairs])["joint"]["sample_ref"]
    rule = dict(
        sample_ref=parent,
        audit=dict(
            by=["dplace_xd_id", "dplace_focal_year"],
            group=["xd1162", "1860"],
            base="joint",
        ),
    )
    fixed = post("member-lists", title="Tunava", rule=rule)["summary"]
    assert fixed["count"] == 2
    body = dict(
        member_list_ref=fixed["ref"],
        uses=[
            pairs,
            dict(label="language", material_ids=[lng]),
            dict(label="with size", material_ids=[size, lng, gathering], outcome_id=lng),
            dict(label="with marriage", material_ids=[lng, marriage, gathering], outcome_id=lng),
        ],
    )
    preview = post("samples/form", **body)
    frozen = post("samples/form", mode="freeze", preview_id=preview["preview_id"], **body)
    assert [use["members"] for use in frozen["uses"]] == [2, 1, 1, 1]
    assert frozen["joint"]["members"] == 0
    assert all(use["list_alignment"]["matched"] == 2 for use in frozen["uses"])
    pair, _, size_use, marriage_use = frozen["uses"]
    assert pair["outcome_support"]["original_observations"] == 1

    def paths(use, **extra):
        value = post(
            "samples/read",
            view="observations",
            object_key="wals:mno",
            column_id=lng,
            **use["selection"],
            **extra,
        )
        return value["observation_evidence"]["object_paths"][0]

    assert paths(pair)["total_weight"] == 1
    assert paths(pair, weighting="members")["total_weight"] == 2
    assert [v["weight"] for v in paths(pair)["contributions"]] == [0.5, 0.5]
    for use, society in [(size_use, "B211"), (marriage_use, "B206")]:
        (contribution,) = paths(use)["contributions"]
        assert contribution["society_key"].endswith(":" + society)
        assert contribution["weight"] == 1
        assert contribution["member_index"] == 0
    ref = frozen["joint"]["sample_ref"]
    observed = post(
        "samples/read",
        sample_ref=ref,
        view="observations",
        column_id=size,
        object_key="dplace:dplace-dataset-binford:B206",
    )["observation_evidence"]
    (record,) = observed["observations"]
    assert record["source_groups"]["dplace.societies.main_focal_year"] == "1860"
    assert record["observation_time"]["year"] is None
    assert observed["object_paths"][0]["in_roster"]
    assert not observed["object_paths"][0]["eligible"]
    assert observed["object_paths"][0]["records"] == 1
    for use in body["uses"]:
        use["material_ids"].reverse()
    assert post("samples/form", mode="freeze", **body) == frozen


def test_fixed_originals_and_reselection_are_distinct_even_with_equal_margins(foundation_app):
    post, (ov, adj, combined) = study(foundation_app, ["wals:83A", "wals:87A", "wals:97A"])
    for col, name, n in [(ov, "83A", 2), (adj, "87A", 2), (combined, "97A", 4)]:
        post(
            "materials/categories",
            operation_id=str(uuid4()),
            material_id=col,
            included_codes=[f"{name}-{i}" for i in range(1, n + 1)],
        )
    uses = [
        dict(label="join", material_ids=[ov, adj]),
        dict(label="combined", material_ids=[combined]),
    ]
    design = post("samples/form", mode="freeze", uses=uses)
    assert [use["members"] for use in design["uses"]] == [1118, 1118]
    assert design["joint"]["members"] == 1115
    original = design["uses"][0]["sample_ref"]
    saved = post(
        "member-lists", title="原码联结", rule=dict(sample_ref=original, audit=dict(base="joint"))
    )["summary"]
    restricted = post("samples/form", mode="freeze", member_list_ref=saved["ref"], uses=uses)
    assert [use["members"] for use in restricted["uses"]] == [1118, 1115]
    locked = restricted["uses"][1]
    page = post("samples/read", **locked["selection"], view="formation")
    assert page["selection"]["list_alignment"]["matched"] == 1118
    assert locked["members"] == 1115
    outside = post(
        "samples/read", **locked["selection"], view="observations", object_key="wals:bia"
    )["observation_evidence"]
    assert not outside["object_paths"][0]["in_roster"]
    post(
        "materials/categories", operation_id=str(uuid4()), material_id=ov, included_codes=["83A-1"]
    )
    updated = post("samples/form", mode="freeze", uses=uses[:1])
    edition = post(
        "member-lists/reapply", ref=saved["ref"], sample_ref=updated["joint"]["sample_ref"]
    )
    assert edition["summary"]["count"] == 548
    assert len(edition["removed"]) == 570 and not edition["added"]
    assert post("samples/read", sample_ref=original)["count"] == 1118
