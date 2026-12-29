"""Exploration uses source definitions and selected interpretations on synthetic sources."""

from grammosaic.data.exploration.reader import explore_data
from grammosaic.data.measurements.models import CategoryInterpretation
from tests.fixtures.data.exploration import exploration as exploration


def test_definition_interpretation_and_duplicate_codes(exploration):
    result = explore_data(*exploration, {"variables": ["grambank:Y1"]})
    variable = result.variables[0]
    assert variable.measurement.definition == "Published definition"
    assert variable.interpretation.measurement.id == "grambank:Y1"
    assert "definition" not in variable.model_dump()
    counts = {r["code"]: r for r in variable.source_code_counts}
    assert counts["Y1-0"]["count"] == 2
    assert counts["Y1-9"]["semantic"] == "source_missing"
    assert sum(r["count"] for r in variable.source_code_counts) == 5
    null = next(r for r in result.observations if r.observation_id == "null")
    assert null.physical_state == "null"
    assert null.semantic == "source_missing"
    repeated = [r for r in result.observations if r.observation_id in ("repeated-a", "repeated-b")]
    assert len(repeated) == 2 and all(r.unit_usable is None for r in repeated)
    assert result.descriptive.variables[0].valid_units == 1


def test_research_selected_interpretation_does_not_mutate_shared(exploration):
    query = {"variables": ["grambank:Y1"]}
    before = explore_data(*exploration, query)
    shared = before.variables[0].interpretation
    local = shared.model_copy(
        update={
            "id": "research-local",
            "research_id": "one",
            "category_rules": [
                CategoryInterpretation(
                    code="Y1-0",
                    semantic="unknown",
                    support="project_interpreted",
                    basis="Synthetic research-specific decision",
                )
            ],
        }
    )
    changed = explore_data(*exploration, query, interpretations={"grambank:Y1": [local]})
    assert changed.descriptive.variables[0].valid_units == 0
    for result, meaning in ((before, "substantive"), (changed, "unknown")):
        counts = next(c for c in result.variables[0].source_code_counts if c["code"] == "Y1-0")
        assert counts["semantic_counts"] == {meaning: 2}
        assert counts["source_cell_counts"] == [{"value": "0", "observations": 2}]
    assert changed.variables[0].interpretation == shared
    assert changed.variables[0].adopted_interpretations == [local]
    assert explore_data(*exploration, query).descriptive.variables[0].valid_units == 1


def test_numeric_measurement_uses_source_declaration(exploration):
    from grammosaic.data.exploration.measurement_reading import load_measurement

    definition = load_measurement(exploration[0], "dplace:X1")
    assert definition.value_domain.declared_scale == "continuous"
    result = explore_data(*exploration, {"variables": ["dplace:X1"]})
    variable = result.variables[0]
    assert variable.measurement == definition
    assert variable.distribution_kind == "continuous"
    assert result.descriptive.variables[0].numeric.mean == 12.5
    assert (
        next(row for row in result.observations if row.observation_id == "x1").semantic
        == "substantive"
    )


def test_source_code_count_preserves_json_code_identity(exploration):
    from grammosaic.data.exploration.measurement_reading import source_code_counts

    result = explore_data(*exploration, {"variables": ["grambank:Y1"]})
    row = next(r for r in result.observations if r.observation_id == "zero")
    records = [row.model_copy(update={"raw_code": value}) for value in [1, "1", True, 1, None]]
    counts = source_code_counts(records, result.variables[0].measurement)
    assert [r["code"] for r in counts] == [1, "1", True, None]
    assert [r["count"] for r in counts] == [2, 1, 1, 1]


