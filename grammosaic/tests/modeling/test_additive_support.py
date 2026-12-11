"""Frozen-original shared support; no R, real preparation or numerical fit."""

from copy import deepcopy

import numpy as np
import pytest

from grammosaic.modeling.methods import additive_service as service
from grammosaic.modeling.methods.additive_support import collect_support, review_support
from grammosaic.modeling.methods.model_construction import NaturalScale
from tests.fixtures.modeling.additive import COMBINATIONS, fixture, prepared, reader_and_spec


def test_scope_uses_language_identity_and_fixed_society_area_pairs():
    source, catalog, spec, context = fixture(["continuous"])
    selected_codes = []
    for index, language in enumerate(source.population.languages):
        obj = context[language.object_key]
        obj["glottocode"] = f"lang{index:04d}"
        obj["classification"]["language_classification_root_code"] = "F" if index < 6 else "G"
        if index in (1, 3, 5):
            selected_codes.append(obj["glottocode"])
    # Society glottocodes deliberately disagree: selection belongs to language endpoints.
    for society in source.population.societies:
        context[society.object_key]["glottocode"] = "society-code"
    spec.scope.glottocodes = selected_codes
    spec.scope.excluded_family_roots = ["G"]
    spec.scope.excluded_society_areas = ["B"]
    facts = collect_support(*prepared(source, catalog, spec))
    assert facts["counts"].languages == 3
    assert facts["counts"].contributions == 6
    assert {row["language_glottocode"] for row in facts["rows"]} == set(selected_codes)
    assert {row["society_area_label"] for row in facts["rows"]} == {"A"}
    assert all(row["weight"] == 0.5 for row in facts["rows"])


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("glottocodes", ["absent"], "no_complete_records"),
        ("excluded_family_roots", ["absent"], "unknown_group"),
        ("excluded_society_areas", ["absent"], "unknown_group"),
        ("glottocodes", [], "no_complete_records"),
    ],
)
def test_extended_scope_rejects_unknown_keys_and_keeps_empty_language_selection(field, value, code):
    reader, spec = reader_and_spec(["continuous"])
    setattr(spec.scope, field, value)
    review = review_support(reader, spec)
    assert review.status == "blocked"
    assert review.issues[0].code == code


@pytest.mark.parametrize("kinds", COMBINATIONS)
def test_true_shared_support_all_combinations_no_r_and_separate_review_identity(
    kinds, monkeypatch, tmp_path
):
    monkeypatch.setattr(
        service.storage, "run_r", lambda *a, **k: pytest.fail("Review cannot run R")
    )
    reader, spec = reader_and_spec(kinds)
    review = review_support(reader, spec)
    facts = collect_support(reader, spec)
    assert review.status == "supported"
    assert review.counts == facts["counts"]
    assert len(review.terms) == len(kinds)
    assert review.counts.languages == 8 and review.counts.contributions == 16
    assert review.counts.weight_sum == 8
    assert review.input_id is None and review.numerical_input_created is False
    assert review.checks.exhaustive_within_support_checks
    assert "spde_mesh_and_projection" in review.checks.not_checked
    assert review_support(reader, spec).review_id == review.review_id
    assert list(tmp_path.iterdir()) == []
    assert all(
        sum(r["weight"] for r in facts["rows"] if r["language_object_key"] == key) == 1
        for key in {r["language_object_key"] for r in facts["rows"]}
    )


