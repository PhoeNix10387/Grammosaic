"""One observation used by distinct communities remains traceable across a contrast."""

from collections import Counter
from math import fsum

import pytest

from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.pairing_dependencies import _contributions, mounted_weights
from grammosaic.research.quantity_readings import cited_quantities, quantity_text
from grammosaic.research.sample_estimate import project_estimate
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample


def test_compare_the_union_on_the_same_frozen_rows(foundation_app):
    client, _ = foundation_app
    x, g = "grambank:GB043", "dplace:EA076"
    service, owner, study, ref = saved_sample(foundation_app, [x, g])
    target = dict(
        outcome_id=x,
        category="GB043-1",
        contrast=dict(column=g, reference="EA076-7", comparison="EA076-1"),
    )

    def read(weighting="equal_language", *, exact=False, limit=1000, **options):
        reply = client.post(
            f"/api/researches/{study}/samples/read",
            json=dict(
                view="members",
                sample_ref=ref,
                weighting=weighting,
                exact_only=exact,
                limit=limit,
                estimate=dict(**target, **options),
            ),
        )
        reply.raise_for_status()
        return reply.json()

    scoped = dict(allocation_scope="compared")
    union = read(**scoped)
    stats = union["estimate"]
    assert (union["count"], union["language_count"]) == (530, 447)
    assert (stats["allocation_rows"], stats["compared_rows"], stats["other_group"]) == (
        329,
        329,
        201,
    )
    assert stats["language_count"] == union["total_weight"] == 279
    assert stats["shared_languages"] == stats["shared_observations"] == 4
    assert stats["estimate"] == pytest.approx(0.036004228907255076)
    assert [r["weight_denominator"] for r in stats["groups"]] == pytest.approx(
        [232 + 17 / 60, 46 + 43 / 60]
    )
    assert [r["weighted_numerator"] for r in stats["groups"]] == pytest.approx(
        [16 + 1 / 12, 4 + 11 / 12]
    )
    assert "两组并集" in SampleReading.model_validate(union["sample_reading"]).title()
    receipt = {"tool": "exploration.sample", "data": {"value": union}}
    (reading,) = cited_quantities("E1", receipt, "/data/value/estimate/estimate")
    assert reading.semantics["allocation_scope"] == "compared"
    assert "两组并集" in quantity_text(reading)
    assert reading.context["language_count"] == 279
    assert reading.context["shared_observations"] == reading.context["shared_languages"] == 4
    assert reading.values["point"] == stats["estimate"]
    invalid = client.post(
        f"/api/researches/{study}/samples/read",
        json=dict(sample_ref=ref, weighting="members", estimate={**target, **scoped}),
    )
    assert invalid.status_code in (400, 422)
    before = read()
    assert [r["parent_index"] for r in union["members"]] == [
        r["parent_index"] for r in before["members"]
    ]
    changed = {
        r["language_key"]
        for r, b in zip(union["members"], before["members"], strict=True)
        if r["weight"] != b["weight"]
    }
    assert len(changed) == 10
    others = read(**scoped, part="other_group")
    assert len(others["members"]) == 201
    assert all(r["weight"] == 0 and r["share_denominator"] is None for r in others["members"])

    repeated = read(**scoped, part="repeated_languages")
    assert len(repeated["members"]) == 70
    assert len({r["language_key"] for r in repeated["members"]}) == 20
    shared = read(**scoped, part="shared_languages")
    assert len({r["language_key"] for r in shared["members"]}) == 4
    shoshoni = [r for r in shared["members"] if r["language_name"] == "Shoshoni"]
    assert Counter(r["side"] for r in shoshoni) == {"reference": 1, "comparison": 11}
    assert len({r["observation_ids"][x] for r in shoshoni}) == 1
    assert len({r["observation_ids"][g] for r in shoshoni}) == 12
    assert fsum(r["weight"] for r in shoshoni) == 1
    single = read(**scoped, part="shared_languages", search="Shoshoni", limit=1)
    assert len(single["members"]) == 1
    # A citation of the overlap recovers every shared entry even from a one-row page.
    receipt = {"tool": "exploration.sample", "data": {"value": single}}
    (address,) = cited_objects(receipt, "/data/value/estimate/shared_languages")
    assert address.sample_reading.estimate.part == "shared_languages"
    assert address.sample_reading.estimate.search is None
    assert address.sample_reading.estimate.allocation_scope == "compared"
    original = read_trace(service, owner, study, address).original
    assert original["estimate"]["selected_rows"] == len(shared["members"])
    assert original["estimate"]["shared_languages"] == 4
    assert original["estimate"]["estimate"] == stats["estimate"]
    (observations,) = cited_objects(receipt, "/data/value/estimate/shared_observations")
    assert observations.sample_reading.estimate.part == "compared"
    assert single["estimate"]["selected_language"]["comparison"] == "11/12"
    assert single["estimate"]["estimate"] == stats["estimate"]
    for retain in (False, True):
        exact = read(**scoped, exact=True, retain_parent_weights=retain)["estimate"]
        assert (exact["compared_rows"], exact["language_count"]) == (251, 246)
        assert exact["allocation_rows"] == (329 if retain else 251)
        assert exact["restriction"]["full"] == stats["estimate"]
    assert read("members", exact=True)["estimate"]["estimate"] == pytest.approx(3 / 41 - 13 / 210)


