"""Compare the actual language-side membership of frozen pairing tables."""

from collections import Counter

import pytest

from grammosaic.research.pairing_scenarios import evaluate_scenario
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok

ARTICLE = "grambank:GB020"
TRADE = "dplace:SCCS1"
JAVA = "grambank:java1254"
CIREBON = "grambank:cire1240"
SCCS = "dplace:dplace-dataset-sccs:SCCS"


@pytest.fixture(scope="module")
def paired(foundation_app):
    client, service = foundation_app
    study, root, owner, _ = setup_study(client, service, [ARTICLE, TRADE, "dplace:EA066"])

    def freeze(society):
        reading = ok(
            client.post(
                root + "/data-connections/read",
                json={"kind": "coverage", "measurement_ids": [ARTICLE, society]},
            )
        )
        return reading["summary"]["matched_sample"]["sample_ref"]

    def compare(sample, *changes):
        result = evaluate_scenario(
            service,
            owner,
            study,
            dict(
                sample_ref=sample,
                changes=[
                    dict(society_key=key, language_key=value, basis="Test assignment")
                    for key, value in changes
                ],
                exact_only=not changes,
            ),
        )
        return result["scenario_ref"]

    def read(sample, *, expected=200, **options):
        response = client.post(
            root + "/samples/pairing/read",
            json={"view": "languages", "sample_ref": sample, **options},
        )
        assert response.status_code == expected, response.text[:500]
        return response.json()

    return read, compare, freeze(TRADE), freeze("dplace:EA066")


def test_equal_totals_hide_different_unpaired_objects_and_levels(paired):
    read, compare, ref, _ = paired
    society = SCCS + "83"
    revised = compare(ref, (society, CIREBON))
    withheld = compare(ref, (society, None))
    assert read(ref)["total"] == 2467
    for scenario, count, languages, definite in (
        (None, 2031, 1963, 751),
        (revised, 2031, 1964, 752),
        (withheld, 2032, 1964, 752),
    ):
        args = dict(language_group="unpaired", selected_scenario=scenario, limit=1)
        result = read(ref, **args, codes=[dict(column_id=ARTICLE, codes=["GB020-0", "GB020-1"])])
        assert result["selected_scenario"] == scenario
        assert result["total"] == result["language_count"] == count
        assert result["language_object_levels"]["language"] == languages
        assert sum(result["language_object_levels"].values()) == count
        assert result["next_offset"] == len(result["rows"]) == 1
        articles = read(ref, **args, codes=[dict(column_id=ARTICLE, codes=["GB020-1"])])
        assert articles["total"] == definite
        assert articles["language_object_levels"] == {
            "language": definite - 15,
            "dialect": 14,
            "family": 1,
        }
        subset = read(ref, **args, language_keys=[CIREBON, JAVA])
        assert subset["total"] == (2 if scenario == withheld else 1)
        assert subset["rows"][0]["language_key"] == (JAVA if scenario == revised else CIREBON)

    changed = dict(selected_scenario=revised, language_group="changed", search="JAVANESE", limit=1)
    first = read(ref, **changed)
    assert first["total"] == 2 and first["language_object_levels"] == {"language": 1, "dialect": 1}
    (added,) = first["rows"]
    assert added["language_key"] == CIREBON and added["values"][ARTICLE] == "GB020-0"
    assert added["baseline"]["society_keys"] == []
    assert added["selected"]["joint_society_keys"] == added["gained_society_keys"] == [society]
    second = read(ref, **changed, offset=first["next_offset"])
    assert second["next_offset"] is None
    (removed,) = second["rows"]
    assert removed["language_key"] == JAVA and removed["values"][ARTICLE] == "GB020-1"
    assert removed["baseline"]["joint_society_keys"] == removed["lost_society_keys"] == [society]
    assert removed["selected"]["society_keys"] == []
    (family,) = read(ref, search="poly1242", language_group="unpaired")["rows"]
    assert family["language_object_level"] == "family"
    assert family["values"][ARTICLE] == "GB020-1"


