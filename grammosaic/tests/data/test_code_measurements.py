"""Declared code values use saved original objects and retain every input record."""

import pytest
from pydantic import ValidationError

from grammosaic.data.exploration.code_measurements import (
    CodeMeasurement,
    build_code_measurement,
)
from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.types import CodeMethod, TransformDraft, TransformProduct
from grammosaic.data.measurements.derived import direct_input_record
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.data.code_measurements import build, declaration, frozen
from tests.fixtures.data.exploration import exploration as exploration


def test_saved_continuous_values_and_missing_reason(exploration):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    data = declaration(population)
    data["values"][0].update(value=None, reason="No defensible measurement")
    product = build(data, population)
    assert product.command.method.kind == "code"
    assert product.definition.definition == data["description"]
    assert product.definition.bindings == []
    assert product.definition.object_kind == population.variables[0].measurement.object_kind
    assert product.definition.derivation.inputs == [
        content_reference(population.variables[0].measurement)
    ]
    assert product.definition.value_domain.categories == []
    assert product.observations[0].status == "transform_undefined"
    for row in product.observations:
        expected = [
            direct_input_record(r)
            for r in population.observations
            if r.object_key == row.object_key
        ]
        assert row.raw_record["inputs"]["grambank:Y1"] == expected
    restored = TransformProduct.model_validate(product.model_dump(mode="json"))
    result = read_observations(
        assets,
        catalog,
        {"variables": [product.variable_id]},
        products={product.variable_id: restored},
    )
    assert len(result.observations) == len(product.observations)
    assert [r.value for r in result.observations] == [r.value for r in product.observations]


def test_categorical_codes_override_source_semantics(exploration):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    data = declaration(
        population, declared_type="ordinal", categories=[dict(code="NA", label="New category")]
    )
    for row in data["values"]:
        row["value"] = "NA"
    product = build(data, population)
    assert all(row.value == "NA" and row.status == "usable" for row in product.observations)
    assert all(e.semantic == "substantive" for e in product.interpretation.category_rules)
    data["values"][0]["value"] = 0
    with pytest.raises(ValidationError):
        CodeMeasurement.model_validate(data)


def test_single_file_saved_method_keeps_its_serialized_content():
    stored = {
        "kind": "code",
        "run_id": "run",
        "artifact_name": "score.measurement.json",
        "artifact_sha256": "a" * 64,
        "input_file": "materials.json",
    }
    assert CodeMethod.model_validate(stored).model_dump(mode="json") == stored


@pytest.mark.parametrize("value", [True, float("inf"), float("nan"), "1", None])
def test_strict_continuous_boundary(value):
    with pytest.raises(ValidationError):
        CodeMeasurement.model_validate(
            dict(
                inputs=[{"file": "m", "variable_ids": ["x"]}],
                anchor={"file": "m", "variable_id": "x"},
                name="n",
                description="d",
                declared_type="continuous",
                values=[dict(object_key="k", value=value)],
            )
        )


@pytest.mark.parametrize("change", ["missing", "unknown", "duplicate"])
def test_exact_object_population(exploration, change):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    data = declaration(population)
    if change == "missing":
        data["values"].pop()
    elif change == "unknown":
        data["values"][0]["object_key"] = "unknown"
    else:
        data["values"].append(data["values"][0])
    with pytest.raises((ValidationError, InvalidInputError)):
        build(data, population)


def test_scoped_products_cannot_claim_unmeasured_objects(exploration):
    assets, catalog = exploration
    population = read_observations(
        assets, catalog, {"variables": ["grambank:Y1"], "family_roots": ["fami0001"]}
    )
    product = build(declaration(population), population)
    products = {product.variable_id: product}
    scoped = read_observations(
        assets,
        catalog,
        {"variables": [product.variable_id], "family_roots": ["fami0001"]},
        products=products,
    )
    assert {r.object_key for r in scoped.observations} == {
        r.object_key for r in population.observations
    }
    wider = read_observations(
        assets, catalog, {"variables": [product.variable_id]}, products=products
    )
    outside = [
        r
        for r in wider.observations
        if r.object_key not in {v.object_key for v in product.observations}
    ]
    assert outside
    assert all(
        r.value is None and r.transform_reason == "outside_saved_measurement_scope" for r in outside
    )
    with pytest.raises(ValidationError):
        TransformDraft(
            input_variable_ids=["grambank:Y1"], method=product.command.method.model_dump()
        )


