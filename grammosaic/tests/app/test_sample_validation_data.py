from dataclasses import replace
from uuid import uuid4

import pytest

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research.pairing_scenarios import evaluate_scenario
from grammosaic.research.sample_validation import sensitivity
from grammosaic.research.sample_validation_data import (
    masking_rows,
    measurement_signature,
    read_sample_validation_data,
    resolve_column,
    sensitivity_rows,
)
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample, setup_study


def test_frozen_paired_validation_replays_exact_subset(foundation_app):
    target, predictor = "grambank:GB079", "dplace:SCCS787"
    service, owner, study, ref = saved_sample(foundation_app, [target, predictor])
    full = read_sample_validation_data(service, owner, study, sample_ref=ref)
    scenario = evaluate_scenario(service, owner, study, {"sample_ref": ref, "exact_only": True})
    exact = read_sample_validation_data(
        service, owner, study, sample_ref=ref + "/exact_glottocode", weighting="equal_language"
    )
    replay = read_sample_validation_data(
        service, owner, study, scenario_ref=scenario["scenario_ref"], weighting="equal_language"
    )
    compact = read_sample_validation_data(
        service,
        owner,
        study,
        scenario_ref=scenario["scenario_ref"],
        weighting="equal_language",
        include_observations=False,
    )
    assert len(full.rows) == 74
    assert len(exact.rows) == len(replay.rows) == 62
    assert sensitivity_rows(exact, target, predictor) == sensitivity_rows(replay, target, predictor)
    assert sensitivity_rows(compact, target, predictor) == sensitivity_rows(
        replay, target, predictor
    )
    assert compact.membership == replay.membership
    assert compact.selection == replay.selection
    assert "lineage" not in compact.rows[0]
    assert all(row["unit_key"] == row["society_id"] for row in full.rows)
    assert all(row["observation_keys"][target] for row in full.rows)
    assert all(row["areas"][target][1]["object_key"] == row["language_id"] for row in full.rows)
    assert all(row["areas"][predictor][1]["object_key"] == row["society_id"] for row in full.rows)
    assert all(row["family_source"]["object_key"] == row["language_id"] for row in full.rows)
    with pytest.raises(NotFoundError):
        read_sample_validation_data(service, "other-owner", study, sample_ref=ref)


def test_masking_language_sample_has_frozen_original_area_and_lineage(foundation_app):
    target, predictor = "grambank:GB079", "grambank:GB080"
    service, owner, study, ref = saved_sample(foundation_app, [target, predictor])
    data = read_sample_validation_data(service, owner, study, sample_ref=ref)
    rows = masking_rows(data, target, [predictor])
    assert len(rows) == len(data.rows) > 1000
    assert len({row["unit_id"] for row in rows}) == len(rows)
    assert {row["area"] for row in rows} - {None}
    assert {row["family"] for row in rows} - {None}
    with pytest.raises(InvalidInputError, match="reuse"):
        masking_rows(data, target, [target])

    original = data.rows[0]
    same = replace(data, rows=[original, original.copy()])
    assert len(masking_rows(same, target, [predictor])) == 1
    edited = {**original, "values": {**original["values"], predictor: "discordant"}}
    with pytest.raises(InvalidInputError, match="conflicting predictor"):
        masking_rows(replace(data, rows=[original, edited]), target, [predictor])
    leaked = {
        **original,
        "observation_keys": {
            **original["observation_keys"],
            predictor: original["observation_keys"][target],
        },
    }
    with pytest.raises(InvalidInputError, match="derives from or repeats"):
        masking_rows(replace(data, rows=[leaked]), target, [predictor])
    unresolved = {
        **original,
        "family": None,
        "areas": {**original["areas"], target: (None, None)},
    }
    (row,) = masking_rows(replace(data, rows=[unresolved]), target, [predictor])
    assert row["family"] is row["area"] is None


def test_adopted_selection_retains_reading_across_independent_scope(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB079", "grambank:GB080"]
    study, root, owner, materials = setup_study(client, service, columns)

    def read(material_ids):
        response = client.post(
            root + "/exploration/read",
            json={"variables": material_ids},
        )
        response.raise_for_status()
        return read_sample_validation_data(
            service, owner, study, sample_ref=response.json()["descriptive"]["sample_ref"]
        )

    original_ids = [materials[col]["id"] for col in columns]
    full = read(original_ids)
    scope = {"kind": "language", "family_roots": ["aust1307"]}
    response = client.post(
        root + "/materials/scope",
        json={
            "operation_id": str(uuid4()),
            "material_ids": original_ids,
            "scope": scope,
            "save_as_new": True,
        },
    )
    assert response.is_success, response.text
    scoped_ids = [m["id"] for m in response.json()["materials"]]
    scoped_target = next(
        m for m in response.json()["materials"] if m["measurement"]["id"] == columns[0]
    )
    response = client.post(
        root + "/materials/categories",
        json={
            "operation_id": str(uuid4()),
            "material_id": scoped_target["id"],
            "included_codes": ["GB079-1"],
        },
    )
    assert response.is_success, response.text
    restricted = read(scoped_ids)
    assert restricted.sample_ref != full.sample_ref
    assert len(full.rows) > len(restricted.rows)
    assert set(original_ids).isdisjoint(scoped_ids)
    for measurement in columns:
        col = resolve_column(full, measurement)
        scoped_col = resolve_column(restricted, measurement)
        assert col == materials[measurement]["id"]
        assert restricted.columns[scoped_col]["scope"]["family_roots"] == scope["family_roots"]
        assert measurement_signature(full.columns[col]) == measurement_signature(
            restricted.columns[scoped_col]
        )

    def identity(row, data):
        return {m: row["observation_keys"][resolve_column(data, m)] for m in columns}

    by_key = {row["unit_key"]: identity(row, full) for row in full.rows}
    assert restricted.rows
    assert all(by_key[row["unit_key"]] == identity(row, restricted) for row in restricted.rows)
    selected = resolve_column(restricted, columns[0])
    assert restricted.columns[selected]["included_codes"] == ["GB079-1"]
    assert {row["values"][selected] for row in restricted.rows} == {"GB079-1"}

    comparison = sensitivity(
        service,
        owner,
        study,
        {
            "question": "Does the proportion change under this frozen selection?",
            "baseline": {"label": "all", "sample_ref": full.sample_ref},
            "alternatives": [{"label": "selected", "sample_ref": restricted.sample_ref}],
            "target_column": resolve_column(full, columns[0]),
            "category": "GB079-1",
            "bootstrap_replicates": 0,
        },
    )
    selected = comparison["alternatives"]["selected"]
    assert selected["support_counts"]["shared"] == len(restricted.rows)
    assert selected["support_counts"]["baseline_only"] == len(full.rows) - len(restricted.rows)
    assert selected["decomposition"]["membership_delta"] == pytest.approx(selected["delta"])