def test_different_communities_stay_together_across_a_language_revision():
    def reading(**options):
        return SampleReading(
            weighting="equal_language",
            estimate=dict(
                outcome_id="x",
                contrast=dict(column="g", reference="A", comparison="B"),
                **options,
            ),
        )

    rows = [
        dict(
            language_key="language",
            society_key=str(i),
            values={"g": group},
            exact=i != 1,
            original_index=i,
            exact_index=i,
        )
        for i, group in enumerate(["A", "A", "B", "C"])
    ]
    union = reading(allocation_scope="compared")
    shared = reading(allocation_scope="compared", part="shared_languages")
    assert list(mounted_weights(rows, union, False).values()) == [1 / 3, 1 / 3, 1 / 3, 0]
    assert list(mounted_weights(rows, union, True).values()) == [1 / 2, 1 / 2, 0]
    retained = reading(allocation_scope="compared", retain_parent_weights=True)
    assert mounted_weights(rows, retained, True)["language", "2"] == 1 / 3

    def contributions(frame, spec):
        return _contributions(frame, spec, None, False)

    assert contributions(rows, union) == contributions(rows[:3], union)
    assert contributions(rows, reading()) != contributions(rows[:3], reading())
    assert len(contributions(rows, shared)) == 3
    assert contributions(rows[:2], shared) == {}
    assert len(contributions(rows[:2], reading(part="repeated_languages"))) == 2


@pytest.mark.parametrize("shared_outcome", [True, False])
def test_a_shared_entry_can_have_distinct_society_observations(shared_outcome):
    from types import SimpleNamespace

    rows = [
        dict(
            language_key="lang",
            society_key=i,
            values={"g": g, "x": 1 if shared_outcome or i == "s1" else 0},
            observation_ids={"x": "original" if shared_outcome else i},
            object_keys={"x": "lang" if shared_outcome else i},
        )
        for i, g in (("s1", "A"), ("s2", "B"))
    ]
    sample = dict(
        members=rows,
        match_filter=None,
        columns={
            "x": dict(kind="continuous", name="value"),
            "g": dict(kind="categorical", name="group", categories={"A": "A", "B": "B"}),
        },
    )
    q = SimpleNamespace(
        estimate=SampleReading(
            weighting="equal_language",
            estimate=dict(
                outcome_id="x",
                contrast=dict(column="g", reference="A", comparison="B"),
                allocation_scope="compared",
                part="shared_languages",
            ),
        ).estimate,
        weighting="equal_language",
        design=None,
        view="members",
        limit=2,
        offset=0,
    )
    receipt = project_estimate(sample, q)["estimate"]
    assert receipt["shared_languages"] == 1
    assert receipt["shared_observations"] == int(shared_outcome)
    assert receipt["estimate"] == (0 if shared_outcome else -1)
    assert receipt["selected_rows"] == 2
