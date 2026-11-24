"""Variable and subset flags reuse existing isolated source/model fixtures."""

from copy import deepcopy

import pytest

from grammosaic.data.samples.value_availability import review_value_availability
from grammosaic.modeling.methods.additive_support import collect_support
from tests.fixtures.modeling.additive import fixture, rebind, slim


def test_current_flags_keep_original_binding():
    source, catalog, _, _ = fixture()
    compact = slim(source, catalog)
    source.data_enrichment["catalog_context"] = deepcopy(catalog.header)
    new = compact.availability()
    assert new.binding.source_preparation_id == compact.header.id
    assert new.reference_languages == new.known_eligible_languages == 8
    assert len(new.pairs) == 16
    assert new.estimation_checked is False
    assert all(p.common_usable and p.contribution_eligible for p in new.pairs)
    codes = next(v.code_availability for v in new.variables if v.variable_id == "X1")
    assert codes["first"].usable is True
    assert codes["NA"].status == "source_missing" and codes["NA"].usable is False


def test_subset_requires_same_society_and_ignores_hidden_variables():
    source, catalog, spec, _ = fixture(["nominal", "continuous"])
    source.variables[1].records[8].value = None  # a's s9 lacks X1
    source.variables[2].records[0].value = None  # a's s1 lacks X2
    compact = slim(source, catalog)
    source.data_enrichment["catalog_context"] = deepcopy(catalog.header)
    reader = compact
    for ids, expected in ((["X1"], True), (["X2"], True), (["X1", "X2"], False)):
        query = {"variable_ids": ids}
        review = review_value_availability(reader, query)
        language = next(item for item in review.languages if item.language_id == "a")
        assert review.query.variable_ids == ["Y", *ids]
        assert language.eligible is expected
        assert language.inclusion == ("mixed" if expected else "lost")
        assert all(set(p.cells) == {"Y", *ids} for p in review.pairs)
        # Compare actual model sample core, without new inputs or R.
        selected_spec = rebind(spec, compact)
        selected_spec.terms = [t for t in selected_spec.terms if t.variable_id in ids]
        facts = collect_support(compact, selected_spec)
        assert review.known_eligible_languages == facts["counts"].languages
        assert (
            sum(p.contribution_eligible is True for p in review.pairs)
            == facts["counts"].contributions
        )
    offset = next(i for i, r in enumerate(compact.table.rows) if r["society_id"] == "s9")
    page = compact.page({"variable_ids": ["X1"]}, offset=offset, limit=1)
    assert page.rows[0]["society_id"] == "s9"
    assert page.rows[0]["X1__usable"] is False
    assert page.rows[0]["__language_eligible"] is True
    assert page.rows[0]["__language_inclusion"] == "mixed"
    assert "X2" not in page.rows[0] and "X2__usable" not in page.rows[0]
    assert compact.page({"variable_ids": ["X1", "X2"]}, limit=1).rows[0]["__common_usable"] is False


def test_y_only_and_no_pair_keep_language_and_zero_is_usable():
    source, catalog, _, _ = fixture(["continuous"])
    source.variables[1].records[1].value = 0.0
    for m in source.matching.societies:
        if m.language_object_key == source.population.languages[0].object_key:
            m.language_object_key = None
    reader = slim(source, catalog)
    review = reader.availability()
    unpaired = next(p for p in review.pairs if p.language_id == "a")
    assert unpaired.society_id is None
    assert unpaired.cells["Y"].usable is True
    assert unpaired.cells["X1"].status == "no_pair"
    assert unpaired.common_usable is False and unpaired.contribution_eligible is False
    zero = next(p for p in review.pairs if p.society_id == "s2")
    assert zero.cells["X1"].usable is True
    y_only = reader.availability({"variable_ids": []})
    assert y_only.selected_x_ids == [] and y_only.query.variable_ids == ["Y"]
    assert all(p.common_usable is True and p.contribution_eligible is None for p in y_only.pairs)
    assert all(
        item.eligible is None and item.inclusion == "not_applicable" for item in y_only.languages
    )
    assert all(r["Y__usable"] is True for r in reader.page({"variable_ids": []}).rows)
    assert "s1" not in {p.society_id for p in y_only.pairs}


def test_unselected_duplicate_does_not_block_selected_subset():
    source, catalog, _, _ = fixture(["nominal", "continuous"])
    source.variables[2].records.append(
        source.variables[2].records[0].model_copy(update={"id": "extra-original"})
    )
    reader = slim(source, catalog)
    selected = reader.availability({"variable_ids": ["X1"]})
    assert all(p.contribution_eligible is True for p in selected.pairs)
    both = reader.availability()
    conflict = next(p for p in both.pairs if p.society_id == "s1")
    assert conflict.cells["X2"].status == "multiple_original_observations"
    assert conflict.cells["X2"].usable is None
    assert conflict.common_usable is None and conflict.contribution_eligible is None
    language = next(item for item in both.languages if item.language_id == "a")
    assert language.inclusion == "unknown" and language.eligible_societies is None
    assert both.unknown_language_inclusion == 1
    offset = next(i for i, r in enumerate(reader.table.rows) if r["society_id"] == "s1")
    assert reader.page(offset=offset, limit=1).rows[0]["X2__usable"] is None
    # Source status stays source semantics; it alone cannot settle original conflicts.
    assert reader.page(offset=offset, limit=1).rows[0]["X2__status"] == "usable"


def test_value_availability_does_not_impose_optional_model_components():
    source, catalog, _, context = fixture(["nominal"])
    context[source.population.societies[0].object_key]["analysis_point"].update(
        state="unknown", latitude=None, longitude=None
    )
    # Language geography is used for display, not this model's society SPDE projection.
    context[source.population.languages[1].object_key]["analysis_point"].update(
        state="unknown", latitude=None, longitude=None
    )
    reader = slim(source, catalog)
    review = reader.availability()
    pair = next(p for p in review.pairs if p.society_id == "s1")
    assert pair.common_usable is True and pair.contribution_eligible is True
    assert pair.reasons == []
    language = next(item for item in review.languages if item.language_id == "a")
    assert language.inclusion == "retained"
    other = next(item for item in review.languages if item.language_id == "b")
    assert other.inclusion == "retained" and other.eligible is True


def test_scope_and_bad_variable_requests_are_explicit():
    source, catalog, _, _ = fixture(["nominal"])
    reader = slim(source, catalog)
    empty = reader.availability({"scope": {"society_areas": []}})
    assert empty.pairs == [] and empty.languages == []
    assert empty.reference_languages == 8
    for query in (
        {"variable_ids": ["unknown"]},
        {"variable_ids": ["X1", "X1"]},
        {"scope": {"family_roots": ["unknown"]}},
    ):
        with pytest.raises(ValueError, match="Unknown"):
            reader.availability(query)