def test_saved_code_values_freeze_without_recalculation(code_foundation):

    assets, variables = code_foundation
    population = read_observations(assets, variables, {"variables": ["dplace:X1"]})
    data = declaration(population, input_variable_ids=["dplace:X1"])
    product = build_code_measurement(
        data,
        {"materials.json": frozen(population)},
        variable_id="dplace:derived_measurement",
        run_id="run1",
        artifact_name="measurements.json",
        artifact_sha256="b" * 64,
    )
    for row in product.observations:
        row.value = row.raw_value = 123.0
    products = {product.variable_id: product}
    rows, ref = saved_rows(assets, variables, products, product.variable_id)
    assert rows["s1"].value == 123
    # A change to the exact input row cannot reuse the same frozen identity.
    product.observations[0].raw_record["inputs"]["dplace:X1"][0]["ordinal"] = 99999
    changed, changed_ref = saved_rows(assets, variables, products, product.variable_id)
    assert changed["s1"].value == rows["s1"].value
    assert changed_ref != ref


def test_scoped_code_freeze_and_subsequent_transform(code_foundation, monkeypatch):
    from grammosaic.data.exploration.transforms import execute_transform

    assets, variables = code_foundation
    limit_area(monkeypatch, assets, {"s1"})
    population = read_observations(
        assets,
        variables,
        {"variables": ["dplace:X1"], "society_areas": ["A"]},
    )
    product = build_code_measurement(
        declaration(population, input_variable_ids=["dplace:X1"]),
        {"materials.json": frozen(population)},
        variable_id="dplace:derived_scoped",
        run_id="run",
        artifact_name="m.json",
        artifact_sha256="c" * 64,
    )
    assert len(product.observations) < 5
    products = {product.variable_id: product}
    transformed = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": [product.variable_id],
            "output_variable_id": "dplace:scoped_plus",
            "method": {"kind": "affine", "offset": 5, "unit": "score"},
        },
        products=products,
    )
    assert {r.object_key for r in transformed.observations} == {
        r.object_key for r in product.observations
    }
    products[transformed.variable_id] = transformed
    for output in (product, transformed):
        rows, _ = saved_rows(assets, variables, products, output.variable_id)
        measured = {r.object_id for r in output.observations}
        assert measured and set(rows) - measured
        assert all(rows[k].unit_usable for k in measured)
        for key in set(rows) - measured:
            assert rows[key].value is None and rows[key].outside_measurement_scope


def test_cross_source_subset_keeps_the_named_anchor_domain(code_foundation, monkeypatch):
    from grammosaic.data.exploration.transforms import execute_transform

    assets, variables = code_foundation
    limit_area(monkeypatch, assets, {"s1", "s2"})
    language = read_observations(assets, variables, {"variables": ["grambank:Y1"]})
    broad = read_observations(assets, variables, {"variables": ["dplace:X1"]})
    anchor = read_observations(
        assets, variables, {"variables": ["dplace:X1"], "society_areas": ["A"]}
    )
    inputs = {
        "language.json": frozen(language, "observations"),
        "broad.json": frozen(broad),
        "anchor.json": frozen(anchor),
    }
    declaration = dict(
        inputs=[
            {"file": "language.json", "variable_ids": ["grambank:Y1"]},
            {"file": "broad.json", "variable_ids": ["dplace:X1"]},
            {"file": "anchor.json", "variable_ids": ["dplace:X1"]},
        ],
        anchor={"file": "anchor.json", "variable_id": "dplace:X1"},
        coverage="subset",
        name="One measured society",
        description="Use two populations while retaining one anchored measurement",
        declared_type="continuous",
        values=[{"object_key": anchor.observations[0].object_key, "value": 6}],
    )

    def build(declaration):
        return build_code_measurement(
            declaration,
            inputs,
            variable_id="dplace:derived_subset",
            run_id="run",
            artifact_name="m.measurement.json",
            artifact_sha256="d" * 64,
        )

    with pytest.raises(InvalidInputError, match="explicit null"):
        build(declaration | {"coverage": "full"})
    with pytest.raises(InvalidInputError, match="from the output anchor"):
        build(
            declaration
            | {"values": [{"object_key": broad.observations[-1].object_key, "value": 6}]}
        )
    product = build(declaration)
    assert product.command.scope.society_areas == ["A"]
    assert product.source_variable_ids == ["dplace:X1", "grambank:Y1"]
    assert product.input_variable_ids == ["grambank:Y1", "dplace:X1"]
    assert len(product.observations[0].raw_record["inputs"]["dplace:X1"]) == 1

    products = {product.variable_id: product}
    transformed = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": [product.variable_id],
            "output_variable_id": "dplace:derived_subset_plus",
            "method": {"kind": "affine", "offset": 5, "unit": "score"},
        },
        products=products,
    )
    assert [row.object_id for row in transformed.observations] == ["s1"]
    products[transformed.variable_id] = transformed
    ids = ["grambank:Y1", product.variable_id, transformed.variable_id]
    for vid, expected in zip(ids[1:], [6, 11], strict=True):
        rows, _ = saved_rows(assets, variables, products, vid)
        assert rows["s1"].value == expected
        assert all(row.outside_measurement_scope for k, row in rows.items() if k != "s1")


