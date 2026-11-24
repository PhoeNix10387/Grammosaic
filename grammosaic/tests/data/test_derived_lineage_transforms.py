"""Direct saved dependencies support exploration and frozen formal preparation."""

import pytest

from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.transforms import execute_transform
from grammosaic.data.measurements.derived import product_dependencies
from grammosaic.data.samples.analysis_wide import WideHeader
from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
from tests.fixtures.data.code_measurements import build_code_measurement, declaration, frozen
from tests.fixtures.data.derived_preparation import derived_preparation as derived_preparation
from tests.fixtures.data.measurement_readings import prepare_selected
from tests.fixtures.data.preparation import sources  # noqa: F401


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


def test_frozen_wide_keeps_shared_direct_dependencies(derived_preparation):
    assets, variables, catalog = derived_preparation
    original, transformed = chain(assets, variables)
    products = {p.variable_id: p for p in (original, transformed)}
    header, table = prepare_selected(
        assets.manifest["data_root"],
        ["grambank:Y1", transformed.variable_id],
        response_variable_id="grambank:Y1",
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        products=products,
    )
    saved = WideHeader.model_validate(header.model_dump(mode="json"))
    assert set(saved.derived_products) == set(products)
    assert len(saved.derived_products[transformed.variable_id].operation_chain) == 1
    assert all(
        "raw_record" not in record
        for row in saved.derived_products[transformed.variable_id].observations
        for records in row.raw_record["inputs"].values()
        for record in records
    )
    reader = AnalysisWideReader(
        saved, table, [saved.measurements[v.id] for v in saved.variables], catalog
    )
    metadata = reader.schema()["derived_measurements"]
    assert set(metadata) == set(products)
    assert metadata[transformed.variable_id]["input_variable_ids"] == [original.variable_id]
    assert product_dependencies(
        saved.derived_products[transformed.variable_id], saved.derived_products
    )


@pytest.mark.parametrize("change", ["missing", "different_definition", "different_assets"])
def test_direct_dependencies_require_exact_saved_inputs(derived_preparation, change):
    assets, variables, _ = derived_preparation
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
