from collections import Counter
from math import fsum
from uuid import uuid4

import pytest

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


def _eligible_frames(service, owner, study, sample_ref, trial, columns):
    from grammosaic.research.code_inputs import PredictionFrameInput
    from grammosaic.research.prediction_frames import prediction_frame

    def mount(origin, predictors, *, compare=True):
        request = PredictionFrameInput(
            name="societies",
            kind="prediction_frame",
            population="eligible",
            target_column=columns[1],
            predictor_columns=predictors,
            isolate_with=[trial] if compare else [],
            **origin,
        )
        data, source = prediction_frame(service, owner, study, request)
        assert source["sample_ref"] == sample_ref
        if compare:
            assert source["isolate_with"] == [trial]
        return {r["object_key"]: r for r in data["rows"]}

    original = mount({"sample_ref": sample_ref}, columns[:1])
    revised = mount({"scenario_ref": trial}, columns[:1])
    without_auxiliaries = mount({"scenario_ref": trial}, [], compare=False)
    assert original.keys() == revised.keys() == without_auxiliaries.keys()
    assert any(x["target"] is None for x in original.values())
    for society, first in original.items():
        second = revised[society]
        for field in ("target", "unit_id", "holdout_links"):
            assert first[field] == second[field]
        assert second["linked_languages"] == without_auxiliaries[society]["linked_languages"]
    return original, revised


