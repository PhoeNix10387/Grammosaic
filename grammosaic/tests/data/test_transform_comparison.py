"""Saved comparison uses synthetic product facts, never source rereads."""

import pytest

# ruff: noqa: F811
from grammosaic.data.exploration.transform_comparison import compare_transform
from grammosaic.data.exploration.transforms import TransformCommand, execute_transform
from grammosaic.data.exploration.types import ExplorationObservation, TransformProduct
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.exploration import exploration  # noqa: F401
from tests.fixtures.data.preparation import sources  # noqa: F401


def saved(exploration, ids, method):
    assets, catalog = exploration
    from grammosaic.data.exploration.reader import read_observations

    cards = [
        v.measurement for v in read_observations(assets, catalog, {"variables": ids}).variables
    ]
    product = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=ids,
            output_variable_id="dplace:comparison",
            method=method,
        ),
    )
    return product, cards


def test_saved_numeric_values_and_undefined_are_preserved(exploration):
    product, cards = saved(exploration, ["dplace:X2"], {"kind": "numeric", "function": "ln"})
    snapshot = product.model_dump(mode="json")
    result = compare_transform(product, cards)
    row = next(row for row in result.rows if row.values["dplace:X2"].value == 0)
    assert row.values["dplace:X2"].value == 0
    assert row.values[product.variable_id].value is None
    assert row.values[product.variable_id].reason == "transform_undefined"
    assert (
        row.values[product.variable_id].observations[0].transform_reason == "nonpositive_log_input"
    )
    assert result.variables[0].distribution.valid_units == 1
    assert result.variables[1].distribution.valid_units == 0
    assert product.model_dump(mode="json") == snapshot


@pytest.mark.parametrize(
    ("source", "method"),
    [
        ("dplace:X1", {"kind": "affine", "multiplier": 2, "unit": "units"}),
        ("grambank:Y1", {"kind": "binary", "selected_codes": ["Y1-1"]}),
    ],
)
def test_executed_product_comparison_reads_direct_input_projection(exploration, source, method):
    product, cards = saved(exploration, [source], method)
    persisted = product.model_dump_json()
    restored = TransformProduct.model_validate_json(persisted)
    records = [row.raw_record["inputs"][source][0] for row in restored.observations]
    assert records and all("raw_record" not in record for record in records)
    for record in records:
        projected = ExplorationObservation.model_validate(record)
        assert projected.raw_record is None
        assert projected.object_key == record["object_key"]
        assert projected.raw_value == record["raw_value"]

    comparison = compare_transform(restored, cards)
    assert comparison.rows
    assert [item.variable_id for item in comparison.variables] == [source, restored.variable_id]
    assert any(row.values[source].reason == "usable" for row in comparison.rows)
    assert restored.model_dump_json() == persisted


def test_duplicate_observations_are_retained_and_excluded(exploration):
    product, cards = saved(
        exploration,
        ["grambank:Y1"],
        {
            "kind": "binary",
            "selected_codes": ["Y1-1"],
        },
    )
    result = compare_transform(product, cards)
    duplicate = next(row for row in result.rows if len(row.values["grambank:Y1"].observations) == 2)
    assert duplicate.values["grambank:Y1"].reason == "multiple_observations"
    assert duplicate.values[product.variable_id].reason == "multiple_observations"
    assert duplicate.values["grambank:Y1"].value is None
    assert result.variables[0].distribution.exclusion_reasons["multiple_observations"] == 1


def test_multi_input_order_and_empty_inputs(exploration):
    product, cards = saved(
        exploration,
        ["dplace:X2", "dplace:X1"],
        {
            "kind": "formula",
            "expression": "x1 + x2",
            "unit": "units",
        },
    )
    first = product.observations[0]
    first.raw_record["inputs"]["dplace:X1"] = []
    result = compare_transform(product, list(reversed(cards)))
    assert [v.variable_id for v in result.variables] == [
        *product.input_variable_ids,
        product.variable_id,
    ]
    assert result.rows[0].values["dplace:X1"].reason == "no_observation"
    assert result.rows[0].values["dplace:X1"].observations == []


@pytest.mark.parametrize("corrupt", ["absent", "identity", "malformed"])
def test_incomplete_or_misaligned_saved_inputs_are_rejected(exploration, corrupt):
    product, cards = saved(
        exploration, ["dplace:X1"], {"kind": "affine", "multiplier": 2, "unit": "units"}
    )
    if corrupt == "absent":
        product.observations[0].raw_record = None
    elif corrupt == "identity":
        product.observations[0].raw_record["inputs"]["dplace:X1"][0]["object_key"] = "wrong"
    else:
        product.observations[0].raw_record["inputs"]["dplace:X1"] = [None]
    with pytest.raises(InvalidInputError, match="Saved transform"):
        compare_transform(product, cards)


def test_code_measurements_have_no_generic_input_comparison(exploration):
    from grammosaic.data.exploration.types import CodeMethod

    product, cards = saved(
        exploration,
        ["dplace:X1"],
        {
            "kind": "affine",
            "multiplier": 2,
            "unit": "units",
        },
    )
    product.command.method = CodeMethod(
        run_id="synthetic",
        artifact_name="measurement.csv",
        artifact_sha256="synthetic",
        input_file="input.csv",
    )
    product.observations[0].raw_record = {"code_run": "synthetic"}
    with pytest.raises(InvalidInputError, match="Code measurements"):
        compare_transform(product, cards)


def test_chain_uses_immediate_saved_input_not_original_source(exploration):
    assets, catalog = exploration
    first, _ = saved(
        exploration,
        ["dplace:X1"],
        {
            "kind": "affine",
            "multiplier": 2,
            "unit": "units",
        },
    )
    second = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=[first.variable_id],
            output_variable_id="dplace:second",
            method={"kind": "affine", "multiplier": 3, "unit": "units"},
        ),
        products={first.variable_id: first},
    )
    second = TransformProduct.model_validate_json(second.model_dump_json())
    assert all(
        "raw_record" not in record
        for row in second.observations
        for record in row.raw_record["inputs"][first.variable_id]
    )
    comparison = compare_transform(second, [first.definition])
    row = next(row for row in comparison.rows if row.values[first.variable_id].reason == "usable")
    assert row.values[first.variable_id].value == 25
    assert row.values[second.variable_id].value == 75
    assert list(row.values) == [first.variable_id, second.variable_id]
