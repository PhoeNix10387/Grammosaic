"""Synthetic original-record processing; no installed scientific assets are evaluated."""

import math

# ruff: noqa: F811
import pytest

from grammosaic.data.exploration import explore_data
from grammosaic.data.exploration.transforms import TransformCommand, execute_transform
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.preparation import sources  # noqa: F401, F811


def test_partial_log_and_saved_product(exploration):
    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=["dplace:X2"],
            output_variable_id="dplace:derived_log",
            method={"kind": "numeric", "function": "ln"},
        ),
    )
    invalid = next(r for r in product.observations if r.object_id == "s2")
    assert invalid.status == "transform_undefined"
    assert invalid.transform_reason == "nonpositive_log_input"
    assert invalid.raw_value is None
    assert invalid.raw_record["inputs"]["dplace:X2"][0]["raw_value"] == "0"
    result = explore_data(
        assets,
        catalog,
        {"variables": [product.variable_id]},
        products={product.variable_id: product},
    )
    assert result.descriptive.variables[0].valid_units == 0
    original = explore_data(assets, catalog, {"variables": ["dplace:X2"]})
    assert original.descriptive.variables[0].valid_units == 1


def test_numeric_chain_and_fixed_parameters(exploration):
    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=["dplace:X1"],
            output_variable_id="dplace:converted",
            method={"kind": "affine", "multiplier": 0.1, "unit": "tens"},
        ),
    )
    assert product.fixed_parameters["multiplier"] == 0.1
    assert product.counts["changed"] == 1
    products = {product.variable_id: product}
    chained = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=[product.variable_id],
            output_variable_id="dplace:derived_log",
            method={"kind": "numeric", "function": "ln"},
        ),
        products=products,
    )
    assert next(r.value for r in chained.observations if r.object_id == "s1") == pytest.approx(
        math.log(1.25)
    )
    assert len(chained.operation_chain) == 1
    assert chained.input_definitions == [product.definition]
    assert all(
        "raw_record" not in item
        for row in chained.observations
        for values in row.raw_record["inputs"].values()
        for item in values
    )
    assert chained.source_variable_ids == ["dplace:X1"]


def test_excluded_family_and_explicit_empty_scope(exploration):
    assets, catalog = exploration
    result = explore_data(
        assets, catalog, {"variables": ["grambank:Y1"], "excluded_family_roots": ["fami0001"]}
    )
    assert {r.object_id for r in result.observations} == {"l3", "l5"}
    assert (
        explore_data(assets, catalog, {"variables": ["grambank:Y1"], "glottocodes": []}).total == 0
    )


def test_category_merge_retains_missing_and_original(exploration):
    from grammosaic.data.exploration.types import CategoryMapping

    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=["grambank:Y1"],
            output_variable_id="grambank:merged",
            method={
                "kind": "category_merge",
                "mapping": [
                    CategoryMapping(from_code="Y1-0", to_code="combined", label="Combined"),
                    CategoryMapping(from_code="Y1-1", to_code="combined", label="Combined"),
                ],
            },
        ),
    )
    assert next(r for r in product.observations if r.object_id == "l1").value == "combined"
    assert next(r for r in product.observations if r.object_id == "l5").status == "source_missing"
    assert product.fixed_parameters["mapping"]["Y1-0"] == "combined"


def test_category_merge_explains_how_missing_values_are_retained(exploration):
    from grammosaic.errors import InvalidInputError

    assets, catalog = exploration
    with pytest.raises(InvalidInputError, match=r"Y1-9 \(source_missing\).*retained automatically"):
        execute_transform(
            assets,
            catalog,
            TransformCommand(
                input_variable_ids=["grambank:Y1"],
                output_variable_id="derived:invalid_missing_merge",
                method={
                    "kind": "category_merge",
                    "mapping": [{"from_code": "Y1-9", "to_code": "missing"}],
                },
            ),
        )