def test_scoped_code_reduction_component_keeps_actual_input_domain(code_foundation, monkeypatch):
    from grammosaic.data.exploration.reductions import component_product, fit_reduction

    assets, variables = code_foundation
    limit_area(monkeypatch, assets, {"s1", "s2"})
    population = read_observations(
        assets,
        variables,
        {
            "variables": ["dplace:X1"],
            "society_areas": ["A"],
        },
    )
    products = {}
    for suffix in ("a", "b"):
        product = build_code_measurement(
            declaration(population, input_variable_ids=["dplace:X1"]),
            {"materials.json": frozen(population)},
            variable_id="dplace:derived_" + suffix,
            run_id="run",
            artifact_name="m.json",
            artifact_sha256="c" * 64,
        )
        products[product.variable_id] = product
    fit = fit_reduction(
        assets,
        variables,
        {
            "input_variable_ids": list(products),
            "method": {"kind": "reduction", "algorithm": "pca"},
        },
        calculation_id="synthetic-pca",
        products=products,
    )
    component = component_product(fit, 1, "dplace:derived_component")
    assert {r.object_key for r in component.observations} == {
        r.object_key for r in population.observations
    }
    products[component.variable_id] = component
    rows, _ = saved_rows(assets, variables, products, component.variable_id)
    outside = [r for k, r in rows.items() if k not in {"s1", "s2"}]
    assert outside
    assert all(r.value is None and r.outside_measurement_scope for r in outside)


def test_code_definition_has_own_identity_and_frozen_input_readings(exploration):
    from grammosaic.data.measurements.models import CategoryInterpretation

    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    local = population.variables[0].interpretation.model_copy(deep=True)
    local.id = "expert-reading"
    local.research_id = "research-a"
    local.category_rules = [
        CategoryInterpretation(
            code="Y1-9",
            semantic="mixed",
            support="project_interpreted",
            basis="Synthetic expert evidence",
            known_information="Measured fact partly known",
        )
    ]
    population.variables[0].adopted_interpretations = [local]
    data = declaration(population)
    product = build_code_measurement(
        data,
        {"materials.json": frozen(population)},
        variable_id="independent-output",
        run_id="run1",
        artifact_name="values.measurement.json",
        artifact_sha256="a" * 64,
        research_id="research-a",
    )
    assert product.definition.id == "independent-output"
    assert product.definition.research_id == "research-a"
    assert product.definition.bindings == []
    assert product.definition.evidence == []
    assert product.definition.derivation.input_interpretations["grambank:Y1"][
        -1
    ] == content_reference(local)
    assert product.input_interpretations["grambank:Y1"][-1] == local
    assert product.interpretation.measurement == content_reference(product.definition)
    assert all(
        row.semantic == "substantive" and row.physical_state == "present"
        for row in product.observations
    )


def test_named_input_files_cannot_disagree_on_exact_measurement(exploration):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    changed = population.model_copy(deep=True)
    changed.variables[0].measurement.definition = "A different scientific input"
    data = declaration(population)
    data["inputs"].append({"file": "other.json", "variable_ids": ["grambank:Y1"]})
    with pytest.raises(InvalidInputError, match="disagree"):
        build_code_measurement(
            data,
            {"materials.json": frozen(population), "other.json": frozen(changed)},
            variable_id="independent-output",
            run_id="run",
            artifact_name="values.measurement.json",
            artifact_sha256="a" * 64,
        )


