"""Exact language objects feed the existing contribution aggregation."""

from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.data.samples.analysis_wide import project_wide
from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
from grammosaic.modeling.methods import model_comparison
from grammosaic.modeling.methods.additive_support import collect_support
from tests.fixtures.modeling.additive import fixture, prepared, rebind


def language_predictor(source, index=1):
    variable = source.variables[index]
    variable.description.object_kind = "language"
    variable.description.observation_unit = "original_language_record"
    variable.description.bindings[0].source.source = "grambank"
    variable.source_reference.database = "grambank"
    variable.interpretations = [default_interpretation(variable.description)]
    template = variable.records[0]
    variable.records = [
        template.model_copy(
            update={"object_id": o.object_id, "ordinal": i, "value": float(i), "code": None}
        )
        for i, o in enumerate(source.population.languages)
    ]


def test_same_language_control_retains_its_identity_when_societies_are_added():
    source, catalog, mixed, _ = fixture(["continuous", "continuous"])
    language_predictor(source)
    mixed.parameters.spatial = None
    mixed.parameters.phylogeny = None
    reader, mixed = prepared(source, catalog, mixed)
    mixed.terms[0].source_role = "language"
    mixed.terms[1].source_role = "society"
    language = mixed.model_copy(update={"terms": [mixed.terms[0]], "society_collection_id": None})
    sample = model_comparison.common_sample(reader, [language, mixed])
    pairs = {(r["language_object_key"], r["society_object_key"]) for r in sample["contributions"]}

    def member(spec):
        meta = dict(
            specification=spec.model_dump(mode="json"),
            likelihood="language_Bernoulli",
            comparison_sample=sample,
        )
        return meta, collect_support(reader, spec, common_pairs=pairs)["rows"]

    left, right = member(language), member(mixed)
    assert (len(left[1]), len(right[1])) == (8, 16)
    assert model_comparison._comparability(*left, *right) == []
    assert model_comparison._comparability(*right, *left) == []
    # A single inconsistent copy must not be hidden by the other society.
    right[1][-1]["original_cells"]["X1"]["observation"]["pointer"] = "/different"
    assert model_comparison._comparability(*left, *right) == ["X1 的冻结测量值或观察来源不同。"]


@pytest.mark.parametrize("mixed", [False, True])
def test_language_predictor_retains_exact_objects_and_one_response(mixed):
    source, catalog, spec, _ = fixture(["continuous", "continuous"] if mixed else ["continuous"])
    language_predictor(source)
    spec.parameters.spatial = None
    spec.parameters.phylogeny = None
    reader, spec = prepared(source, catalog, spec)
    if not mixed:
        # Re-project the same frozen values with no society population or matching.
        old = reader.header
        population = NS(
            id="language-only",
            language_source="grambank",
            society_collection_id=None,
            sources={"grambank": old.sources["grambank"]},
            languages=source.population.languages,
            societies=[],
        )
        observations = {
            v.description.id: {
                o.object_id: [(i, (o.value if v.description.id != "Y" else o.code, "usable"))]
                for i, o in enumerate(v.records)
            }
            for v in source.variables
        }
        definitions = [v.description for v in source.variables]
        header, table = project_wide(
            definitions,
            observations,
            population,
            None,
            catalog,
            interpretations=old.interpretations,
            execution_input=old.execution_input,
            source_references={v.id: v for v in old.variables},
        )
        reader = AnalysisWideReader(header, table, definitions, catalog)
        spec = rebind(spec, reader)
        spec.society_collection_id = None
    original = deepcopy(reader.source.rows)
    facts = collect_support(reader, spec)
    assert facts["preview"].design["likelihood_unit"] == "original_language"
    assert len(facts["preview"].design["language_matrix"]) == 8
    assert facts["counts"].weight_sum == 8
    assert facts["counts"].contributions == (16 if mixed else 8)
    assert reader.source.rows == original
    for row in facts["rows"]:
        native = row["original_language_id"]
        expected = next(o.value for o in source.variables[1].records if o.object_id == native)
        assert row["values"]["X1"] == expected
    assert reader.summary().variable_coverage["X1"]["unit"] == "language"
    assert reader.summary().variable_coverage["X1"]["denominator"] == 8

    from grammosaic.data.samples.value_availability import review_value_availability

    availability = review_value_availability(reader)
    assert availability.known_eligible_languages == 8
    assert all(language.inclusion == "retained" for language in availability.languages)
    assert (
        next(v.unit for v in availability.variables if v.variable_id == "X1")
        == "original_language_record"
    )


def test_other_language_source_requires_actual_object_mapping():
    source, catalog, spec, _ = fixture(["continuous"])
    language_predictor(source)
    source.variables[1].source_reference.database = "wals"
    with pytest.raises(ValueError, match="exact language-source objects"):
        prepared(source, catalog, spec)