def test_original_cells_are_counted_separately_within_a_decoded_code(exploration):
    from grammosaic.data.exploration.measurement_reading import source_code_counts

    result = explore_data(*exploration, {"variables": ["grambank:Y1"]})
    definition = result.variables[0].measurement
    empty = next(r for r in result.observations if r.observation_id == "null")
    assert empty.raw_value == ""
    unknown = empty.model_copy(update={"raw_value": "?", "semantic": "unknown"})
    null = empty.model_copy(update={"raw_value": None})
    absent = null.model_copy(update={"value_present": False})
    [row] = source_code_counts([unknown, unknown, empty, null, absent], definition)
    assert row["count"] == 5
    assert row["semantic"] == "mixed"
    assert row["semantic_counts"] == {"unknown": 2, "source_missing": 3}
    assert row["source_cell_counts"] == [
        {"value": "?", "observations": 2}, {"value": "", "observations": 1},
        {"value": None, "observations": 1},
    ]
    assert source_code_counts([], definition) == []

    from grammosaic.data.exploration.formation import _record

    records = [_record(result.variables[0], item) for item in (unknown, empty, null)]
    assert [r["raw_value"] for r in records] == ["?", "", None]
    assert all(r["raw_code"] is None for r in records)


def test_multiple_measurements_read_source_tables_once(exploration, monkeypatch):
    from collections import Counter

    from research_data.access import GrambankReader

    calls = Counter()
    table = GrambankReader.table

    def read(source, name, *args, **kwargs):
        if name == "observations":
            assert kwargs.get("filters"), "never scan an unselected population"
            calls[kwargs["filters"]["variable_id"]] += 1
        return table(source, name, *args, **kwargs)

    monkeypatch.setattr(GrambankReader, "table", read)
    result = explore_data(*exploration, {"variables": ["grambank:Y1", "grambank:Y2"]})
    assert len(result.variables) == 2
    assert calls == {"Y1": 1, "Y2": 1}
    originals = [o for o in result.observations if o.observation_id]
    assert all(o.raw_record["_source_row"] == o.ordinal for o in originals)
    assert all("source_missing" not in o.raw_record for o in originals)


def test_source_code_counts_follow_scope_before_pagination(exploration):
    result = explore_data(
        *exploration,
        {
            "variables": ["grambank:Y1"],
            "glottocodes": ["lang0001"],
            "limit": 1,
        },
    )
    assert len(result.observations) == 1
    assert result.total == 3
    counts = result.variables[0].source_code_counts
    assert {item["code"]: item["count"] for item in counts} == {"Y1-0": 2, "Y1-1": 1}
    assert all(item["semantic_counts"] == {"substantive": item["count"]} for item in counts)


def test_ordinal_measurement_does_not_treat_codebook_row_order_as_rank(exploration):
    from grammosaic.data.exploration.descriptive import distribution

    variable = explore_data(*exploration, {"variables": ["grambank:Y1"]}).variables[0]
    measurement = variable.measurement.model_copy(
        update={
            "value_domain": variable.measurement.value_domain.model_copy(
                update={
                    "declared_scale": "ordinal",
                    "categories": list(reversed(variable.measurement.value_domain.categories)),
                }
            ),
        }
    )
    summary = distribution(
        variable.measurement,
        [("Y1-0", 1), ("Y1-1", 2)],
        measurement=measurement,
    )
    assert summary.kind == "ordinal"
    assert {category.code: category.weight for category in summary.categories} == {
        "Y1-0": 1,
        "Y1-1": 2,
    }
    assert all(category.cumulative_proportion is None for category in summary.categories)
    assert sum(category.proportion for category in summary.categories) == 1


def test_native_product_has_independent_definition_and_frozen_input_reading(exploration):
    from grammosaic.data.exploration.transforms import execute_transform
    from grammosaic.data.measurements.store import content_reference

    source = explore_data(*exploration, {"variables": ["grambank:Y1"]}).variables[0]
    interpretation = source.interpretation.model_copy(
        update={
            "id": "adopted-reading",
            "research_id": "study-a",
            "category_rules": [
                CategoryInterpretation(
                    code="Y1-9",
                    semantic="substantive",
                    support="project_interpreted",
                    basis="Synthetic explicit adoption for this scientific question",
                )
            ],
        }
    )
    product = execute_transform(
        *exploration,
        {
            "input_variable_ids": ["grambank:Y1"],
            "output_variable_id": "derived:own-identity",
            "method": {"kind": "binary", "selected_codes": ["Y1-9"]},
        },
        interpretations={"grambank:Y1": [interpretation]},
        research_id="study-a",
    )
    definition = product.definition
    assert definition.id == "derived:own-identity"
    assert definition.research_id == "study-a"
    assert definition.object_kind == "language"
    assert definition.observation_unit == source.measurement.observation_unit
    assert definition.bindings == [] and definition.evidence == []
    assert definition.derivation.inputs == [content_reference(source.measurement)]
    assert definition.derivation.input_interpretations["grambank:Y1"][-1] == content_reference(
        interpretation
    )
    assert product.input_definitions == [source.measurement]
    assert product.input_interpretations["grambank:Y1"][-1] == interpretation
    derived = explore_data(
        *exploration, {"variables": [product.variable_id]}, products={product.variable_id: product}
    )
    assert derived.variables[0].measurement == definition
    assert derived.variables[0].interpretation == product.interpretation
    assert "definition" not in derived.variables[0].model_dump()
    output = next(row for row in derived.observations if row.object_id == "l5")
    assert output.value == "1" and output.semantic == "substantive"
    assert output.physical_state == "present" and output.raw_code == "1"
    assert output.observation_id.startswith("derived:derived:own-identity:")
    assert output.ordinal is None
    assert output.raw_record["inputs"]["grambank:Y1"][0]["raw_code"] == "Y1-9"