def test_area_scope_fixed_pairs_and_unknowns(exploration, monkeypatch):
    monkeypatch.setattr(
        "grammosaic.data.exploration.scope.installed_areas",
        lambda assets: (
            {("dplace", "objects.csv", "s1"): "A", ("dplace", "objects.csv", "s2"): "B"},
            {"A", "B"},
        ),
    )
    assets, catalog = exploration
    result = explore_data(assets, catalog, {"variables": ["dplace:X1"], "society_areas": ["A"]})
    assert {r.object_id for r in result.observations} == {"s1"}
    excluded = explore_data(
        assets, catalog, {"variables": ["dplace:X1"], "excluded_society_areas": ["A"]}
    )
    assert {r.object_id for r in excluded.observations} == {"s2", "s3"}
    originals = explore_data(assets, catalog, {"variables": ["grambank:Y1", "dplace:X1"]})
    language = next(r for r in originals.observations if r.object_id == "l1")
    society = next(r for r in originals.observations if r.object_id == "s1")
    original_profile = assets.matching_profile

    def fixed_profile(source, collection):
        population, matching = original_profile(source, collection)
        if source != "grambank":
            return population, matching
        return population, matching.model_copy(
            update={
                "id": "synthetic-area-assignment",
                "societies": tuple(
                    m.model_copy(
                        update={
                            "language_object_key": language.object_key,
                            "state": "matched",
                        }
                    )
                    if m.society_object_key == society.object_key
                    else m
                    for m in matching.societies
                ),
            }
        )

    monkeypatch.setattr(assets, "matching_profile", fixed_profile)
    joint = explore_data(
        assets, catalog, {"variables": ["grambank:Y1", "dplace:X1"], "society_areas": ["A"]}
    )
    # Society Area narrows the society material, not the independent language scope.
    assert {r.object_id for r in joint.observations if r.source == "grambank"} == {
        r.object_id for r in originals.observations if r.source == "grambank"
    }
    assert joint.descriptive.area_composition[0].area == "A"


def test_fixed_processing_retains_scope_without_unneeded_common_sample_read(
    exploration, monkeypatch
):
    assets, catalog = exploration
    monkeypatch.setattr(
        "grammosaic.data.exploration.sampling.select_population_sample",
        lambda *args, **kwargs: pytest.fail("Fixed rules do not estimate common-sample parameters"),
    )
    product = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": "dplace:scoped",
            "method": {"kind": "affine", "multiplier": 2, "unit": "units"},
            "estimation_basis": "common_sample",
            "scope": {
                "variables": ["dplace:X1", "grambank:Y1", "wals:Y3"],
                "matching_language_source": "wals",
            },
        },
    )
    assert "matching" not in product.fixed_parameters
    assert product.command.scope.matching_language_source == "wals"
    assert product.estimation_status == "not_applicable"
    assert product.estimation_members is None


def test_fixed_rule_keeps_declared_scope_without_fitting_parameters(exploration):
    assets, catalog = exploration
    scope = {"variables": ["dplace:X1", "dplace:X2"]}
    command = {
        "input_variable_ids": ["dplace:X1"],
        "output_variable_id": "dplace:converted",
        "method": {"kind": "affine", "multiplier": 0.1, "unit": "tens"},
        "scope": scope,
    }
    own = execute_transform(assets, catalog, command)
    common = execute_transform(assets, catalog, {**command, "estimation_basis": "common_sample"})
    assert own.estimation_members is None
    assert common.estimation_members is None
    assert own.estimation_status == common.estimation_status == "not_applicable"
    assert own.application_members == sorted({r.object_key for r in own.observations})
    assert common.fixed_parameters == own.fixed_parameters
    assert common.observations == own.observations
    assert next(r.value for r in own.observations if r.object_id == "s1") == 1.25


def test_explicit_cutpoints_and_right_closed_bins(exploration):
    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": "dplace:groups",
            "method": {"kind": "bin", "cutpoints": [2, 4]},
        },
    )
    fixed = product.fixed_parameters
    assert fixed == {
        "cutpoints": [2, 4],
        "actual_bins": 3,
        "boundary": "left_open_right_closed",
    }
    assert product.definition.value_domain.declared_scale == "ordinal"
    assert product.definition.value_domain.category_order == ["1", "2", "3"]
    assert {entry.semantic for entry in product.interpretation.category_rules} == {"substantive"}
    assert {entry.basis for entry in product.interpretation.category_rules} == {
        "Explicit derived category declaration"
    }


def test_formula_aligns_objects_and_retains_missing_provenance(exploration):
    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["dplace:X1", "dplace:X2"],
            "output_variable_id": "dplace:formula",
            "method": {"kind": "formula", "expression": "x1-x2", "unit": "explicit"},
        },
    )
    assert len(product.observations) == 3
    assert all(
        r.value is None and r.transform_reason.startswith("unavailable_input:")
        for r in product.observations
    )
    assert all(
        set(r.raw_record["inputs"]) == {"dplace:X1", "dplace:X2"} for r in product.observations
    )
    assert product.source_variable_ids == ["dplace:X1", "dplace:X2"]
    result = explore_data(
        assets,
        catalog,
        {"variables": [product.variable_id]},
        products={product.variable_id: product},
    )
    assert result.total == 3


