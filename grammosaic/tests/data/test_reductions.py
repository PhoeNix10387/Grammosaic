"""Synthetic application checks for saved original-object reductions."""

from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError
from research_methods.reduction import (
    fit_reduction_values,
    project_reduction_values,
)

from grammosaic.data.exploration import component_product, fit_reduction
from grammosaic.data.exploration.types import ExplorationObservation, ReductionFit, TransformRequest
from grammosaic.data.measurements.derived import (
    derived_definition,
    derived_interpretation,
    derived_observation,
    direct_input_record,
)
from grammosaic.data.measurements.models import Category
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.transforms import source_definition


def setup(monkeypatch, columns, kinds, *, fit_keys=None, duplicate=None, unavailable=None):
    ids = [f"dplace:{i}" for i in range(len(columns))]
    variables, rows = [], []
    for identifier, column, kind in zip(ids, columns, kinds, strict=True):
        card = source_definition(identifier)
        card.value_domain.declared_scale = kind
        if kind != "continuous":
            card.value_domain.categories = [
                Category(code=str(value), label=str(value)) for value in dict.fromkeys(column)
            ]
        variables.append(
            SimpleNamespace(
                variable_id=identifier,
                measurement=card,
                interpretation=derived_interpretation(card),
                adopted_interpretations=[],
                object_binding=card.bindings[0],
                unit="original_society_record",
                collection_id="same",
            )
        )
        for k, value in enumerate(column):
            row = ExplorationObservation(
                variable_id=identifier,
                source="dplace",
                source_version="synthetic",
                unit="original_society_record",
                object_id=str(k),
                object_key=str(k),
                name=None,
                glottocode=None,
                family_root=None,
                family_name=None,
                classification_status="not_matched",
                latitude=None,
                longitude=None,
                observation_id=f"{identifier}:{k}",
                ordinal=None,
                value_present=True,
                value=value,
                raw_value=value,
                status="usable",
                unit_observation_count=1,
                unit_usable=True,
                raw_record={"original": value},
            )
            if unavailable == (identifier, str(k)):
                row.status, row.value, row.unit_usable = "null_value", None, False
            if duplicate == (identifier, str(k)):
                row.unit_observation_count, row.unit_usable = 2, None
                rows.append(row.model_copy(deep=True))
            rows.append(row)
    calls = []

    def read(assets, catalog, query, products, **kwargs):
        calls.append(query)
        selected = (
            rows
            if query.glottocodes is None
            else [r for r in rows if r.object_key in query.glottocodes]
        )
        return SimpleNamespace(variables=variables), selected

    monkeypatch.setattr("grammosaic.data.exploration.reductions._all_rows", read)
    scope = None if fit_keys is None else {"variables": ids, "glottocodes": fit_keys}
    return ids, scope, rows, variables, calls


def fit(ids, scope, algorithm):
    return fit_reduction(
        SimpleNamespace(id="frozen-assets"),
        None,
        {
            "input_variable_ids": ids,
            "scope": scope,
            "method": {"kind": "reduction", "algorithm": algorithm},
        },
        calculation_id="fit-1",
    )


@pytest.mark.parametrize(
    "algorithm,columns,kinds",
    [
        ("pca", [[1.0, 2.0, 4.0, 8.0], [8.0, 3.0, 2.0, 1.0]], ["continuous", "continuous"]),
        ("mca", [["a", "a", "b", "b"], ["x", "y", "x", "x"]], ["nominal", "ordinal"]),
        ("famd", [[1.0, 2.0, 4.0, 8.0], ["x", "y", "x", "x"]], ["continuous", "ordinal"]),
    ],
)
def test_package_results_and_materialized_projection(monkeypatch, algorithm, columns, kinds):
    ids, scope, rows, _, calls = setup(monkeypatch, columns, kinds)
    result = fit(ids, scope, algorithm)
    # Open-code callers use these same numerical functions with plain ordered columns.
    pure = fit_reduction_values(
        dict(zip(ids, columns, strict=True)),
        [kind == "continuous" for kind in kinds],
        algorithm=algorithm,
    )
    assert pure["components"] == result.fixed_parameters["components"]
    assert pure["eigenvalues"] == [c.eigenvalue for c in result.components]
    for index, score in enumerate(result.scores):
        assert (
            project_reduction_values(
                {identifier: columns[j][index] for j, identifier in enumerate(ids)}, pure
            )
            == score.values
        )
    assert result.estimation_members == ["0", "1", "2", "3"]
    saved = ReductionFit.model_validate_json(result.model_dump_json())
    monkeypatch.setattr(np.linalg, "svd", lambda *a, **k: pytest.fail("materialization refits"))
    p = component_product(saved, 1, "dplace:axis")
    assert len(calls) == 2
    assert p.read_assets_id == "frozen-assets"
    assert p.definition.value_domain.unit == "dimensionless"
    assert p.fixed_parameters["calculation_id"] == "fit-1"
    assert p.source_variable_ids == ids
    assert p.observations[0].raw_record["inputs"][ids[0]][0] == direct_input_record(rows[0])
    assert p.observations[0].value == saved.scores[0].values[0]


