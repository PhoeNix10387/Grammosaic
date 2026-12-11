from collections import Counter
from math import fsum
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research.common_samples import materialize
from grammosaic.research.pairing_scenarios import evaluate_scenario, read_scenario
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study

COLUMNS = ["grambank:GB079", "dplace:SCCS787"]


@pytest.fixture(scope="module")
def paired_sample(foundation_app):
    client, service = foundation_app
    study, root, owner, _ = setup_study(client, service, COLUMNS)
    response = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": COLUMNS}
    )
    response.raise_for_status()
    return service, owner, study, response.json()["summary"]["matched_sample"]["sample_ref"]


def _page(service, owner, study, result, view):
    offset = 0
    while offset is not None:
        response = read_scenario(
            service,
            owner,
            study,
            dict(scenario_ref=result["scenario_ref"], view=view, offset=offset, limit=41),
        )
        assert response["total"] == result["pages"][view]
        yield from response["items"]
        offset = response["next_offset"]


def test_exact_comparison_matches_original_exact_selection(paired_sample, foundation_app):
    service, owner, study, sample_ref = paired_sample
    query = {"sample_ref": sample_ref, "exact_only": True}
    result = evaluate_scenario(service, owner, study, query)
    assert result["baseline"]["count"] == 74
    assert result["scenario"]["count"] == 62
    assert result["membership_changes"]["removed"] == 12
    assert result["scenario"]["society_status_counts"]["excluded_non_exact"] >= 12
    assert (
        sum(result["baseline"]["society_status_counts"].values()) == result["candidate_societies"]
    )
    assert (
        sum(result["scenario"]["society_status_counts"].values()) == result["candidate_societies"]
    )
    expected = materialize(
        service, owner, study, sample_ref, exact_only=True, weighting="equal_language"
    )
    page = list(_page(service, owner, study, result, "members"))
    actual = [r["scenario"]["member"] for r in page if r["scenario"] and r["scenario"]["member"]]
    assert actual == expected["members"]
    groups = list(_page(service, owner, study, result, "groups"))
    for dimension in ("family_root", "society_area"):
        rows = [row for row in groups if row["dimension"] == dimension]
        assert sum(row["baseline"]["count"] for row in rows) == 74
        assert sum(row["scenario"]["count"] for row in rows) == 62
        assert (
            fsum(row["scenario"]["total_weight"] for row in rows)
            == result["scenario"]["language_count"]
        )
    assert evaluate_scenario(service, owner, study, query) == result
    assert read_scenario(service, owner, study, dict(scenario_ref=result["scenario_ref"])) == result
    client, _ = foundation_app
    other, _, _, _ = setup_study(client, service, COLUMNS)
    with pytest.raises(NotFoundError):
        read_scenario(service, owner, other, dict(scenario_ref=result["scenario_ref"]))


def test_explicit_alternative_preserves_frozen_endpoints(paired_sample):
    service, owner, study, sample_ref = paired_sample
    society = "dplace:dplace-dataset-sccs:SCCS83"
    language = "grambank:cire1240"
    query = {
        "sample_ref": sample_ref,
        "changes": [
            {
                "society_key": society,
                "language_key": language,
                "basis": "Compare the recorded Cirebon alternative for the Javanese society.",
            }
        ],
    }
    result = evaluate_scenario(service, owner, study, query)
    (change,) = _page(service, owner, study, result, "changes")
    assert change["before_language_key"] == "grambank:java1254"
    assert change["after_language_key"] == language
    assert change["candidate"]["relationship"] == "dialect_to_language"
    assert change["evidence"]["candidates"][0]["fixed_adoption"] is False
    assert change["after"]["endpoint_availability"][COLUMNS[1]]["object_key"] == society
    assert change["after"]["endpoint_availability"][COLUMNS[0]]["object_key"] == language
    assert change["after"]["status"] == "unavailable"
    assert change["after"]["member"] is None
    assert all(
        availability["status"] != "usable"
        for availability in change["after"]["endpoint_availability"].values()
    )
    source = materialize(service, owner, study, sample_ref, weighting="equal_language")
    assert source["count"] == 74
    assert all(
        row["society_key"] != society or row["language_key"] != language
        for row in source["members"]
    )
    weights = Counter()
    for row in _page(service, owner, study, result, "members"):
        if row["scenario"] and (member := row["scenario"]["member"]):
            weights[member["language_key"]] += member["weight"]
    assert set(weights.values()) == {1}
    unrecorded = evaluate_scenario(
        service,
        owner,
        study,
        {
            **query,
            "changes": [{**query["changes"][0], "language_key": "grambank:abad1241"}],
        },
    )
    (edit,) = _page(service, owner, study, unrecorded, "changes")
    assert edit["candidate"] is None
    assert edit["after"]["assignment_status"] == "unrecorded_proposal"
    assert edit["evidence"]["candidates"][0]["fixed_adoption"] is False
    with pytest.raises(InvalidInputError):
        evaluate_scenario(
            service,
            owner,
            study,
            {
                **query,
                "changes": [{**query["changes"][0], "language_key": "wals:eng"}],
            },
        )