def test_composites_known_arithmetic_units_and_duplicates(exploration):
    from grammosaic.errors import InvalidInputError

    assets, catalog = exploration
    products = {}
    for name, multiplier in [("a", 1), ("b", 3)]:
        p = execute_transform(
            assets,
            catalog,
            {
                "input_variable_ids": ["dplace:X1"],
                "output_variable_id": "dplace:" + name,
                "method": {"kind": "affine", "multiplier": multiplier, "unit": "same"},
            },
        )
        products[p.variable_id] = p
    for mode, expected in [("sum", 50), ("mean", 25), ("weighted_mean", 31.25)]:
        method = {"kind": "composite", "mode": mode}
        if mode == "weighted_mean":
            method["weights"] = [1, 3]
        p = execute_transform(
            assets,
            catalog,
            {
                "input_variable_ids": ["dplace:a", "dplace:b"],
                "output_variable_id": "dplace:" + mode,
                "method": method,
            },
            products=products,
        )
        assert next(r.value for r in p.observations if r.object_id == "s1") == expected
        assert next(r for r in p.observations if r.object_id == "s2").value is None
    with pytest.raises(InvalidInputError, match="matching units"):
        execute_transform(
            assets,
            catalog,
            {
                "input_variable_ids": ["dplace:X1", "dplace:a"],
                "output_variable_id": "dplace:bad_units",
                "method": {"kind": "composite", "mode": "sum"},
            },
            products=products,
        )
    binary = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["grambank:Y1"],
            "output_variable_id": "grambank:binary",
            "method": {"kind": "binary", "selected_codes": ["Y1-1"]},
        },
    )
    counted = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": [binary.variable_id],
            "output_variable_id": "grambank:count",
            "method": {"kind": "composite", "mode": "count"},
        },
        products={binary.variable_id: binary},
    )
    repeated = next(r for r in counted.observations if r.object_id == "l4")
    assert repeated.status == "transform_undefined"
    assert repeated.transform_reason == "ambiguous_duplicate_inputs"
    assert len(repeated.raw_record["inputs"][binary.variable_id]) == 2


def test_scoring_and_formula_undefined_are_explicit(exploration):
    assets, catalog = exploration
    score = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["grambank:Y1"],
            "output_variable_id": "grambank:score",
            "method": {
                "kind": "category_score",
                "scores": [{"code": "Y1-0", "score": 2}, {"code": "Y1-1", "score": 9}],
            },
        },
    )
    assert next(r.value for r in score.observations if r.object_id == "l1") == 2
    assert next(r for r in score.observations if r.object_id == "l5").status == "source_missing"
    undefined = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": "dplace:undefined",
            "method": {"kind": "formula", "expression": "x1/0", "unit": "test"},
        },
    )
    row = next(r for r in undefined.observations if r.object_id == "s1")
    assert (
        row.value is None
        and row.status == "transform_undefined"
        and row.transform_reason == "undefined_math"
    )
    binary = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["grambank:Y1"],
            "output_variable_id": "grambank:invalid_count",
            "method": {"kind": "composite", "mode": "count"},
        },
    )
    assert (
        next(r for r in binary.observations if r.object_id == "l1").transform_reason
        == "binary_inputs_required"
    )


def test_fixed_processing_reads_observations_without_descriptive_wrapper(exploration, monkeypatch):
    from grammosaic.data.exploration.transforms import _all_rows
    from grammosaic.data.exploration.types import ExplorationQuery

    assets, catalog = exploration
    monkeypatch.setattr(
        "grammosaic.data.exploration.reader.describe",
        lambda *a, **k: pytest.fail("fixed processing must not build display descriptions"),
    )
    query = ExplorationQuery(variables=["dplace:X1"], sample_variables=["dplace:X2"])
    population, rows = _all_rows(assets, catalog, query, {})
    assert [v.variable_id for v in population.variables] == ["dplace:X1"]
    assert {r.variable_id for r in rows} == {"dplace:X1"}
    product = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=["dplace:X1"],
            output_variable_id="dplace:no_description",
            method={"kind": "affine", "multiplier": 2, "unit": "source unit"},
        ),
    )
    assert product.observations


@pytest.mark.parametrize("expression", ["__import__('os')", "x1.real", "x2", "9" * 400])
def test_invalid_core_formula_becomes_application_error(exploration, expression):
    from grammosaic.errors import InvalidInputError

    assets, catalog = exploration
    with pytest.raises(InvalidInputError) as error:
        execute_transform(
            assets,
            catalog,
            {
                "input_variable_ids": ["dplace:X1"],
                "output_variable_id": "dplace:invalid_formula",
                "method": {"kind": "formula", "expression": expression, "unit": "test"},
            },
        )
    assert isinstance(error.value.__cause__, ValueError)