def test_recorded_alternative_changes_complete_pair_and_values(foundation_app, tmp_path):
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

    import json

    from grammosaic.research.code_inputs import PairingScenarioInput, resolve_files
    from grammosaic.research.pairing_trials import PairingTrials

    file = PairingScenarioInput(**result["mount"])
    resolve_files(service, owner, study, [file], tmp_path / "mounted")
    alt = json.loads((tmp_path / "mounted" / file.name).read_bytes())
    soc = edit["society_key"]
    assert alt["changed_links"] == {soc: "grambank:cire1240"}
    original, revised = _eligible_frames(
        service, owner, study, sample_ref, result["scenario_ref"], columns
    )
    assert original[soc][columns[0]] == "GB020-1"
    assert revised[soc][columns[0]] == "GB020-0"
    assert set(revised[soc]["holdout_links"]["linked_languages"]) == {
        edit["before_language_key"],
        edit["after_language_key"],
    }
    assert revised[soc]["linked_languages"] == ["grambank:cire1240"]
    baseline = materialize(service, owner, study, sample_ref, weighting="equal_language")
    choices = {"scope": {"fixed": {}, "dialect": alt["changed_links"], "wait": {soc: None}}}
    with pytest.raises(InvalidInputError, match="Mount"):
        PairingTrials(baseline, choices)
    trials = PairingTrials(baseline, choices, scenarios=[alt])

    def contrast(view):
        item = next((m for m in view["members"] if m["society_key"] == soc), None)
        if not item:
            assert view["excluded"] == {soc: "withheld"}
            return "no social match"
        return int(item["values"][columns[0]] == "GB020-1")

    changes = trials.compare(contrast, target="recorded event", assumptions="unresolved variety")
    assert [k.value for k in changes.cases] == [1, 0, None]
    assert changes.bounds is None and changes.status == "conditional"
    assert trials.view(trials.plan.assignment({"scope": "dialect"}))["scenario_refs"] == [
        result["scenario_ref"]
    ]

    from tests.fixtures.inquiry import ok, save

    q = save(client, root, dict(kind="question", text="哪种配对能代表这个社会？"))
    other = save(client, root, dict(kind="question", text="固定底本如何？"))
    endpoint = root + "/samples/pairing"
    # Quoting part of a sentence, even if it occurs verbatim, cannot adopt a proposal.
    assert client.post(
        endpoint + "/compare",
        json={
            **query,
            "kind": "expert_correction",
            "decision_ref": "采用井里汶爪哇语",
        },
    ).status_code in {400, 422}
    options = dict(view="alternatives", sample_ref=sample_ref)

    def read_options():
        return ok(client.post(endpoint + "/read", json=options))

    assert read_options()["items"][0]["decisions"] == []
    args = dict(
        kind="pairing",
        question_id=q["id"],
        sample_ref=sample_ref,
        scenario_ref=result["scenario_ref"],
        previous_id=None,
        expected_question_version=q["version"],
    )

    def decide(disposition, words, **updates):
        payload = dict(
            operation_id=str(uuid4()),
            reason=words,
            decision={**args, "disposition": disposition, **updates},
        )
        saved = ok(client.post(endpoint + "/decision", json=payload))
        assert ok(client.post(endpoint + "/decision", json=payload)) == saved
        return saved

    for act, words in [
        ("compare", "我不建议采用井里汶爪哇语。只作比较。"),
        ("reject", "不接受这条修订。"),
        ("defer", "等核对时间。"),
        ("adopt", "此问题采用井里汶爪哇语来对应这个社会。"),
    ]:
        changed = decide(act, words)
        args["previous_id"] = changed["id"]
        last = read_options()["items"][0]["decisions"][-1]
        assert (last["reason"], last["active"]) == (words, act == "adopt")
        assert last["version"] == q["version"]
    assert (
        client.post(
            endpoint + "/decision",
            json={
                "operation_id": str(uuid4()),
                "reason": "过期",
                "decision": {**args, "previous_id": None, "disposition": "adopt"},
            },
        ).status_code
        == 409
    )
    decide("reject", "第二题仍用原来的。", question_id=other["id"], previous_id=None)
    overview = ok(
        client.post(
            endpoint + "/read", json={"view": "overview", "scenario_ref": result["scenario_ref"]}
        )
    )
    assert [e["question_id"] for e in overview["decisions"] if e["active"]] == [q["id"]]
    assert evaluate_scenario(service, owner, study, query) == result
    assert result["kind"] == "alternative" and "researcher_decision" not in result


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
    (weight,) = _page(service, owner, study, result, "reweighted")
    assert weight["society_key"] == other and weight["before"] == 0.5 and weight["after"] == 1
    from tests.fixtures.inquiry import answers, decide, ok, save, seed

    original = baseline["members"]
    q = save(client, root, dict(kind="question", text="采用修订后样本中的对应"))["id"]
    for key, member, weighting in [
        ("changed", edited, "members"),
        ("weight", other, "equal_language"),
        ("no-weight", other, "members"),
        (
            "unrelated",
            next(m["society_key"] for m in original if m["language_key"] != language),
            "equal_language",
        ),
    ]:
        index = next(i for i, row in enumerate(original) if row["society_key"] == member)
        seed(
            service,
            study,
            key,
            [
                dict(
                    kind="common_sample",
                    id=sample,
                    sample_reading=dict(weighting=weighting, member_index=index),
                )
            ],
            scope_basis="current",
        )
        decide(client, root, "apply", question_id=q, record_id=key)
    # Changing a different cell can change the denominator of this proportion.
    x, y = columns
    values = next(m["values"] for m in original if m["society_key"] == edited)
    other_code = next(m["values"][y] for m in original if m["values"][y] != values[y])
    cell = dict(axes=columns, cell=[values[x],other_code])
    (change,) = _page(service, owner, study, result, "changes")
    position = change["original_site_index"]
    from grammosaic.research.sample_diagnosis import diagnose_sample
    from grammosaic.research.sample_filters import AuditPosition

    selected = dict(site_indices=[position])
    from grammosaic.research.sample_filters import AuditQuery

    diagnosis = diagnose_sample(service, owner, study,
        AuditQuery(sample_ref=sample, audit=AuditPosition(**selected)), mount=True)
    assert [r["society_key"] for r in diagnosis["rows"]] == [edited]
    for name, where in [
        ("numerator",cell),
        ("row",dict(**cell,metric="row_proportion")),
        ("column",dict(**cell,metric="column_proportion")),
        ("whole",dict(**cell,metric="joint_proportion")),
        ("selection",dict(audit=selected)),
        ("outside",dict(audit=dict(**selected,complement=True))),
    ]:
        seed(service,study,name,[dict(kind="common_sample", id=sample, sample_reading=where)],
             scope_basis="current")
        decide(client,root,"apply",question_id=q,record_id=name)

    post = dict(
        kind="pairing",
        question_id=q,
        expected_question_version=1,
        scenario_ref=result["scenario_ref"],
        sample_ref=sample,
    )

    def disposition(action, previous=None):
        return ok(
            client.post(
                root + "/samples/pairing/decision",
                json=dict(
                    operation_id=str(uuid4()),
                    reason="核对对应",
                    decision=dict(**post, disposition=action, previous_id=previous),
                ),
            )
        )["id"]

    before = disposition("compare")
    assert {a["status"] for a in answers(client, root, q).values()} == {"current"}
    preview = ok(
        client.post(
            root + "/samples/pairing/preview",
            json=dict(**post, disposition="adopt", previous_id=before),
        )
    )
    affected = {"changed","weight","row","whole","selection"}
    assert {entry["id"] for entry in preview["affected"]} == affected
    assert {a["status"] for a in answers(client, root, q).values()} == {"current"}
    active = disposition("adopt", before)
    assert {k for k, a in answers(client, root, q).items() if a["status"] == "pending"} == affected
    disposition("defer", active)
    assert {a["status"] for a in answers(client, root, q).values()} == {"current"}
    updated = evaluate_scenario(
        service,
        owner,
        study,
        dict(
            sample_ref=sample,
            based_on=result["scenario_ref"],
            changes=[dict(society_key=other, language_key=None, basis="Second sensitivity trial")],
        ),
    )
    assert updated["pages"]["changes"] == 2 and updated["scenario"]["count"] == 609
    assert read_scenario(service, owner, study, dict(scenario_ref=result["scenario_ref"])) == result
    for view in ("changes", "impacts"):
        reply = client.post(
            root + "/samples/pairing/read",
            json={"view": view, "scenario_ref": result["scenario_ref"]},
        )
        reply.raise_for_status()
        assert reply.json()["scenario_ref"] == result["scenario_ref"]
