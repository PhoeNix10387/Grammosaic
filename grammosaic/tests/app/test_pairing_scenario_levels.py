"""Count distinct jointly usable anchors at their published language-object level."""

from grammosaic.research.common_samples import materialize
from grammosaic.research.pairing_scenarios import _counts, evaluate_scenario, read_scenario
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample
from tests.fixtures.inquiry import ok


def test_reassigning_a_society_can_change_levels_without_changing_the_pair_count(foundation_app):
    study = saved_sample(foundation_app, ["grambank:GB020", "dplace:SCCS1"])
    service, owner, research_id, ref = study
    original = materialize(*study)
    society = "dplace:dplace-dataset-sccs:SCCS83"
    keys = {m["language_key"] for m in original["members"]}
    assert "grambank:java1254" in keys and "grambank:cire1240" not in keys
    count = len(keys)

    def compare(language):
        return evaluate_scenario(
            service,
            owner,
            research_id,
            dict(
                sample_ref=ref,
                changes=[dict(society_key=society, language_key=language, basis="Check level")],
            ),
        )

    revised = compare("grambank:cire1240")
    withheld = compare(None)
    assert revised["baseline"] == withheld["baseline"]
    assert revised["baseline"]["language_object_levels"] == {"language": count}
    assert revised["scenario"]["language_count"] == revised["baseline"]["language_count"] == count
    assert revised["scenario"]["count"] == revised["baseline"]["count"]
    assert revised["scenario"]["language_object_levels"] == {"language": count - 1, "dialect": 1}
    assert withheld["scenario"]["language_count"] == count - 1
    assert withheld["scenario"]["language_object_levels"] == {"language": count - 1}
    (change,) = read_scenario(
        service, owner, research_id, dict(scenario_ref=revised["scenario_ref"], view="changes")
    )["items"]
    assert change["before_language_key"] == "grambank:java1254"
    assert change["after_language_key"] == "grambank:cire1240"

    client, _ = foundation_app
    listing = ok(
        client.post(
            f"/api/researches/{research_id}/samples/pairing/read",
            json=dict(view="alternatives", sample_ref=ref),
        )
    )
    options = {item["scenario_ref"]: item for item in listing["items"]}
    for result in (revised, withheld):
        item = options[result["scenario_ref"]]
        for side in ("baseline", "scenario"):
            assert item[f"{side}_languages"] == result[side]["language_count"]
            assert item[f"{side}_language_object_levels"] == result[side]["language_object_levels"]


def test_shared_object_counts_once_and_missing_source_level_is_not_inferred_from_the_tree():
    members = [
        dict(language_key="gb:a", society_key="s1", weight=0.5),
        dict(language_key="gb:a", society_key="s2", weight=0.5),
        dict(language_key="gb:b", society_key="s3", weight=1),
    ]
    endpoints = {
        "gb:a": dict(language_key="gb:a", source_groups={"gb.languages.level": "dialect"}),
        "gb:b": dict(
            language_key="gb:b", family_root="b", source_groups={"wals.languages.level": "family"}
        ),
        "gb:c": dict(language_key="gb:c", source_groups={"gb.languages.level": "language"}),
    }
    assert _counts(members, endpoints) == dict(
        count=3,
        language_count=2,
        society_count=3,
        total_weight=2,
        language_object_levels={"dialect": 1, "unknown": 1},
    )
    assert "language_object_levels" not in _counts(members[2:], endpoints)