def test_frozen_scope_unseen_and_missing_duplicates(monkeypatch):
    ids, scope, _, _, _ = setup(
        monkeypatch,
        [[1.0, 2.0, 4.0, 100.0, 5.0, 7.0], ["a", "b", "a", "c", "a", "b"]],
        ["continuous", "nominal"],
        fit_keys=["0", "1", "2"],
        duplicate=("dplace:0", "4"),
        unavailable=("dplace:1", "5"),
    )
    result = fit(ids, scope, "famd")
    assert result.estimation_members == ["0", "1", "2"]
    assert result.fixed_parameters["features"][0]["center"] == pytest.approx(7 / 3)
    scores = {s.object_key: s for s in result.scores}
    assert scores["3"].reason == "unseen_category:dplace:1:c"
    assert scores["4"].reason == "ambiguous_duplicate_inputs"
    assert scores["5"].reason == "unavailable_input:dplace:1:null_value"
    p = component_product(result, 1, "dplace:component")
    ambiguous = next(r for r in p.observations if r.object_key == "4")
    assert len(ambiguous.raw_record["inputs"]["dplace:0"]) == 2
    assert ambiguous.value is None


@pytest.mark.parametrize(
    "algorithm,kinds",
    [
        ("pca", ["continuous", "ordinal"]),
        ("mca", ["continuous", "nominal"]),
        ("famd", ["nominal", "ordinal"]),
    ],
)
def test_algorithm_input_types(monkeypatch, algorithm, kinds):
    ids, scope, *_ = setup(monkeypatch, [[1.0, 2.0, 3.0], [1.0, 2.0, 3.0]], kinds)
    with pytest.raises(InvalidInputError, match="requires"):
        fit(ids, scope, algorithm)


@pytest.mark.parametrize(
    "algorithm,columns,kinds,message",
    [
        ("pca", [[1.0, 1.0, 1.0], [1.0, 2.0, 3.0]], ["continuous", "continuous"], "dplace:0"),
        ("mca", [["a", "a", "a"], ["x", "y", "x"]], ["nominal", "nominal"], "dplace:0"),
    ],
)
def test_constants_are_named_errors(monkeypatch, algorithm, columns, kinds, message):
    ids, scope, *_ = setup(monkeypatch, columns, kinds)
    with pytest.raises(InvalidInputError, match=message):
        fit(ids, scope, algorithm)


def test_source_identity_and_request_validation(monkeypatch):
    ids, scope, _, variables, _ = setup(
        monkeypatch, [[1.0, 2.0, 3.0], [3.0, 1.0, 4.0]], ["continuous"] * 2
    )
    variables[1].collection_id = "other"
    with pytest.raises(InvalidInputError, match="original source"):
        fit(ids, scope, "pca")
    for bad in [[ids[0]], [ids[0], ids[0]]]:
        with pytest.raises(ValidationError):
            TransformRequest(
                input_variable_ids=bad, method={"kind": "reduction", "algorithm": "pca"}
            )


