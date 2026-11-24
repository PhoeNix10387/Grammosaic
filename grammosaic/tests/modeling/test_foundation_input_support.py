"""Active dependence components alone require their frozen structural evidence."""

from copy import deepcopy

import pytest

from grammosaic.modeling.methods.additive_support import collect_support
from grammosaic.modeling.methods.inclusion_core import language_states
from tests.fixtures.modeling.additive import fixture, prepared


@pytest.mark.parametrize("bm,spde", [(False, False), (True, False), (False, True)])
def test_support_only_requires_enabled_structural_evidence(bm, spde):
    source, catalog, spec, context = fixture(["continuous"])
    spec.parameters.phylogeny = spec.parameters.phylogeny if bm else None
    spec.parameters.spatial = spec.parameters.spatial if spde else None
    reader, spec = prepared(source, catalog, spec)
    # Remove evidence after wide preparation, preserving frozen observed cells.
    for language in reader.source.population.languages:
        if not bm:
            reader._contexts[language.object_key].pop("phylogeny", None)
    for society in reader.source.population.societies:
        if not spde:
            reader._contexts[society.object_key].pop("analysis_point", None)
    before = deepcopy(reader.source.rows)
    facts = collect_support(reader, spec)
    assert facts["counts"].contributions == 16
    assert facts["counts"].weight_sum == 8
    assert reader.source.rows == before


@pytest.mark.parametrize(
    "component,reason",
    [("phylogeny", "missing_phylogeny"), ("spatial", "missing_society_location")],
)
def test_enabled_component_reports_missing_frozen_evidence(component, reason):
    source, catalog, spec, _ = fixture(["continuous"])
    reader, spec = prepared(source, catalog, spec)
    if component == "phylogeny":
        key = reader.source.population.languages[0].object_key
        reader._contexts[key].pop("phylogeny", None)
        excluded = 2
    else:
        key = reader.source.population.societies[0].object_key
        reader._contexts[key].pop("analysis_point", None)
        excluded = 1
    facts = collect_support(reader, spec)
    assert facts["counts"].wide_exclusions[reason] == excluded
    assert facts["counts"].contributions == 16 - excluded


def test_explicit_graft_reference_needs_no_donor_fiction():
    source, catalog, spec, _ = fixture(["continuous"])
    reader, spec = prepared(source, catalog, spec)
    reader.catalog.header["version"] = "foundation-analysis-context-v1"
    reader.catalog.header["references"] = [
        {"reference_id": "graft:new-language", "kind": "independent"}
    ]
    for language in reader.source.population.languages:
        reader._contexts[language.object_key]["phylogeny"] = {
            "reference_id": "graft:new-language",
            "match_kind": "inherited",
        }
    facts = collect_support(reader, spec)
    assert facts["counts"].contributions == 16
    assert all(row["donor_glottocode"] is None for row in facts["rows"])
    assert all(row["phylogeny_reference_kind"] == "independent" for row in facts["rows"])


def test_saved_legacy_catalog_reference_directory_is_not_a_native_reference_list():
    source, catalog, spec, _ = fixture(["continuous"])
    reader, spec = prepared(source, catalog, spec)
    catalog.header["references"] = {"area_representatives": [], "phylogeny": {}}
    assert collect_support(reader, spec)["counts"].contributions == 16
    retained = {language.object_key for language in source.population.languages}
    assert (
        len(
            language_states(source, catalog, retained, y_id="Y", y_codes=spec.y_codes, x_ids=["X1"])
        )
        == 8
    )


def test_inclusion_preserves_explicit_reference_and_optional_requirements():
    source, catalog, spec, context = fixture(["continuous"])
    retained = {language.object_key for language in source.population.languages}
    for key in retained:
        context[key]["phylogeny"] = {"reference_id": "new:graft", "reference_kind": "group"}
    rows = language_states(source, catalog, retained, y_id="Y", y_codes=spec.y_codes, x_ids=["X1"])
    assert all(row["donor_glottocode"] is None for row in rows)
    assert all(row["language_phylogeny"]["reference_kind"] == "group" for row in rows)
    for key in retained:
        context[key].pop("phylogeny")
        context[key].pop("analysis_point")
    rows = language_states(
        source,
        catalog,
        retained,
        y_id="Y",
        y_codes=spec.y_codes,
        x_ids=["X1"],
        require_spatial=False,
        require_phylogeny=False,
    )
    assert len(rows) == 8
    assert all(row["latitude"] is None and row["phylogeny_reference_id"] is None for row in rows)
    with pytest.raises(ValueError, match="Unknown language position or phylogeny"):
        language_states(source, catalog, retained, y_id="Y", y_codes=spec.y_codes, x_ids=["X1"])
