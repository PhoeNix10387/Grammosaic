"""Direct saved dependencies support exploration and frozen formal preparation."""

import pytest

from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.transforms import execute_transform
from grammosaic.data.measurements.derived import product_dependencies
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.data.code_measurements import build_code_measurement, declaration, frozen


def chain(assets, catalog):
    population = read_observations(assets, catalog, {"variables": ["dplace:X1"]})
    original = build_code_measurement(
        declaration(population, input_variable_ids=["dplace:X1"]),
        {"materials.json": frozen(population)},
        variable_id="derived:code",
        run_id="run",
        artifact_name="m.json",
        artifact_sha256="a" * 64,
    )
    transformed = execute_transform(
        assets,
        catalog,
        {
            "input_variable_ids": [original.variable_id],
            "output_variable_id": "derived:plus",
            "method": {"kind": "affine", "offset": 5, "unit": "score"},
        },
        products={original.variable_id: original},
    )
    return original, transformed


def test_frozen_sample_keeps_shared_direct_dependencies(code_foundation):
    assets, variables = code_foundation
    original, transformed = chain(assets, variables)
    products = {p.variable_id: p for p in (original, transformed)}
    from grammosaic.data.exploration.types import TransformProduct

    saved = {
        k: TransformProduct.model_validate_json(p.model_dump_json()) for k, p in products.items()
    }
    assert set(saved) == set(products)
    assert len(saved[transformed.variable_id].operation_chain) == 1
    assert all(
        "raw_record" not in record
        for row in saved[transformed.variable_id].observations
        for records in row.raw_record["inputs"].values()
        for record in records
    )
    population = read_observations(
        assets, variables, {"variables": [transformed.variable_id]}, products=saved
    )
    assert population.variables[0].measurement == transformed.definition
    assert [row.value for row in population.observations] == [
        row.value for row in transformed.observations
    ]
    assert [d.id for d in transformed.input_definitions] == [original.variable_id]
    assert product_dependencies(saved[transformed.variable_id], saved)


@pytest.mark.parametrize("change", ["missing", "different_definition", "different_assets"])
def test_direct_dependencies_require_exact_saved_inputs(code_foundation, change):
    assets, variables = code_foundation
    original, transformed = chain(assets, variables)
    products = {p.variable_id: p.model_copy(deep=True) for p in (original, transformed)}
    if change == "missing":
        del products[original.variable_id]
        message = "unavailable"
    elif change == "different_definition":
        products[original.variable_id].definition.name = "Changed after execution"
        message = "frozen input definition"
    else:
        products[original.variable_id].read_assets_id = "another-assets"
        message = "snapshot"
    with pytest.raises(ValueError, match=message):
        read_observations(
            assets, variables, {"variables": [transformed.variable_id]}, products=products
        )