def test_joint_exclusions_reweights_then_scales_and_retains_all_missing_reasons(tmp_path):
    from grammosaic.modeling.methods.sample_formation import (
        MEMBERSHIP_FILE, SampleFormationSummary, read_membership_page
    )

    source, catalog, spec, _ = fixture(["nominal", "continuous", "continuous"])
    source.variables[1].records[0].value = "missing data"
    source.variables[1].records[0].code = "NA"
    source.rows[0]["X1"] = "missing data"
    source.variables[2].records[0].value = None
    source.rows[0]["X2"] = None
    reader, spec = prepared(source, catalog, spec)
    facts = collect_support(reader, spec)
    assert facts["counts"].contributions == 15
    assert facts["counts"].all_missing_reasons == {"X1:source_missing": 1, "X2:undetermined": 1}
    assert sorted({r["weight"] for r in facts["rows"]}) == [1 / 2, 1]
    term = next(t for t in facts["terms"] if t.variable_id == "X2")
    weights = np.array([r["weight"] for r in facts["rows"]])
    values = np.array([r["values"]["X2"] for r in facts["rows"]])
    expected = weights @ values / weights.sum()
    assert term.resolved_scale.reference == pytest.approx(expected)
    assert term.resolved_scale.amount == pytest.approx(
        np.sqrt(weights @ ((values - expected) ** 2) / weights.sum())
    )
    assert sum(p.language_weight for p in term.distribution.points) == pytest.approx(8)
    n = len(facts["rows"])
    bm = dict(shape=[n, 1], entries=[(i, 0, 1.0) for i in range(n)], method="synthetic")
    metadata = service._freeze_files(tmp_path, reader, facts, bm, {})
    stages = metadata["sample_formation"]["stages"]
    assert [(stage["stage"], stage["count"]) for stage in stages] == [
        ("wide_rows", 16), ("candidates", 16), ("included", 15)
    ]
    assert stages[1]["exclusion_counts"] == facts["counts"].all_missing_reasons
    assert stages[2]["total_weight"] == 8
    members = {
        stage: [
            row.model_dump(mode="json")
            for row in read_membership_page(
                tmp_path / MEMBERSHIP_FILE,
                input_id="synthetic",
                summary=SampleFormationSummary.model_validate(metadata["sample_formation"]),
                stage=stage,
                offset=0,
                limit=20,
            ).rows
        ]
        for stage in ("candidates", "included")
    }
    excluded = next(row for row in members["candidates"] if row["exclusions"])
    assert excluded["original_society_id"] == "s1"
    assert excluded["weight"] is None
    assert excluded["exclusions"] == [
        {"variable_id": "X1", "reason": "source_missing"},
        {"variable_id": "X2", "reason": "undetermined"},
    ]
    surviving = [
        row for row in members["included"]
        if row["language_object_key"] == excluded["language_object_key"]
    ]
    assert len(surviving) == 1 and surviving[0]["weight"] == 1
    for row in members["included"]:
        [origin] = row["origin_rows"]
        assert reader.read_location(origin)["row_id"] in row["wide_record_ids"]


@pytest.mark.parametrize(
    "case,code",
    [
        ("empty", "no_complete_records"),
        ("collection", "society_collection_conflict"),
        ("duplicate", "multiple_original_observations"),
        ("order", "ordinal_order_unset"),
        ("constant", "zero_variance"),
        ("collinear", "fixed_design_rank_deficient"),
        ("source_type", "source_type_conflict"),
    ],
)
def test_public_rejections_actionable_and_checked_range(case, code):
    source, catalog, spec, _ = fixture(["ordinal", "continuous", "continuous"])
    if case == "empty":
        spec.scope.society_areas = []
    elif case == "collection":
        spec.society_collection_id = "other"
    elif case == "duplicate":
        copy = (
            source.variables[2]
            .records[0]
            .model_copy(deep=True, update={"id": "another-observation"})
        )
        source.variables[2].records.append(copy)
    elif case == "order":
        spec.terms[0].ordered_code_ids = spec.terms[0].order_source = None
    elif case == "constant":
        for row, obs in zip(source.rows, source.variables[2].records, strict=True):
            row["X2"] = obs.value = 1.0
    elif case == "collinear":
        for row, obs in zip(source.rows, source.variables[3].records, strict=True):
            row["X3"] = obs.value = row["X2"]
    elif case == "source_type":
        spec.terms[1].source_declared_type = "nominal"
    review = review_support(*prepared(source, catalog, spec))
    assert review.status == "blocked" and review.issues[0].code == code
    assert review.issues[0].next_actions
    assert review.input_id is None
    if case in {"empty", "order", "constant", "collinear"}:
        assert review.counts is not None and review.checks.scanned_wide_rows == 16
    if case == "collinear":
        assert review.design.additional_nullity == 1
        assert any(not contrast.identified_by_fixed_design for contrast in review.planned_contrasts)
    if case == "duplicate":
        assert (
            0 < review.checks.scanned_wide_rows <= review.checks.total_wide_rows
            and review.issues[0].locations
        )
    if case == "source_type":
        assert review.issues[0].locations[0].pointer == "/measurements/X2"


