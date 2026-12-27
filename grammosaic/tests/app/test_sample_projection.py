"""An overlap follows the original objects in each intended use, not join labels."""

from grammosaic.research.common_samples import materialize
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def test_project_common_languages_back_to_each_adopted_source(foundation_app):
    client, service = foundation_app
    variables = ["wals:81A", "grambank:GB059", "wals:83A"]
    study, root, owner, materials = setup_study(client, service, variables)
    first, second, third = [materials[v]["id"] for v in variables]

    def compare(left, right, common, sizes):
        uses = [{"label": str(i), "material_ids": [m]} for i, m in enumerate([left, right])]
        saved = client.post(root + "/samples/form", json={"mode": "freeze", "uses": uses})
        assert saved.is_success, saved.text
        result = saved.json()
        assert result["joint"]["members"] == common

        def members(scope):
            return materialize(service, owner, study, scope["sample_ref"], weighting="members")[
                "members"
            ]

        joint = members(result["joint"])
        for use, size in zip(result["uses"], sizes, strict=True):
            column = use["columns"][0]
            projected = {row["object_keys"][column] for row in joint}
            own = {row["language_key"] for row in members(use)}
            assert len(projected) == common and projected <= own and len(own) == size
            assert use["relative_to_joint"] == {
                "comparison": "same_unit",
                "retained": common,
                "only_in_use": size - common,
                "only_in_joint": 0,
                "retained_reweighted": 0,
            }

    compare(first, second, 752, (1376, 2031))
    compare(first, third, 1369, (1376, 1518))


def test_matching_and_collection_options_cannot_disappear_in_single_domain(foundation_app):
    client, service = foundation_app
    variables = ["wals:81A", "grambank:GB059", "dplace:EA066"]
    _, root, _, materials = setup_study(client, service, variables)
    first, second, society = [materials[v]["id"] for v in variables]
    uses = [{"label": "language", "material_ids": [second]}]
    for options in (
        {"matching_language_source": "wals"},
        {"society_collection_id": "typo"},
        {"society_collection_id": "dplace-dataset-ea"},
    ):
        resp = client.post(root + "/samples/form", json={"uses": uses, **options})
        assert resp.status_code in (400, 422), resp.text[:180]
    read = root + "/data-connections/read"
    query = {"kind": "coverage", "measurement_ids": [variables[1]]}
    assert client.post(read, json={**query, "society_collection_id": "typo"}).status_code in (
        400,
        422,
    )
    actual = []
    for source in ["grambank", "wals"]:
        design = client.post(
            root + "/samples/form",
            json={
                "matching_language_source": source,
                "uses": [{"label": "all", "material_ids": [first, second, society]}],
            },
        )
        assert design.is_success, design.text[:220]
        scope = design.json()["joint"]
        assert scope["matching_source"] == source
        actual.append(scope["members"])
        coverage = client.post(
            read, json={"kind": "coverage", "measurement_ids": variables, "language_source": source}
        )
        assert coverage.is_success, coverage.text[:220]
        joint = coverage.json()["summary"]["matched_sample"]
        assert joint["matching"]["language_source"] == source
        assert joint["common_units"] == scope["members"]
    assert actual == [311, 310]
