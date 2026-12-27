from copy import deepcopy

import pytest

from grammosaic.data.observation_units import LANGUAGE, SOCIETY
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research import imputation_population as population
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample


def test_frozen_grambank_uses_observed_and_missing_denominators(foundation_app):
    target, predictor = "grambank:GB079", "grambank:GB080"
    service, owner, study, ref = saved_sample(foundation_app, [target, predictor])
    result = population.read_imputation_population(
        service, owner, study, sample_ref=ref, target_column=target, predictor_columns=[predictor]
    )
    assert result.summary["target_missing_by_status"] == {"no_observation": 154, "unknown": 140}
    coverage = result.summary["auxiliary_coverage"][result.predictors[0]]
    assert result.summary["eligible"] == 2467
    assert result.summary["target_observed"] == 2173
    assert result.summary["target_missing"] == 294
    assert sum(unit["status"] == "unknown" for unit in result.details["units"]) == 140
    assert any(unit["label"] and unit["glottocode"] for unit in result.details["units"])
    assert result.summary["complete_sample_members"] < len(result.rows)
    assert coverage["observed"]["denominator"] == result.summary["target_observed"]
    assert coverage["missing"]["denominator"] == result.summary["target_missing"]
    assert 0 < coverage["missing"]["available"] < coverage["missing"]["denominator"]
    assert len(result.rows) == len({row["unit_id"] for row in result.rows})
    assert any(row["family"] and row["area"] for row in result.rows)
    assert any(
        row["target"] is None and row["predictors"][result.predictors[0]] for row in result.rows
    )
    with pytest.raises(NotFoundError):
        population.read_imputation_population(
            service,
            "other-owner",
            study,
            sample_ref=ref,
            target_column=target,
            predictor_columns=[predictor],
        )
    with pytest.raises(InvalidInputError, match="reuse"):
        population.read_imputation_population(
            service,
            owner,
            study,
            sample_ref=ref,
            target_column=target,
            predictor_columns=[target],
        )


def test_frozen_cross_grain_support_uses_actual_correspondences(foundation_app):
    target, predictor = "grambank:GB079", "dplace:SCCS787"
    service, owner, study, ref = saved_sample(foundation_app, [target, predictor])
    results = [
        population.read_imputation_population(
            service,
            owner,
            study,
            sample_ref=ref + restriction,
            target_column=target,
            predictor_columns=[predictor],
        )
        for restriction in ("", "/exact_glottocode")
    ]
    full, exact = results
    assert len(full.rows) == len(exact.rows) > 1000
    column = full.predictors[0]
    assert full.summary["auxiliary_coverage"][column]["observed"]["available"] >= 60
    assert (
        exact.summary["auxiliary_coverage"][column]["observed"]["available"]
        < (full.summary["auxiliary_coverage"][column]["observed"]["available"])
    )
    assert full.summary["auxiliary_coverage"][column]["observed"]["reasons"]["no_matching_key"] > 0
    for unit in exact.details["units"]:
        entry = unit["auxiliary"][column]
        for endpoint in entry["endpoints"]:
            assert endpoint["correspondences"]
            assert all(
                link["fixed_match"]["qualification"] == "exact_glottocode"
                for link in endpoint["correspondences"]
            )


def test_frozen_cross_source_separates_identity_from_measurement_missingness(foundation_app):
    target, predictor = "grambank:GB079", "wals:81A"
    service, owner, study, ref = saved_sample(foundation_app, [target, predictor])
    result = population.read_imputation_population(
        service, owner, study, sample_ref=ref, target_column=target, predictor_columns=[predictor]
    )
    coverage = result.summary["auxiliary_coverage"][result.predictors[0]]
    for group in ("observed", "missing"):
        assert coverage[group]["available"] > 0
        reasons = coverage[group]["reasons"]
        assert reasons["ambiguous_auxiliary_identity"] > 0
        assert reasons["no_matching_key"] > 0
        assert reasons["no_observation"] > 0


def _record(object_key, value, *, status="usable", eligible=True, inputs=()):
    return dict(
        kind="derived" if inputs else "original",
        location=None,
        source={"source": object_key.partition(":")[0], "version": "1"},
        object_key=object_key,
        observation_id=object_key,
        status=status,
        value=value,
        selection_eligible=eligible,
        inputs=list(inputs),
    )