def test_native_binary_meaning_and_application_include_missing(exploration):
    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": ["grambank:Y1"],
            "output_variable_id": "derived:present",
            "method": {"kind": "binary", "selected_codes": ["Y1-1"]},
        },
    )
    labels = {c.code: c.label for c in product.definition.value_domain.categories}
    assert labels == {"0": "Absent [Y1-0]", "1": "Present [Y1-1]"}
    assert "Present [Y1-1] → 1" in product.definition.definition
    assert "Absent [Y1-0] → 0" in product.definition.definition
    assert "unavailable" in product.definition.definition
    assert product.estimation_status == "not_applicable"
    assert product.estimation_members is None
    assert product.application_members == sorted({r.object_key for r in product.observations})
    assert any(r.status != "usable" for r in product.observations)


def test_merge_filters_explicit_order_without_inventing_order(exploration, monkeypatch):
    from grammosaic.data.exploration import transforms
    from grammosaic.data.measurements.store import content_reference

    assets, catalog = exploration
    original = transforms._all_rows
    explicit_order = None

    def with_order(*args, **kwargs):
        population, rows = original(*args, **kwargs)
        for variable in population.variables:
            variable.measurement.value_domain.declared_scale = "ordinal"
            variable.measurement.value_domain.category_order = explicit_order
            for reading in [variable.interpretation, *variable.adopted_interpretations]:
                reading.measurement = content_reference(variable.measurement)
        return population, rows

    monkeypatch.setattr(transforms, "_all_rows", with_order)
    command = {
        "input_variable_ids": ["grambank:Y1"],
        "output_variable_id": "derived:merged",
        "method": {
            "kind": "category_merge",
            "mapping": [{"from_code": "Y1-0", "to_code": "absent"}],
        },
    }
    unordered = execute_transform(assets, catalog, command)
    assert unordered.definition.value_domain.declared_scale == "nominal"
    assert unordered.definition.value_domain.category_order is None
    explicit_order = ["Y1-1", "Y1-9", "Y1-0"]
    ordered = execute_transform(assets, catalog, command)
    assert ordered.definition.value_domain.declared_scale == "ordinal"
    assert ordered.definition.value_domain.category_order == ["Y1-1", "absent"]
    assert "Absent [Y1-0]" in ordered.fixed_parameters["labels"]["absent"]


@pytest.mark.parametrize(
    ("identifier", "method", "meaning"),
    [
        (
            "dplace:X1",
            {"kind": "affine", "multiplier": 2, "offset": 3, "unit": "test"},
            "2.0 × x1 + 3.0",
        ),
        ("dplace:X1", {"kind": "numeric", "function": "log10"}, "log10(x1)"),
        ("dplace:X1", {"kind": "bin", "cutpoints": [2, 4]}, "1 = (−∞, 2.0]"),
        ("dplace:X1", {"kind": "formula", "expression": "x1 * 2", "unit": "test"}, "x1 * 2"),
        ("dplace:X1", {"kind": "composite", "mode": "mean"}, "arithmetic mean"),
        (
            "grambank:Y1",
            {"kind": "category_order", "ordered_codes": ["Y1-1", "Y1-0"]},
            "Explicit category order: ['Y1-1', 'Y1-0']",
        ),
        (
            "grambank:Y1",
            {
                "kind": "category_score",
                "scores": [{"code": "Y1-0", "score": 2}, {"code": "Y1-1", "score": 9}],
            },
            "Present [Y1-1] → 9.0",
        ),
    ],
)
def test_native_method_definitions_explain_fixed_rules(exploration, identifier, method, meaning):
    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": [identifier],
            "output_variable_id": "derived:meaning",
            "method": method,
        },
    )
    assert meaning in product.definition.definition
    assert identifier in product.definition.definition
    assert "unavailable" in product.definition.definition
    assert product.estimation_status == "not_applicable"
    assert product.estimation_members is None


def test_default_selection_does_not_change_saved_product_identity(exploration):
    from grammosaic.data.exploration.types import TransformProduct
    from grammosaic.data.measurements.derived import product_sha256

    assets, catalog = exploration
    product = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=["dplace:X1"],
            output_variable_id="derived:unchanged-identity",
            method={"kind": "affine", "multiplier": 2, "unit": "test"},
        ),
    )
    stored = product.model_dump(mode="json")
    assert all("selection_eligible" not in row for row in stored["observations"])
    assert TransformProduct.model_validate(stored).model_dump(mode="json") == stored
    assert product_sha256(stored) == product_sha256(
        TransformProduct.model_validate(stored).model_dump(mode="json")
    )