def test_real_synthetic_reader_common_scope_and_frozen_component(exploration, monkeypatch):
    from grammosaic.data.exploration import explore_data
    from grammosaic.data.exploration.types import TransformCommand, TransformProduct

    assets, catalog = exploration
    original = explore_data(assets, catalog, {"variables": ["dplace:X1"]})
    template = original.variables[0].measurement
    products = {}
    for identifier, values in [
        ("dplace:a", [1.0, 2.0, 9.0]),
        ("dplace:b", [4.0, 3.0, 8.0]),
        ("dplace:sample", [1.0, 2.0, None]),
    ]:
        card = derived_definition(
            identifier=identifier,
            name=identifier,
            description="Synthetic calculated values",
            anchor=template,
            domain=template.value_domain.model_copy(deep=True),
            inputs=[template],
            input_interpretations={},
            execution_ref=identifier,
            operation="affine",
            parameters={},
        )
        observations = []
        for r, value in zip(original.observations, values, strict=True):
            row = r.model_copy(deep=True)
            row.variable_id, row.value = identifier, value
            row.status = "usable" if value is not None else "null_value"
            row.observation_id, row.unit_observation_count = "derived:" + r.object_key, 1
            row.unit_usable, row.value_present = value is not None, value is not None
            row.raw_record = {"inputs": {"dplace:X1": [r.model_dump(mode="json")]}}
            observations.append(derived_observation(row, categorical=False))
        products[identifier] = TransformProduct(
            variable_id=identifier,
            source_variable_ids=["dplace:X1"],
            input_variable_ids=["dplace:X1"],
            read_assets_id=assets.id,
            definition=card,
            interpretation=derived_interpretation(card),
            input_definitions=[template],
            command=TransformCommand(
                input_variable_ids=["dplace:X1"],
                output_variable_id=identifier,
                method={"kind": "affine", "unit": "synthetic"},
            ),
            fixed_parameters={},
            estimation_members=[],
            operation_chain=[],
            counts={},
            observations=observations,
        )
    result = fit_reduction(
        assets,
        catalog,
        {
            "input_variable_ids": ["dplace:a", "dplace:b"],
            "method": {"kind": "reduction", "algorithm": "pca"},
            "scope": {
                "variables": ["dplace:a", "dplace:b"],
                "sample_variables": ["dplace:a", "dplace:b", "dplace:sample"],
            },
            "estimation_basis": "common_sample",
        },
        calculation_id="synthetic",
        products=products,
    )
    assert result.estimation_members == sorted(r.object_key for r in original.observations[:2])
    assert result.fixed_parameters["features"][0]["center"] == 1.5
    assert result.source_variable_ids == ["dplace:X1"]
    monkeypatch.setattr(np.linalg, "svd", lambda *a, **k: pytest.fail("read refits"))
    axis = component_product(result, 1, "dplace:axis")
    products[axis.variable_id] = axis
    selected = explore_data(
        assets,
        catalog,
        {"variables": [axis.variable_id], "glottocodes": ["lang0002"]},
        products=products,
    )
    # Language-side conditions do not narrow the society material's own scope.
    assert len(selected.observations) == 3
    projected = next(row for row in selected.observations if row.glottocode == "lang0002")
    assert projected.value == pytest.approx(6 / np.sqrt(2))
    direct = projected.raw_record["inputs"]["dplace:a"][0]
    assert direct["variable_id"] == "dplace:a"
    assert "raw_record" not in direct
    assert products["dplace:a"].input_variable_ids == ["dplace:X1"]


def test_component_names_and_uniform_operation_chain(monkeypatch):
    ids, scope, *_ = setup(
        monkeypatch, [[1.0, 2.0, 4.0, 8.0], [8.0, 3.0, 2.0, 1.0]], ["continuous", "continuous"]
    )
    result = fit(ids, scope, "pca")
    result.request.name = "生活方式"
    upstream = {
        "input_variable_ids": ["dplace:original"],
        "method": {"kind": "affine", "multiplier": 0.1, "unit": "tens"},
        "parameters": {"multiplier": 0.1, "offset": 0, "unit": "tens"},
    }
    result.operation_chain.insert(0, upstream)
    first = component_product(result, 1, "dplace:axis1")
    second = component_product(result, 2, "dplace:axis2")
    assert first.definition.name == "生活方式 · PCA 1"
    assert second.definition.name == "生活方式 · PCA 2"
    assert upstream not in first.operation_chain
    assert len(first.operation_chain) == 1
    for item in first.operation_chain:
        assert item["input_variable_ids"]
        assert item["method"]["kind"]
        assert isinstance(item["parameters"], dict)
    assert first.operation_chain[-1]["parameters"]["component"] == 1
    assert second.operation_chain[-1]["parameters"]["component"] == 2
    assert first.operation_chain[-1]["parameters"]["calculation_id"] == result.id
    assert "component" not in result.operation_chain[-1]["parameters"]
    assert first.interpretation.category_rules == []
    assert first.definition.value_domain.declared_scale == "continuous"
    assert first.definition.bindings == []
    assert first.definition.derivation.execution_ref == result.id
    assert first.estimation_status == "estimated"
    assert first.estimation_members == result.estimation_members
    assert first.application_members == [score.object_key for score in result.scores]
    assert "Score =" in first.definition.definition
    assert "fitted inertia" in first.definition.definition
    assert "without refitting" in first.definition.definition
    assert all(
        "raw_record" not in item
        for row in first.observations
        for rows in row.raw_record["inputs"].values()
        for item in rows
    )