def _unit(object_key, *records, reasons=()):
    return dict(
        object_key=object_key,
        records=list(records),
        exclusions=[{"column_id": "y", "reason": why} for why in reasons],
        family_root="family",
        society_area="region",
    )


def test_exclusions_and_disagreeing_paired_auxiliaries(monkeypatch):
    observed = dict(_record("lang:obs", 0), raw_code=0)
    society_one = _record("soc:1", 1)
    society_two = _record("soc:2", 2)
    matching = [
        dict(
            id=f"pair{i}",
            language_key="lang:obs",
            society_key=f"soc:{i}",
            materials={"y": {"object_keys": ["lang:obs"]}, "x": {"object_keys": [f"soc:{i}"]}},
            actual_correspondence=True,
            fixed_match={"state": "matched", "qualification": "exact_glottocode"},
            exclusions=[],
        )
        for i in (1, 2)
    ]
    missing = _unit("lang:miss", reasons=["no_observation"])
    structural = _record("lang:struct", None, status="not_applicable")
    undefined = _record("lang:undefined", None, status="transform_undefined")
    scope = _record("lang:scope", None)
    category = dict(_record("lang:category", 3, eligible=False), raw_code=3)
    ledger = {
        ("enumerated_population", "y"): [
            _unit("lang:obs", observed),
            missing,
            _unit("lang:undefined", undefined),
            _unit("lang:category", category),
        ],
        ("source_records", "y"): [
            {**record, "exclusions": []} for record in [observed, structural, undefined, category]
        ]
        + [{**scope, "exclusions": [{"column_id": "y", "reason": "outside_material_scope"}]}],
        ("enumerated_population", "x"): [_unit("soc:1", society_one), _unit("soc:2", society_two)],
        ("source_records", "x"): [
            {**record, "exclusions": []} for record in [society_one, society_two]
        ],
        ("candidate_pairs", None): matching,
    }
    columns = {
        col: dict(measurement_id=col, definition={"id": col}, unit=grain, name=col, kind="nominal")
        for col, grain in (("y", LANGUAGE), ("x", SOCIETY))
    }
    sample = dict(
        columns=columns,
        read_assets_id="frozen",
        count=1,
        match_filter=None,
        selection={},
        matching={"matching_id": "fixed"},
        formation={
            "stages": [
                dict(stage=stage, column_id=col, count=len(rows))
                for (stage, col), rows in ledger.items()
            ]
        },
    )
    monkeypatch.setattr(population, "materialize", lambda *args, **kwargs: sample)
    monkeypatch.setattr(
        population,
        "formation_rows",
        lambda service, study, sample, stage, column: ledger[stage, column],
    )
    result = population.read_imputation_population(
        None, "test", "study", sample_ref="sample", target_column="y", predictor_columns=["x"]
    )
    assert result.summary["target_exclusion_counts"] == {
        "outside_material_scope": 1,
        "outside_category_selection": 1,
        "not_applicable": 1,
        "transform_undefined": 1,
    }
    assert [row["target"] for row in result.rows] == [None, 0]
    assert result.details["source_observed_codes"] == [0, 3]
    observed_coverage = result.summary["auxiliary_coverage"]["x"]["observed"]
    assert observed_coverage == dict(
        denominator=1,
        available=0,
        reasons={"conflicting_auxiliary_values": 1},
        evidence_on_available={"years": {}, "works": {}},
        with_correspondence=1,
    )
    assert result.summary["auxiliary_coverage"]["x"]["missing"]["reasons"] == {"no_matching_key": 1}
    assert len(result.details["units"][1]["auxiliary"]["x"]["endpoints"]) == 2

    # A second link with the same value preserves one original prediction row.
    society_two["value"] = 1
    result = population.read_imputation_population(
        None, "test", "study", sample_ref="sample", target_column="y", predictor_columns=["x"]
    )
    assert result.rows[1]["predictors"] == {"x": 1}
    assert result.summary["auxiliary_coverage"]["x"]["observed"]["available"] == 1
    assert (
        result.details["group_coverage"]["family"][0]["auxiliary_coverage"]["x"]
        == (result.summary["auxiliary_coverage"]["x"])
    )

    columns["y"]["scope"], columns["x"]["scope"] = {"year": 1900}, {"year": 2000}
    result = population.read_imputation_population(
        None, "test", "study", sample_ref="sample", target_column="y", predictor_columns=["x"]
    )
    assert result.rows[1]["predictors"] == {"x": None}
    assert result.summary["auxiliary_temporal_scope"] == {"x": "temporal_scope_mismatch"}
    assert result.summary["auxiliary_coverage"]["x"]["observed"]["reasons"] == {
        "temporal_scope_mismatch": 1
    }
    columns["x"]["scope"] = columns["y"]["scope"]

    # The target cannot leak under a different output column or observation identity.
    society_two.update(deepcopy(_record("soc:2", 1, inputs=[{**observed, "measurement_id": "y"}])))
    result = population.read_imputation_population(
        None, "test", "study", sample_ref="sample", target_column="y", predictor_columns=["x"]
    )
    assert result.rows[1]["predictors"] == {"x": None}
    assert result.summary["auxiliary_coverage"]["x"]["observed"]["reasons"] == {
        "derives_from_target_observation": 1
    }


