"""Follow original WALS records across measurements and a revised observation."""

from collections import Counter

import pytest
from fastapi.testclient import TestClient

from grammosaic.research import material_description
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok
from tests.fixtures.workspace import op


@pytest.fixture(scope="module")
def study(foundation_app):
    client, service = foundation_app
    measurements = ["wals:87A", "wals:89A", "wals:81A"]
    _, root, _, materials = setup_study(client, service, measurements)
    a, b, c = [materials[v]["id"] for v in measurements]
    query = dict(variables=[a, b])
    page = ok(client.post(root + "/exploration/map", json=query))
    ref = page["descriptive"]["sample_ref"]
    rule = dict(
        sample_ref=ref,
        audit=dict(
            by=["wals_family"],
            group=["Sino-Tibetan"],
            codes=[dict(column_id=a, codes=["87A-2"]), dict(column_id=b, codes=["89A-2"])],
        ),
    )
    return client, root, query, page, rule, c


def test_fixed_list_retains_missing_records_and_reapply_tracks_a_single_exit(study, monkeypatch):
    client, root, query, _, rule, c = study
    url = root + "/member-lists"
    fields = ok(client.get(url + "/rule-fields", params=dict(sample_ref=rule["sample_ref"])))
    assert "Sino-Tibetan" in fields["groups"]["wals_family"]
    assert {col["id"] for col in fields["columns"]} == set(query["variables"])
    original = ok(client.post(url, json=dict(title="两项后置", rule=rule)))
    ref = original["summary"]["ref"]
    assert original["summary"]["count"] == len(original["members"]) == 58
    labels = {col["id"]: col["levels"] for col in original["rule_columns"]}
    assert list(labels[query["variables"][0]]) == ["87A-2"]
    assert labels[query["variables"][0]]["87A-2"] != "87A-2"

    def read(**kwargs):
        return ok(client.post(root + "/exploration/read", json=kwargs))

    fixed = read(variables=[c], member_list_ref=ref)
    assert fixed["member_list"]["matched"] == fixed["member_list"]["count"] == 58
    assert fixed["descriptive"]["common_units"] == 43
    assert Counter(row["value"] for row in fixed["observations"]) == {
        "81A-1": 39,
        "81A-2": 4,
        None: 15,
    }
    assert {row["object_key"] for row in fixed["observations"]} == {
        m["language_keys"][0] for m in original["members"]
    }
    assert (
        client.post(
            url + "/reapply", json=dict(ref=ref, sample_ref=fixed["descriptive"]["sample_ref"])
        ).status_code
        == 409
    )

    # Replace only one in-memory observation before forming a new frozen sample.
    departing = original["members"][0]
    (key,) = departing["language_keys"]
    reader = material_description.read_observations

    def revised(*args, **kwargs):
        population = reader(*args, **kwargs)
        rows = []
        for row in population.observations:
            if row.variable_id == "wals:87A" and row.object_key == key:
                assert row.value == "87A-2"
                row = row.model_copy(
                    update=dict(
                        value="87A-1",
                        raw_value="1",
                        raw_code="87A-1",
                        raw_record=dict(row.raw_record, code_id="87A-1", value_raw="1"),
                    )
                )
            rows.append(row)
        return population.model_copy(update={"observations": rows})

    monkeypatch.setattr(material_description, "read_observations", revised)
    new_ref = read(**query)["descriptive"]["sample_ref"]
    assert new_ref != rule["sample_ref"]
    command = dict(ref=ref, sample_ref=new_ref)
    edition = ok(client.post(url + "/reapply", json=command))
    assert edition["summary"]["parent_ref"] == ref
    assert edition["summary"]["edition"] == 2
    assert edition["summary"]["count"] == len(edition["members"]) == 57
    current = read(variables=[c], member_list_ref=edition["summary"]["ref"])
    assert current["member_list"]["title"] == "两项后置（第 2 版）"
    assert edition["removed"] == [departing]
    assert edition["added"] == []
    assert ok(client.post(url + "/reapply", json=command)) == edition
    assert ok(client.get(url + "/" + ref)) == original
    assert ok(client.post(url, json=dict(title="两项后置", rule=rule))) == original
    assert read(variables=[c], member_list_ref=ref) == fixed


def test_hand_selection_keeps_distinct_originals_and_never_infers_a_rule(study):
    client, root, query, page, rule, c = study
    url = root + "/member-lists"
    shared = {
        row["object_key"]: row["value"]
        for row in page["observations"]
        if row["glottocode"] == "misi1242" and row["variable_id"] == "wals:87A"
    }
    assert len(shared) == 2 and set(shared.values()) == {"87A-1", "87A-2"}
    source = dict(
        kind="exploration",
        query=query,
        object_keys=list(shared),
        common_sample_ref=rule["sample_ref"],
    )
    payload = dict(title="手选", source=source)
    result = ok(client.post(url, json=payload))
    assert result["summary"]["rule"] is None
    assert {tuple(m["language_keys"]) for m in result["members"]} == {(key,) for key in shared}
    ref = result["summary"]["ref"]
    new = ok(client.post(root + "/exploration/read", json=dict(variables=[c], member_list_ref=ref)))
    assert {row["object_key"] for row in new["observations"]} == set(shared)
    assert new["topology"]["language_count"] == 2
    assert (
        client.post(url + "/reapply", json=dict(ref=ref, sample_ref=rule["sample_ref"])).status_code
        == 400
    )
    assert client.post(url, json=dict(payload, rule=rule)).status_code == 409