def test_measurement_contributions_share_authoritative_society_objects(tmp_path):
    from grammosaic.data.exploration import explore_data
    from tests.fixtures.data.code_foundation import make_sources

    assets, catalog = make_sources(tmp_path, ecology=True)
    ids = ["dplace:Eco1", "dplace:Eco2"]
    result = explore_data(assets, catalog, {"variables": ids})
    assert [v.coverage.units for v in result.variables] == [6, 6]
    assert all(v.collection_id is None for v in result.variables)
    assert [catalog.card(i)["dataset"]["contribution_id"] for i in ids] == ["jenkins", "kreft"]
    calculation = fit_reduction(
        assets,
        catalog,
        {
            "input_variable_ids": ids,
            "method": {"kind": "reduction", "algorithm": "pca"},
            "estimation_basis": "common_sample",
        },
        calculation_id="synthetic-richness",
    )
    assert len(calculation.estimation_members) == 4
    assert calculation.counts["fitted"] == 4


def test_different_original_objects_do_not_pair_by_matching_language(monkeypatch):
    ids, scope, rows, variables, _ = setup(
        monkeypatch,
        [[1.0, 2.0, 3.0], [2.0, 3.0, 1.0]],
        ["continuous"] * 2,
    )
    for variable in variables:
        variable.collection_id = None
    for row in rows:
        row.glottocode = "same-language"
        if row.variable_id == ids[1]:
            row.object_key = "other:" + row.object_key
    with pytest.raises(InvalidInputError, match="at least two complete unambiguous"):
        fit(ids, scope, "pca")


def test_selected_material_estimation_and_application_keep_same_exclusions(monkeypatch):
    ids, scope, rows, _, _ = setup(
        monkeypatch,
        [[1.0, 2.0, 4.0, 100.0], ["a", "b", "a", "c"]],
        ["continuous", "nominal"],
    )
    # The shared material reader retains raw availability and annotates eligibility.
    for row in rows:
        row.selection_eligible = row.variable_id != ids[1] or row.object_key != "3"
    result = fit_reduction(
        SimpleNamespace(id="frozen-assets"),
        None,
        {"input_variable_ids": ids, "method": {"kind": "reduction", "algorithm": "famd"}},
        calculation_id="selected-fit",
        category_selections={ids[1]: ["a", "b"]},
    )
    assert result.estimation_members == ["0", "1", "2"]
    assert result.fixed_parameters["features"][0]["center"] == pytest.approx(7 / 3)
    assert result.fixed_parameters["input_category_selections"] == {ids[1]: ["a", "b"]}
    excluded = next(score for score in result.scores if score.object_key == "3")
    assert excluded.status == "outside_category_selection"
    assert excluded.values is None
    component = component_product(result, 1, "derived:selected-component")
    assert next(row for row in component.observations if row.object_key == "3").value is None
    assert component.fixed_parameters["input_category_selections"] == {ids[1]: ["a", "b"]}


def test_fractional_constants_and_true_small_measurements_have_distinct_outcomes(monkeypatch):
    ids, scope, *_ = setup(monkeypatch, [[0.1] * 3, [0, 1, 2]], ["continuous"] * 2)
    with pytest.raises(InvalidInputError, match="dplace:0 is constant"):
        fit(ids, scope, "pca")
    for origin, step in [(0.0, 1e-200), (1e15, 0.125)]:
        x = [origin + i * step for i in (0, 1, 3)]
        ids, scope, *_ = setup(monkeypatch, [x, [0, 1, 3]], ["continuous"] * 2)
        result = fit(ids, scope, "pca")
        frozen = ReductionFit.model_validate_json(result.model_dump_json())
        assert len(frozen.components) == 1
        assert frozen.components[0].eigenvalue == pytest.approx(2)
        assert sum(score.values[0] for score in frozen.scores) == pytest.approx(0, abs=1e-14)


def test_ambiguous_categorical_display_cannot_be_frozen_as_one_level(monkeypatch):
    ids, scope, rows, *_ = setup(
        monkeypatch, [["1.0", "1.0", "other"], [0, 1, 2]], ["nominal", "continuous"]
    )
    rows[0].value = 1.0
    with pytest.raises(InvalidInputError, match="Ambiguous category"):
        fit(ids, scope, "famd")