def test_recorded_alternative_changes_complete_pair_and_values(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB020", "dplace:SCCS1"]
    study, root, owner, _ = setup_study(client, service, columns)
    response = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": columns}
    )
    response.raise_for_status()
    sample_ref = response.json()["summary"]["matched_sample"]["sample_ref"]
    query = {
        "sample_ref": sample_ref,
        "changes": [
            {
                "society_key": "dplace:dplace-dataset-sccs:SCCS83",
                "language_key": "grambank:cire1240",
                "basis": "Compare the source coding available at the dialect level.",
            }
        ],
    }
    result = evaluate_scenario(service, owner, study, query)
    (edit,) = _page(service, owner, study, result, "changes")
    assert edit["before"]["member"]["values"] == dict(
        zip(columns, ["GB020-1", "SCCS1-5"], strict=True)
    )
    assert edit["after"]["member"]["values"] == dict(
        zip(columns, ["GB020-0", "SCCS1-5"], strict=True)
    )
    assert result["baseline"]["count"] == result["scenario"]["count"]
    assert result["membership_changes"]["added"] == result["membership_changes"]["removed"] == 1
    assert (
        edit["before"]["member"]["observation_ids"][columns[1]]
        == edit["after"]["member"]["observation_ids"][columns[1]]
    )
    weights = Counter()
    for row in _page(service, owner, study, result, "members"):
        if row["scenario"] and (member := row["scenario"]["member"]):
            weights[member["language_key"]] += member["weight"]
    assert all(weight == pytest.approx(1) for weight in weights.values())

    choice = "这次对照采用井里汶爪哇语来对应爪哇社会案例。"
    expert = {**query, "kind": "expert_correction", "decision_ref": choice}
    with pytest.raises(InvalidInputError):
        evaluate_scenario(service, owner, study, expert)
    task = client.app.state.assistant.store.command(
        owner,
        study,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=client.get(root).json()["version"],
            question=choice,
        ),
    )
    corrected = evaluate_scenario(service, owner, study, expert)
    assert corrected["scenario_ref"] != result["scenario_ref"]
    assert corrected["scenario"] == result["scenario"]
    assert corrected["researcher_decision"]["quote"] == choice
    assert corrected["researcher_decision"]["task_id"] == task["id"]
    assert corrected["researcher_decision"]["event_id"] > 0


def test_withholding_one_society_reweights_only_its_language(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB059", "dplace:EA066"]
    study, root, owner, _ = setup_study(client, service, columns)
    reading = client.post(
        root + "/data-connections/read",
        json={
            "kind": "coverage",
            "measurement_ids": columns,
        },
    )
    reading.raise_for_status()
    sample = reading.json()["summary"]["matched_sample"]["sample_ref"]
    baseline = materialize(service, owner, study, sample, weighting="equal_language")
    multiples = Counter(m["language_key"] for m in baseline["members"])
    language = next(k for k, n in multiples.items() if n == 2)
    edited, other = [m["society_key"] for m in baseline["members"] if m["language_key"] == language]
    response = client.post(
        root + "/samples/pairing/compare",
        json={
            "sample_ref": sample,
            "changes": [
                {
                    "society_key": edited,
                    "language_key": None,
                    "basis": "Leave this assignment unresolved for the comparison.",
                }
            ],
        },
    )
    response.raise_for_status()
    result = response.json()
    assert result["baseline"]["count"] == 611 and result["scenario"]["count"] == 610
    assert result["baseline"]["total_weight"] == result["scenario"]["total_weight"] == 507
    assert (
        result["membership_changes"]["removed"] == result["membership_changes"]["reweighted"] == 1
    )
    changed = next(
        r
        for r in _page(service, owner, study, result, "members")
        if r["membership"] == "reweighted"
    )
    assert changed["society_key"] == other
    assert changed["baseline"]["member"]["weight"] == 0.5
    assert changed["scenario"]["member"]["weight"] == 1
    for view in ("impacts", "code_impacts"):
        reply = client.post(
            root + "/samples/pairing/read",
            json={"view": view, "scenario_ref": result["scenario_ref"]},
        )
        reply.raise_for_status()
        assert reply.json()["scenario_ref"] == result["scenario_ref"]
