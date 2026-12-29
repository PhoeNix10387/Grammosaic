"""Code author declarations remain distinct from verified output membership."""

import pytest
from pydantic import ValidationError

from grammosaic.data.exploration.code_measurements import CodeMeasurement
from grammosaic.data.exploration.reader import read_observations
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.data.code_measurements import build, declaration
from tests.fixtures.data.exploration import exploration as exploration


def test_undeclared_facts_stay_unknown(exploration):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    product = build(declaration(population), population)
    assert product.estimation_status == "not_declared"
    assert product.estimation_members is None
    assert product.application_members is None
    assert product.fixed_parameters is None
    facts = product.definition.derivation.parameters["science_facts"]
    assert facts["basis"] == "code_author_declaration"
    assert facts["estimation_member_count"] is None
    assert "estimation_members" not in facts
    assert "application_members" not in facts


def test_estimation_application_and_output_are_independent(exploration):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    data = declaration(population, coverage="subset")
    keys = [value["object_key"] for value in data["values"]]
    assert len(keys) > 1
    product = build(
        data
        | {
            "values": data["values"][:1],
            "estimation_status": "estimated",
            "estimation_members": keys[1:],
            "application_members": keys,
            "fixed_parameters": {"center": 3.5, "missing_policy": "author declared"},
        },
        population,
    )
    assert product.estimation_members == keys[1:]
    assert product.application_members == keys
    assert [row.object_key for row in product.observations] == keys[:1]
    assert product.fixed_parameters["center"] == 3.5
    assert len(product.operation_chain) == 1


@pytest.mark.parametrize("field", ["estimation_members", "application_members"])
def test_members_require_real_frozen_input_objects(exploration, field):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    with pytest.raises(InvalidInputError, match="frozen inputs"):
        build(
            declaration(population, estimation_status="estimated", **{field: ["invented"]}),
            population,
        )


def test_fixed_rule_can_explicitly_declare_no_estimation(exploration):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    product = build(declaration(population, estimation_status="not_applicable"), population)
    assert product.estimation_status == "not_applicable"
    assert product.estimation_members is None
    with pytest.raises(ValidationError, match="require estimated"):
        CodeMeasurement.model_validate(
            declaration(population, estimation_status="not_applicable", estimation_members=[])
        )


def test_multi_input_estimation_can_include_nonoutput_domain(code_foundation):
    from grammosaic.data.exploration.code_measurements import build_code_measurement
    from tests.fixtures.data.code_measurements import frozen

    assets, catalog = code_foundation
    language = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    society = read_observations(assets, catalog, {"variables": ["dplace:X1"]})
    fitting_key = language.observations[0].object_key
    output_key = society.observations[0].object_key
    data = declaration(society, input_variable_ids=["dplace:X1"], coverage="subset")
    data["inputs"].append({"file": "languages.json", "variable_ids": ["grambank:Y1"]})
    data.update(
        values=[{"object_key": output_key, "value": 2}],
        estimation_status="estimated",
        estimation_members=[fitting_key],
    )
    product = build_code_measurement(
        data,
        {"materials.json": frozen(society), "languages.json": frozen(language)},
        variable_id="derived:multi-input",
        run_id="run",
        artifact_name="multi.measurement.json",
        artifact_sha256="a" * 64,
    )
    assert product.estimation_members == [fitting_key]
    assert product.observations[0].object_key == output_key
    assert product.application_members is None


def test_code_chain_records_only_direct_inputs(exploration):
    from grammosaic.data.exploration.code_measurements import build_code_measurement
    from tests.fixtures.data.code_measurements import frozen

    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    first = build(declaration(population), population)
    direct = read_observations(
        assets, catalog, {"variables": [first.variable_id]}, products={first.variable_id: first}
    )
    inputs = dict(
        declaration=declaration(direct, input_variable_ids=[first.variable_id]),
        inputs={"materials.json": frozen(direct)},
        variable_id="derived:second",
        run_id="second-run",
        artifact_name="second.measurement.json",
        artifact_sha256="b" * 64,
    )
    with pytest.raises(InvalidInputError, match="Missing sources"):
        build_code_measurement(**inputs)
    second = build_code_measurement(
        **inputs, product_sources={first.variable_id: first.source_variable_ids}
    )
    assert second.source_variable_ids == first.source_variable_ids
    assert second.definition.derivation.inputs[0].id == first.variable_id
    assert len(second.operation_chain) == 1
    for row in second.observations:
        assert list(row.raw_record["inputs"]) == [first.variable_id]
        for record in row.raw_record["inputs"][first.variable_id]:
            assert "raw_record" not in record
    assert first.observations[0].raw_record["inputs"]