def test_declared_ordinal_rank_requires_its_explicit_code_permutation(exploration):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    data = declaration(
        population,
        declared_type="ordinal",
        categories=[
            {"code": "a", "label": "Higher"},
            {"code": "b", "label": "Lower"},
        ],
    )
    for row in data["values"]:
        row["value"] = "a"
    assert build(data, population).definition.value_domain.category_order is None
    ordered = build(data | {"category_order": ["b", "a"]}, population)
    assert ordered.definition.value_domain.category_order == ["b", "a"]
    for invalid in (["a"], ["a", "a"], ["a", "unexpected"]):
        with pytest.raises(ValidationError, match="category order"):
            CodeMeasurement.model_validate(data | {"category_order": invalid})


def test_registration_does_not_silently_choose_between_adopted_columns(exploration):
    population = read_observations(*exploration, {"variables": ["grambank:Y1"]})
    original = population.variables[0]
    population = population.model_copy(
        update={
            "variables": [
                original.model_copy(update={"column_id": "material:a"}),
                original.model_copy(update={"column_id": "material:b"}),
            ]
        }
    )
    with pytest.raises(InvalidInputError, match="one adopted column"):
        build(declaration(population), population)


def test_declared_origins_keep_groups_whole_tables_and_unknowns_separate(exploration):
    assets, variables = exploration
    pop = read_observations(assets, variables, {"variables": ["grambank:Y1"]})
    data = declaration(pop)
    rows = [r for r in pop.observations if r.observation_id]
    source = {"file": "materials.json", "variable_id": "grambank:Y1"}
    assert len(rows) >= 2
    data["values"][0]["sources"] = [
        dict(source, observation_ids=[r.observation_id for r in rows[:2]])
    ]
    data["values"][1]["sources"] = [dict(source, scope="table")]
    for order in (pop, pop.model_copy(update={"observations": list(reversed(pop.observations))})):
        first, second, *_ = build(data, order).observations
        origin = first.raw_record["origins"][0]
        assert [
            first.raw_record["inputs"]["grambank:Y1"][i]["observation_id"]
            for i in origin["record_indices"]
        ] == [r.observation_id for r in rows[:2]]
        assert second.raw_record["origins"][0]["scope"] == "table"
        assert "record_indices" not in second.raw_record["origins"][0]
    for invalid in (
        dict(source, object_keys=["never-seen"]),
        dict(source, observation_ids=["unknown"]),
    ):
        data["values"][0]["sources"] = [invalid]
        with pytest.raises(InvalidInputError):
            build(data, pop)


def test_declared_group_does_not_redefine_the_output_domain(code_foundation):

    assets, variables = code_foundation
    pop = read_observations(assets, variables, {"variables": ["dplace:X1"]})
    data = declaration(pop, input_variable_ids=["dplace:X1"])
    keys = list(dict.fromkeys(r.object_key for r in pop.observations))
    data["values"][0]["sources"] = [
        dict(file="materials.json", variable_id="dplace:X1", object_keys=keys)
    ]
    product = build_code_measurement(
        data,
        {"materials.json": frozen(pop)},
        variable_id="dplace:derived_measurement",
        run_id="r",
        artifact_name="m.measurement.json",
        artifact_sha256="d" * 64,
    )
    raw = product.observations[0].raw_record
    assert len(raw["inputs"]["dplace:X1"]) > 1
    assert raw["origins"][0]["anchor_indices"] == [0]
    rows, _ = saved_rows(assets, variables, {product.variable_id: product}, product.variable_id)
    assert rows["s1"].value == 0


def limit_area(monkeypatch, assets, keys):
    installed = assets.connections.objects

    def objects(*args, **kwargs):
        return [
            {
                **o,
                "geography": {
                    **(o.get("geography") or {}),
                    "area": "A" if o["source_id"] in keys else None,
                },
            }
            for o in installed(*args, **kwargs)
        ]

    monkeypatch.setattr(assets.connections, "objects", objects)


def saved_rows(assets, catalog, products, output):
    from grammosaic.data.exploration.sampling import select_population_sample
    from grammosaic.research.common_samples import prepared_sample

    query = {"variables": ["grambank:Y1", output], "society_collection_id": "sample"}
    population = read_observations(assets, catalog, query, products=products)
    sample = select_population_sample(
        assets, population, population.observations, query["variables"]
    )
    frozen_sample = prepared_sample(population, sample)
    return {
        r.object_id: r for r in population.observations if r.variable_id == output
    }, frozen_sample.ref
