"""A real two-source study can be frozen, corrected and reopened without fitting."""

import json
from collections import defaultdict

import pytest

from grammosaic.research import common_samples as samples
from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def test_language_contributions_keep_original_pairs_and_measurements(
    foundation_app, tmp_path, monkeypatch
):
    client, service = foundation_app
    rid, root, owner, materials = setup_study(client, service, ["grambank:GB059", "dplace:EA066"])
    columns = [x["id"] for x in materials.values()]
    body = {
        "mode": "freeze",
        "weighting": "equal_language",
        "uses": [{"label": "All pairs", "material_ids": columns}],
    }
    response = client.post(root + "/samples/form", json=body)
    assert response.status_code == 200, response.text
    design = response.json()
    joint = design["joint"]
    assert joint["members"] == 611
    ref = joint["sample_ref"]
    pair_weights = defaultdict(float)
    pairs = {}
    for offset in range(0, 611, 50):
        page = client.post(
            root + "/samples/read",
            json={
                "sample_ref": ref,
                "view": "members",
                "offset": offset,
                "limit": 50,
                "weighting": "equal_language",
            },
        )
        page.raise_for_status()
        for row in page.json()["members"]:
            a, b = row["language_key"], row["society_key"]
            pairs[a, b] = row["weight"]
            pair_weights[a] += row["weight"]
            assert set(row["source_positions"]) == set(columns)
    assert len(pair_weights) == 507 and len(pairs) == 611
    assert all(v == pytest.approx(1) for v in pair_weights.values())
    assert set(samples.member_sources(service, owner, rid, ref, row)) == set(columns)

    material = materials["grambank:GB059"]
    endpoint = root + f"/materials/{material['id']}/interpretation"
    reading = client.get(endpoint).json()
    changed = client.put(
        endpoint,
        json=dict(
            measurement=reading["measurement_ref"],
            expected_interpretations=reading["interpretation_refs"],
            statement="Expert excludes category 1 in a subsequent question",
            basis="Synthetic correction",
            category_rules=[
                dict(
                    code="GB059-1",
                    semantic="not_applicable",
                    support="project_interpreted",
                    basis="Test",
                )
            ],
        ),
    )
    changed.raise_for_status()

    changed = client.post(root + "/samples/form", json=body)
    changed.raise_for_status()
    assert changed.json()["joint"]["members"] < 611
    monkeypatch.setattr(
        type(service.evidence.foundation), "open", lambda *_: pytest.fail("Live source reread")
    )
    saved = client.post(
        root + "/samples/form", json={"mode": "read", "design_ref": design["design_ref"]}
    )
    assert saved.json() == design
    mount = CommonSampleInput(**joint["mount"])
    resolve_files(service, owner, rid, [mount], tmp_path / "frozen")
    data = json.loads((tmp_path / "frozen" / mount.name).read_bytes())
    assert {(m["language_key"], m["society_key"]): m["weight"] for m in data["members"]} == pairs
    assert set(samples.member_sources(service, owner, rid, ref, row)) == set(columns)


def test_cross_source_society_population_is_shared(foundation_app):
    client, service = foundation_app
    rid, root, owner, materials = setup_study(
        client, service, ["grambank:GB059", "dplace:EA066", "dplace:BirdRichness"]
    )
    body = {
        "mode": "freeze",
        "uses": [
            {
                "label": name,
                "material_ids": [materials[key]["id"] for key in ["grambank:GB059", name]],
            }
            for name in ("dplace:EA066", "dplace:BirdRichness")
        ],
    }
    response = client.post(root + "/samples/form", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["society_collection_basis"] == "only_shared_source_population"
    sample = response.json()["joint"]
    assert 0 < sample["members"] <= 611
    detail = client.post(root + "/samples/read", json={"sample_ref": sample["sample_ref"]}).json()
    assert detail["selection"]["society_collection_id"] == "dplace-dataset-ea"


def test_shared_collection_is_structural_not_the_set_of_complete_cases():
    from types import SimpleNamespace

    from grammosaic.errors import InvalidInputError, SocietyCollectionRequiredError
    from grammosaic.research.material_description import _shared_collection

    def domain(*keys):
        return SimpleNamespace(unit="original_society_record", source_collections=keys)

    a = domain("one", "two", "three")
    b = domain("two", "four")
    assert _shared_collection([a, b]) == _shared_collection([b, a]) == "two"
    with pytest.raises(SocietyCollectionRequiredError) as exc:
        _shared_collection([a, domain("two", "three", "four")])
    assert [c["id"] for c in exc.value.collections] == ["three", "two"]
    with pytest.raises(InvalidInputError, match="没有共同"):
        _shared_collection([domain("one"), domain("two")])