def test_reopening_a_hand_selection_reads_the_adoption_at_save_time(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, ["wals:87A"])
    material = materials["wals:87A"]
    query = dict(variables=[material["id"]])
    url = root + "/exploration/map"
    first = ok(client.post(url, json=query))
    ref = first["descriptive"]["sample_ref"]
    source = dict(kind="exploration", query=query, object_keys=["wals:msg"], common_sample_ref=ref)
    saved = ok(client.post(root + "/member-lists", json=dict(title="Mising", source=source)))
    original_query = saved["source"]["query"]
    assert original_query["input_materials"][0]["adoption"] == material["adoption"]
    ok(
        client.post(
            root + "/materials/categories",
            json=op(material_id=material["id"], included_codes=["87A-2"]),
        )
    )
    assert ok(client.post(url, json=query))["descriptive"]["sample_ref"] != ref
    assert ok(client.post(url, json=original_query))["descriptive"]["sample_ref"] == ref


def test_ambiguous_cross_library_candidate_preserves_only_the_chosen_original(foundation_app):
    client, service = foundation_app
    variables = ["wals:87A", "grambank:GB051"]
    _, root, _, materials = setup_study(client, service, variables)
    wals, grambank = [materials[v]["id"] for v in variables]
    query = dict(variables=[wals, grambank])
    page = ok(client.post(root + "/exploration/map", json=query))
    keys = {
        row["object_key"]: row["value"]
        for row in page["observations"]
        if row["glottocode"] == "misi1242" and row["variable_id"] == "wals:87A"
    }
    assert keys == {"wals:mhl": "87A-2", "wals:msg": "87A-1"}
    request = dict(
        query=query, object_keys=["wals:msg"], common_sample_ref=page["descriptive"]["sample_ref"]
    )
    comparison = ok(client.post(root + "/exploration/selection", json=request))
    assert comparison["selected_objects"] == ["wals:msg"]
    assert "wals:mhl" in comparison["remainder_objects"]
    assert "wals:msg" not in comparison["remainder_objects"]
    selected = next(v for v in comparison["selected"]["variables"] if v["column_id"] == wals)
    assert selected["valid_units"] == 1
    original = ok(
        client.post(
            root + "/member-lists",
            json={
                "title": "Mising",
                "source": {"kind": "exploration", **request},
            },
        )
    )
    assert [m["language_keys"] for m in original["members"]] == [["wals:msg"]]
    assert "Mising" in original["members"][0]["label"]
    fixed = ok(
        client.post(
            root + "/exploration/read",
            json={
                "variables": [wals],
                "member_list_ref": original["summary"]["ref"],
            },
        )
    )
    assert fixed["member_list"]["matched"] == 1
    assert [(o["object_key"], o["value"]) for o in fixed["observations"]] == [("wals:msg", "87A-1")]


def test_invalid_selections_are_not_saved(study):
    client, root, query, page, rule, _ = study
    url = root + "/member-lists"
    before = ok(client.get(url))
    source = dict(
        kind="exploration",
        query=query,
        common_sample_ref=rule["sample_ref"],
        object_keys=[page["observations"][0]["object_key"]],
    )
    for change, code in [
        (dict(object_keys=[]), 422),
        (dict(object_keys=["wals:unknown"]), 409),
        (dict(common_sample_ref="sample:stale"), 409),
        (dict(site_indices=[len(page["descriptive"]["sample_sites"])]), 409),
    ]:
        body = dict(title="未核实", source=dict(source, **change))
        assert client.post(url, json=body).status_code == code
    for audit in [{}, dict(base="joint", site_indices=[0]), dict(base="joint", members=["id"])]:
        body = dict(title="手选位置", rule=dict(rule, audit=audit))
        assert client.post(url, json=body).status_code == 422
    assert ok(client.get(url)) == before


def test_another_account_cannot_discover_copy_or_mount_lists(study):
    client, root, _, _, rule, c = study
    url = root + "/member-lists"
    body = dict(title="仅限本研究", rule=rule)
    ref = ok(client.post(url, json=body))["summary"]["ref"]
    other = TestClient(client.app, headers={"Origin": "http://localhost:9019"})
    try:
        other.post(
            "/api/auth/register",
            json=dict(
                username="another-researcher",
                password="isolated-foundation-test-password",
                invite_code="isolated-test-invitation",
            ),
        ).raise_for_status()
        assert other.get(url).status_code == 404
        assert other.get(url + "/" + ref).status_code == 404
        assert (
            other.get(url + "/rule-fields", params=dict(sample_ref=rule["sample_ref"])).status_code
            == 404
        )
        assert other.post(url, json=body).status_code == 404
        assert (
            other.post(
                url + "/reapply", json=dict(ref=ref, sample_ref=rule["sample_ref"])
            ).status_code
            == 404
        )
        assert (
            other.post(
                root + "/exploration/read", json=dict(variables=[c], member_list_ref=ref)
            ).status_code
            == 404
        )
    finally:
        other.close()