def test_numeric_measurement_decoding_retains_original_string_and_never_category_code():
    reader, spec = reader_and_spec(["continuous"], numeric_strings=True)
    facts = collect_support(reader, spec)
    row = facts["rows"][0]
    assert isinstance(row["original_cells"]["X1"]["value"], float)
    assert row["original_cells"]["X1"]["numeric_value"] == row["values"]["X1"]
    spec.terms[0].source_declared_type = "continuous"
    from grammosaic.data.measurements.models import Category
    from grammosaic.data.measurements.semantics import default_interpretation

    source, catalog, spec, _ = fixture(["continuous"], numeric_strings=True)
    source.variables[1].description.value_domain.categories = [
        Category(code="1", label="One category")
    ]
    source.variables[1].interpretations = [default_interpretation(source.variables[1].description)]
    reader, spec = prepared(source, catalog, spec)
    review = review_support(reader, spec)
    assert review.issues[0].code == "continuous_measurement_required"


def test_continuous_original_special_codes_remain_missing_not_categories_or_numbers():
    from grammosaic.data.measurements.models import Category
    from grammosaic.data.measurements.semantics import default_interpretation

    source, catalog, spec, _ = fixture(["continuous"])
    card = source.variables[1].description
    card.value_domain.categories = [
        Category(code="NA", label="missing data", description="missing data")
    ]
    source.variables[1].interpretations = [default_interpretation(card)]
    source.variables[1].records[0].value = "missing data"
    source.variables[1].records[0].code = "NA"
    source.rows[0]["X1"] = "missing data"
    facts = collect_support(*prepared(source, catalog, spec))
    assert facts["counts"].contributions == 15
    assert facts["counts"].all_missing_reasons == {"X1:source_missing": 1}


def test_deduplicate_expansion_retains_original_rows_and_does_not_change_weights():
    source, catalog, spec, _ = fixture(["nominal"])
    reader, spec = prepared(source, catalog, spec)
    duplicate = deepcopy(reader.source.rows[0])
    duplicate["record_id"] = "expanded-copy"
    reader.source.rows.append(duplicate)
    facts = collect_support(reader, spec)
    assert facts["counts"].contributions == 16
    assert facts["counts"].wide_exclusions["duplicate_expansion"] == 1
    row = facts["rows"][0]
    assert len(row["wide_locations"]) == len(row["wide_record_ids"]) == 2
    assert row["weight"] == 1 / 2


def test_natural_scale_is_explicit_common_distribution_remains_original_units():
    reader, spec = reader_and_spec(["continuous"])
    spec.terms[0].scale = NaturalScale(reference=10.0, amount=2.0, unit="units")
    facts = collect_support(reader, spec)
    assert facts["terms"][0].resolved_scale.amount == 2
    assert facts["preview"].planned_contrasts[0]["original_delta"] == 2
    assert facts["terms"][0].distribution.mean != 10


def test_undefined_saved_measurement_is_excluded_with_its_actual_status():
    reader, spec = reader_and_spec(["continuous"])
    unavailable = reader.source.rows[0]
    unavailable["X1"] = None
    unavailable["X1__status"] = "transform_undefined"
    unavailable["X1__transform_reason"] = "outside_saved_measurement_scope"
    facts = collect_support(reader, spec)
    assert facts["counts"].contributions == 15
    assert facts["counts"].all_missing_reasons == {"X1:transform_undefined": 1}
    assert all(
        row["society_object_key"] != unavailable["society_object_key"] for row in facts["rows"]
    )
