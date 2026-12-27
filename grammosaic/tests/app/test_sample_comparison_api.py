import pytest

from grammosaic.data.exploration.sample_comparison import compare_samples
from grammosaic.errors import InvalidInputError
from grammosaic.research.common_samples import materialize
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_sample_comparison_http_uses_shared_reader_and_explicit_pairing(clients, monkeypatch):
    from grammosaic.data.exploration.sample_comparison import SampleComparison

    client, _, _ = clients
    rid = create(client)["id"]
    counts = dict(
        candidate_units=1,
        common_units=1,
        language_count=1,
        society_count=0,
        contribution_count=1,
        total_weight=1,
    )
    support = dict(
        read_assets_id="assets",
        sample_variables=["m"],
        matching=None,
        counts=counts,
    )
    value = SampleComparison(
        read_assets_id="assets",
        basis="language_equal",
        left=support,
        right=support,
        counts=dict(left=1, right=1, shared=1, left_only=0, right_only=0, shared_weight_changes=0),
        shared=[
            dict(
                identity=dict(language_key="l", society_key=None, object_keys=["l"]),
                left_weight=1,
                right_weight=1,
                weight_difference=0,
                left_reasons={},
                right_reasons={},
            )
        ],
        left_only=[],
        right_only=[],
    )
    calls = []

    def read(service, owner, research_id, left, right):
        # The actual shared reader authorizes the research before material reads.
        service.get(owner, research_id)
        calls.append((research_id, left.matching_language_source, right.variables))
        return value

    monkeypatch.setattr("grammosaic.research.sample_comparison.compare_explorations", read)
    response = client.post(
        f"/api/researches/{rid}/exploration/compare",
        json={
            "left": {"variables": ["m"], "matching_language_source": "wals"},
            "right": {"variables": ["n"]},
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["shared"][0]["identity"]["object_keys"] == ["l"]
    assert calls == [(rid, "wals", ["n"])]


def test_compare_original_languages_across_column_sets_in_both_directions(foundation_app):
    client, service = foundation_app
    variables = ["wals:81A", "grambank:GB059", "wals:83A"]
    study, root, owner, materials = setup_study(client, service, variables)
    wals, grambank, other = [materials[v]["id"] for v in variables]
    joint = [wals, grambank]
    frozen = client.post(root + "/exploration/read", json={"variables": joint, "limit": 1})
    frozen.raise_for_status()
    ref = frozen.json()["descriptive"]["sample_ref"]
    originals = [m["object_keys"] for m in materialize(service, owner, study, ref)["members"]]
    assert len(originals) == 752

    def compare(left, right):
        response = client.post(
            root + "/exploration/compare",
            json={"left": {"variables": left}, "right": {"variables": right}},
        )
        response.raise_for_status()
        return response.json()

    for column, size in [(wals, 1376), (grambank, 2031)]:
        forward = compare([column], joint)
        reverse = compare(joint[::-1], [column])
        assert forward["counts"] == {
            "left": size,
            "right": 752,
            "shared": 752,
            "left_only": size - 752,
            "right_only": 0,
            "shared_weight_changes": 0,
        }
        assert reverse["shared"] == forward["shared"]
        assert {
            r["identity"]["language_key"]: r["identity"]["object_keys"] for r in forward["shared"]
        } == {keys[column]: sorted(keys.values()) for keys in originals}
        losses = {r["identity"]["language_key"]: r["right_reasons"] for r in forward["left_only"]}
        assert losses == {
            r["identity"]["language_key"]: r["left_reasons"] for r in reverse["right_only"]
        }
        assert all(reasons and "__sample__" not in reasons for reasons in losses.values())
        assert any("ambiguous_language_identity" in reasons.values() for reasons in losses.values())

    # Two independently selected libraries have no shared original object namespace.
    assert compare([wals], [grambank])["counts"]["shared"] == 0
    same_source = compare([wals], [other])
    assert same_source["counts"]["shared"] == 1369
    assert len({r["identity"]["language_key"] for r in same_source["shared"]}) == 1369


def test_compare_retains_each_frozen_pairing_and_reweights_the_remaining_societies(foundation_app):
    client, service = foundation_app
    ids = ["grambank:GB059", "dplace:EA066"]
    _, root, _, materials = setup_study(client, service, ids)
    columns = [materials[v]["id"] for v in ids]

    def post(path, **body):
        response = client.post(root + path, json=body)
        response.raise_for_status()
        return response.json()

    original = post("/exploration/read", variables=columns, limit=1)["descriptive"]
    ref = original["sample_ref"]
    withheld = "dplace:dplace-dataset-ea:Nd34"
    alternative = post(
        "/samples/pairing/compare",
        sample_ref=ref,
        changes=[dict(society_key=withheld, language_key=None, basis="Withhold one assignment.")],
    )
    current = {"sample_ref": ref}
    trial = {**current, "scenario_ref": alternative["scenario_ref"]}
    result = post(
        "/exploration/compare",
        left={"variables": columns, "pairing_from": current},
        right={"variables": columns, "pairing_from": trial},
    )
    left, right = result["left"]["matching"], result["right"]["matching"]
    assert left["reused_from"]["sample_ref"] == ref and right["reused_from"] == trial
    assert left["table_ref"] == original["matching"]["table_ref"] != right["table_ref"]
    assert result["counts"] == dict(
        left=611, right=610, shared=610, left_only=1, right_only=0, shared_weight_changes=16
    )
    (removed,) = result["left_only"]
    assert removed["identity"]["society_key"] == withheld
    assert removed["right_reasons"]["__link__"] == "withheld_assignment"
    changed = [r for r in result["shared"] if r["weight_difference"]]
    assert all((r["left_weight"], r["right_weight"]) == (1 / 17, 1 / 16) for r in changed)


def _sample(source, keys, *, paired=False):
    return dict(
        basis="language_equal_paired" if paired else "language_equal",
        sample_variables=["x"],
        matching=dict(
            language_source=source,
            society_collection_id="test",
            matching_id="table",
            population_id="population",
            selection="explicit",
        )
        if paired
        else None,
        object_sources={key: source for key in keys},
        sample_sites=[
            dict(
                language_key=key,
                society_key="s" if paired else None,
                object_keys=[key, "s"] if paired else [key],
                common_usable=True,
                reasons={},
                weight=1,
            )
            for key in keys
        ],
        counts=dict(
            candidate_units=len(keys),
            common_units=len(keys),
            language_count=len(keys),
            society_count=int(paired),
            contribution_count=len(keys),
            total_weight=len(keys),
        ),
    )


@pytest.mark.parametrize("paired", [False, True])
def test_same_local_id_is_not_evidence_of_shared_objects_or_fixed_pairs(paired):
    one = _sample("grambank", ["0"], paired=paired)
    other = _sample("wals", ["0"], paired=paired)
    assert compare_samples(one, one).counts.shared == 1
    result = compare_samples(one, other)
    assert result.counts.shared == 0
    assert result.counts.left_only == result.counts.right_only == 1
    if paired:
        assert result.left_only[0].right_reasons == {"__sample__": "different_fixed_pair"}


def test_projection_cannot_merge_two_originals_in_the_same_source():
    one = _sample("wals", ["a", "b"])
    joint = _sample("wals", ["a", "b"])
    joint["object_sources"]["g"] = "grambank"
    candidate = joint["sample_sites"][0]
    candidate.update(language_key="common-code", object_keys=["a", "b", "g"])
    joint["sample_sites"] = [candidate]
    with pytest.raises(InvalidInputError, match="several objects"):
        compare_samples(one, joint)
    candidate.update(common_usable=None, reasons={"x": "ambiguous_language_identity"})
    result = compare_samples(one, joint)
    assert result.counts.shared == 0 and result.counts.left_only == 2
    assert all(row.right_reasons == candidate["reasons"] for row in result.left_only)


def test_saved_sites_use_all_shared_source_keys_without_an_inferred_language_match():
    def saved(*keys):
        sample = _sample("wals", ["wals:a"])
        del sample["object_sources"]
        sample["sample_sites"][0].update(language_key="shared-code", object_keys=list(keys))
        return sample

    joint = saved("wals:a", "grambank:g")
    assert compare_samples(joint, saved("wals:a")).counts.shared == 1
    assert compare_samples(joint, saved("grambank:g", "wals:a")).counts.shared == 1
    assert compare_samples(joint, saved("grambank:g", "wals:b")).counts.shared == 0