def test_adopted_derived_reading_changes_use_without_rewriting_saved_outputs(exploration):
    from grammosaic.data.exploration.transforms import execute_transform
    from grammosaic.data.measurements.derived import product_sha256

    product = execute_transform(
        *exploration,
        {
            "input_variable_ids": ["grambank:Y1"],
            "output_variable_id": "derived:binary",
            "method": {"kind": "binary", "selected_codes": ["Y1-0"]},
        },
        research_id="study-a",
    )
    frozen = product.model_dump(mode="json")
    local = product.interpretation.model_copy(
        update={
            "id": "study-a:local-reading",
            "category_rules": [
                CategoryInterpretation(
                    code="1",
                    semantic="unknown",
                    support="project_interpreted",
                    basis="Synthetic study-specific uncertainty in this derived category",
                )
            ],
        }
    )
    result = explore_data(
        *exploration,
        {"variables": [product.variable_id]},
        products={product.variable_id: product},
        measurement_definitions={product.variable_id: product.definition},
        interpretations={product.variable_id: [local]},
    )
    assert result.descriptive.variables[0].valid_units == 0
    row = next(row for row in result.observations if row.object_id == "l1")
    assert row.value is None and row.raw_value == "1" and row.raw_code == "1"
    assert row.physical_state == "present" and row.semantic == "unknown"
    variable = result.variables[0]
    assert variable.adopted_interpretations == [local]
    assert variable.source_measurement == {
        "id": product.variable_id,
        "sha256": product_sha256(frozen),
    }
    codes = {item["code"]: item for item in variable.source_code_counts}
    assert codes["1"]["semantic"] == "unknown" and codes["1"]["count"] == 2
    assert all("source_cell_counts" not in code for code in codes.values())
    assert product.model_dump(mode="json") == frozen
    unchanged = explore_data(
        *exploration, {"variables": [product.variable_id]}, products={product.variable_id: product}
    )
    assert unchanged.descriptive.variables[0].valid_units == 1


def test_saved_product_rejects_mismatched_definition_and_reading_refs(exploration):
    import pytest
    from pydantic import ValidationError

    from grammosaic.data.exploration.transforms import execute_transform
    from grammosaic.data.exploration.types import TransformProduct

    product = execute_transform(
        *exploration,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": "derived:checked",
            "method": {"kind": "affine", "unit": "converted", "multiplier": 0.1},
        },
    )
    assert TransformProduct.model_validate_json(product.model_dump_json()) == product
    payload = product.model_dump(mode="json")
    payload["definition"]["derivation"]["inputs"][0]["digest"] = "0" * 64
    from grammosaic.data.measurements.models import MeasurementDefinition
    from grammosaic.data.measurements.store import content_reference

    payload["interpretation"]["measurement"] = content_reference(
        MeasurementDefinition.model_validate(payload["definition"])
    ).model_dump(mode="json")
    with pytest.raises(
        ValidationError, match="different measurement content|actual saved input definitions"
    ):
        TransformProduct.model_validate(payload)
    payload = product.model_dump(mode="json")
    payload["interpretation"]["measurement"]["digest"] = "0" * 64
    with pytest.raises(ValidationError, match="different measurement content"):
        TransformProduct.model_validate(payload)