def test_losing_joint_support_and_losing_a_last_assignment_are_separate(paired):
    read, compare, ref, _ = paired
    assert read(ref, language_group="paired")["total"] == 180
    assert read(ref, language_group="joint")["total"] == 164
    incomplete = read(ref, language_group="paired_without_joint")
    assert incomplete["total"] == 16
    causes = Counter(
        (cause["column_id"], cause["reason"])
        for row in incomplete["rows"]
        for exclusions in row["selected"]["unavailable"].values()
        for cause in exclusions
    )
    assert causes == {
        (ARTICLE, "unknown"): 10,
        (ARTICLE, "no_observation"): 3,
        (TRADE, "source_missing"): 3,
    }
    # A previously usable language now has only the society with missing trade.
    # The latter's original language was paired, but never had a usable pair.
    missing = SCCS + "5"
    revised = compare(ref, (SCCS + "83", None), (missing, JAVA))
    (lost,) = read(ref, selected_scenario=revised, language_group="lost_joint")["rows"]
    assert lost["language_key"] == JAVA
    assert lost["selected"] == {
        "society_keys": [missing],
        "joint_society_keys": [],
        "unavailable": {missing: [dict(column_id=TRADE, reason="source_missing")]},
    }
    assert read(ref, selected_scenario=revised, language_group="lost_some")["rows"] == [lost]
    (last,) = read(ref, selected_scenario=revised, language_group="lost_last")["rows"]
    assert last["language_key"] == "grambank:umbu1257"
    assert last["baseline"]["society_keys"] == [missing]
    assert last["baseline"]["joint_society_keys"] == last["selected"]["society_keys"] == []
    # Neither a saved proposal nor a previous read changes the original roster.
    assert read(ref, language_group="joint", language_keys=[JAVA])["total"] == 1


def test_removing_one_of_many_societies_does_not_remove_the_language(paired):
    read, compare, _, ref = paired
    (original,) = read(ref, search="shoshoni")["rows"]
    links = original["selected"]["joint_society_keys"]
    assert len(links) == 17
    revised = compare(ref, (links[0], None))
    page = read(ref, selected_scenario=revised, language_group="lost_some")
    assert page["total"] == 1 and page["language_object_levels"] == {"language": 1}
    (changed,) = page["rows"]
    assert changed["language_key"] == "grambank:shos1248"
    assert changed["lost_society_keys"] == links[:1]
    assert changed["selected"]["joint_society_keys"] == links[1:]
    assert read(ref, selected_scenario=revised, language_group="lost_last")["total"] == 0
    assert read(ref, selected_scenario=revised, language_group="lost_joint")["total"] == 0


def test_saved_scheme_must_match_the_full_sample_and_codes_must_be_from_its_anchor(paired):
    read, compare, ref, other = paired
    exact = compare(ref)
    assert read(ref, selected_scenario=exact, language_group="joint")["total"] == 140
    read(other, selected_scenario=exact, expected=400)
    read(ref + "/exact_glottocode", expected=400)
    read(ref, codes=[dict(column_id=TRADE, codes=["SCCS1-5"])], expected=400)
    read(ref, codes=[dict(column_id=ARTICLE, codes=["unknown-code"])], expected=400)
    read(ref, view="quality", language_group="paired", expected=422)


def test_a_mixed_sample_uses_distinct_keys_and_levels_of_the_matching_source(foundation_app):
    client, service = foundation_app
    variables = [ARTICLE, "grambank:GB021", "wals:81A", TRADE]
    _, root, _, materials = setup_study(client, service, variables)
    article, other, order, trade = [materials[variable]["id"] for variable in variables]

    def read(source):
        sample = ok(
            client.post(
                root + "/samples/form",
                json=dict(
                    mode="freeze",
                    matching_language_source=source,
                    uses=[dict(label="对照", material_ids=[order, trade, article, other])],
                ),
            )
        )["joint"]
        return ok(
            client.post(
                root + "/samples/pairing/read",
                json=dict(view="languages", sample_ref=sample["sample_ref"], limit=1),
            )
        )

    gb = read("grambank")
    assert gb["total"] == sum(gb["language_object_levels"].values()) == 2467
    assert gb["rows"][0]["language_key"].startswith("grambank:")
    assert set(gb["rows"][0]["values"]) == {article, other}
    wals = read("wals")
    assert wals["rows"][0]["language_key"].startswith("wals:")
    assert set(wals["rows"][0]["values"]) == {order}
    assert wals["language_object_levels"] == {}
    assert wals["rows"][0]["language_object_level"] is None