def test_dplace_preserves_signed_years_and_does_not_reduce_ranges_to_points():
    from types import SimpleNamespace

    from grammosaic.data.exploration.formation import _observation_metadata

    for raw, year in [
        ("-621", -621),
        ("-6500", -6500),
        ("0", 0),
        ("1900", 1900),
        ("1898-1909", None),
        ("-2500-1000", None),
        ("", None),
        (None, None),
    ]:
        row = SimpleNamespace(source="dplace", raw_record={"year": raw, "main_focal_year": "1950"})
        time = _observation_metadata(row)["observation_time"]
        assert time["raw"] == raw
        assert time["year"] == year
        assert time["field"] == "year"


def test_reference_overlap_is_by_original_work_not_locator_or_list_order():
    from types import SimpleNamespace

    from grammosaic.data.exploration.formation import _observation_metadata
    from grammosaic.research.sample_validation_data import source_work_keys

    a = _observation_metadata(
        SimpleNamespace(
            source="dplace", raw_record={"source": "alpha[20-30]; beta; alpha[45]", "year": "1910"}
        )
    )
    b = _observation_metadata(
        SimpleNamespace(source="dplace", raw_record={"source": "gamma;alpha[1]"})
    )
    assert a["source_works"] == ["alpha", "beta"]
    assert a["observation_time"]["year"] == 1910
    assert set(a["source_works"]) & set(b["source_works"]) == {"alpha"}
    assert source_work_keys([a, dict(inputs=[b])]) == ["alpha", "beta", "gamma"]
    assert source_work_keys([a, dict(source_works=[])]) == []
    assert (
        _observation_metadata(SimpleNamespace(source="other", raw_record={"source": "alpha"})) == {}
    )


def test_evidence_review_shares_work_only_within_original_catalogue():
    from grammosaic.research.source_review import provenance_review, work_trace

    def rec(database="dplace", year=1800, refs=("a",)):
        return dict(
            source={"source": database, "version": "v"},
            source_works=refs,
            observation_time=dict(year=year),
        )

    a = rec()

    def check(*rest):
        return provenance_review([a], [dict(status="usable", records=[r]) for r in rest])

    assert check(rec("grambank"))["works"] == "separate_catalogues"
    assert check(rec(refs=("b",)))["works"] == "no_shared_key"
    assert check(rec(year=None, refs=())) == dict(works="undocumented", years="undocumented")
    assert check(rec(year=1820)) == dict(works="shared", years="different_years")
    assert check(rec(year=1860), rec()) == dict(works="shared", years="multiple_years")
    trace = work_trace([a, rec("grambank"), rec(refs=())])
    assert trace.status == "partial" and len(trace.names()) == 2 and not trace.validation_links()
    assert work_trace([dict(inputs=[a])]) == work_trace([a])
    assert work_trace([dict(reported_scope={"work_id": {"value": 0}})]).keys == {
        ("reported", "unspecified", "0")
    }
