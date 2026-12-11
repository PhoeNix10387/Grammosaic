"""Actual compact source reader using the existing isolated source fixture."""

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from grammosaic.data.samples.analysis_wide import write_analysis_wide
from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
from grammosaic.modeling.methods import relationship_runtime as source_binding
from tests.fixtures.data.derived_preparation import derived_preparation as derived_preparation
from tests.fixtures.data.legacy_matching import match_languages
from tests.fixtures.data.legacy_matching_population import read_matching_population
from tests.fixtures.data.measurement_readings import prepare_selected as prepare_analysis_wide
from tests.fixtures.data.preparation import entity, minimal_glottolog, observation, society
from tests.fixtures.data.preparation import sources as sources  # noqa: F401


def test_wide_rejects_unscoped_population_before_projecting_selected_y():
    from grammosaic.data.samples.analysis_wide import project_wide

    pop = NS(language_source="grambank", languages=[NS(object_id="cent2060")])
    with pytest.raises(ValueError, match="quarantined grambank range records: cent2060"):
        project_wide(
            [NS(database="grambank")], {}, pop, None, None, interpretations={}, execution_input=None
        )


def test_selected_read_save_open_and_zero_are_preserved(sources, tmp_path, monkeypatch):
    root, write = sources
    write(
        "grambank",
        ["GB059"],
        [
            observation("y1", "GB059", "l1", 0, code="GB059-0"),
            observation("y2", "GB059", "l2", None),
            observation("y3", "GB059", "l3", 1, code="GB059-1"),
        ],
        [
            entity("l1", "lang0001", Latitude=0, Longitude=0),
            entity("l2", "lang0002", Latitude=0, Longitude=0),
            entity("l3", "lang0003", Latitude=0, Longitude=0),
        ],
        codes=[
            {"ID": "GB059-0", "measure": "GB059", "Name": "0", "Description": "absent"},
            {"ID": "GB059-1", "measure": "GB059", "Name": "1", "Description": "present"},
        ],
    )
    write(
        "dplace",
        ["EA066"],
        [observation("x1", "EA066", "s1", 0, code="EA066-0")],
        [society("s1", "lang0001", Latitude=0, Longitude=0)],
        parameter_extra={"EA066": {"Contribution_ID": "sample"}},
        codes=[
            {"ID": "EA066-0", "measure": "EA066", "Name": "0", "Description": "absent"},
            {"ID": "EA066-1", "measure": "EA066", "Name": "1", "Description": "present"},
        ],
    )
    minimal_glottolog(root, ["lang0001", "lang0002", "lang0003"])
    pop = read_matching_population(
        root / "databases/prepared", language_source="grambank", society_collection_id="sample"
    )
    match = match_languages(pop)
    objects = {}
    for role, members in (("language", pop.languages), ("society", pop.societies)):
        for o in members:
            objects[o.object_key] = dict(
                name=o.object_id,
                object_id=o.object_id,
                society_collection_id="sample" if role == "society" else None,
                analysis_point={"state": "valid", "latitude": 0, "longitude": 0},
                classification={"language_classification_root_code": "F"},
                phylogeny={"reference_id": None},
                area={"area": "A"},
                glottocode=o.endpoint.glottocode if o.endpoint else None,
            )
            if role == "language" and o.object_id == "l1":
                objects[o.object_key]["phylogeny"] = {
                    "reference_id": "opaque-reference",
                    "match_kind": "parent_language_reference",
                }
    catalog = NS(
        id="catalog-test",
        check=lambda: None,
        select=lambda keys: {k: objects[k] for k in keys},
        header={
            "id": "catalog-test",
            "sources": {k: v.model_dump(mode="json") for k, v in pop.sources.items()},
            "references": [{"reference_id": "opaque-reference", "kind": "grafted_leaf"}],
            "bindings": {},
        },
    )
    h, t = prepare_analysis_wide(
        root,
        ["grambank:GB059", "dplace:EA066"],
        response_variable_id="grambank:GB059",
        society_collection_id="sample",
        catalog=catalog,
        frozen_matching=(pop, match),
    )
    assert h.language_count == 2 and len(t.rows) == 2
    assert {r["language_id"] for r in t.rows} == {"l1", "l3"}
    assert next(r for r in t.rows if r["language_id"] == "l1")["grambank:GB059"] == "GB059-0"
    assert next(r for r in t.rows if r["language_id"] == "l3")["dplace:EA066__status"] == "no_pair"
    paired = next(r for r in t.rows if r["language_id"] == "l1")
    assert paired["grambank:GB059__observation_ordinal"] == 1
    assert paired["dplace:EA066__observation_ordinal"] == 1
    assert json.loads(paired["correspondence_ids"]) == [
        candidate.correspondence_id
        for assigned in match.societies
        for candidate in assigned.candidates
        if candidate.selected
    ]
    output = tmp_path / "compact"
    write_analysis_wide(h, t, output)
    import grammosaic.data.samples.analysis_wide_reader as module
    import grammosaic.data.sources.frozen as files

    monkeypatch.setattr(module, "open_analysis_context", lambda *args, **kwargs: catalog)
    digest = files.digest
    source_reads = Counter()

    def counted_digest(path):
        if Path(path).suffix == ".sqlite":
            source_reads[Path(path)] += 1
        return digest(path)

    monkeypatch.setattr(files, "digest", counted_digest)
    reader = AnalysisWideReader.open(output, tmp_path / "catalog", expected_preparation_id=h.id)
    summary = reader.summary()
    assert summary.languages == 2
    assert summary.phylogeny_coverage.model_dump() == {
        "denominator": 2,
        "tree_languages": 1,
        "by_reference_kind": {"grafted_leaf": 1, "unresolved": 1},
        "by_match_kind": {"parent_language_reference": 1, "unresolved": 1},
        "counting_unit": "distinct_prepared_language",
        "distinct_reference_ids_by_kind": {"grafted_leaf": 1},
    }
    schema = reader.schema()
    assert schema["preparation_id"] == h.id
    original_header = h.model_dump(mode="json")
    for field in ("sources", "population_id", "matching_id", "society_collection_id", "y_rule"):
        assert schema[field] == original_header[field]
    assert schema["population_id"] == pop.id and schema["matching_id"] == match.id
    schema["sources"].clear()
    assert reader.schema()["sources"] == original_header["sources"]
    assert "grambank:GB059__usable" in reader.export_csv().splitlines()[0]
    assert "phylogeny_reference_kind" in reader.export_csv().splitlines()[0]
    assert "phylogeny_reference_kind" not in (output / "wide.csv").read_text().splitlines()[0]
    assert "grambank:GB059__usable" not in (output / "wide.csv").read_text().splitlines()[0]
    assert [
        {k: row[k] for k in original}
        for row, original in zip(reader.page().rows, t.rows, strict=True)
    ] == t.rows
    assert all(row["grambank:GB059__status"] == "usable" for row in reader.page().rows)
    assert all(row["grambank:GB059__usable"] for row in reader.page().rows)
    row = next(row for row in reader.page().rows if row["language_id"] == "l1")
    assert row["phylogeny_reference_kind"] == "grafted_leaf"
    assert row["phylogeny_match_kind"] == "parent_language_reference"
    assert (
        reader.read_location(reader.location("/measurements/grambank:GB059"))["id"]
        == "grambank:GB059"
    )
    with pytest.raises(ValueError, match="Detailed record"):
        reader.read_location(reader.location("/observations"))
    assert source_reads == {}
    # Empty X with SPDE still preserves real society membership without reading an X card.
    spatial_header, spatial_table = prepare_analysis_wide(
        root,
        ["grambank:GB059"],
        response_variable_id="grambank:GB059",
        society_collection_id="sample",
        catalog=catalog,
        frozen_matching=(pop, match),
    )
    spatial_dir = tmp_path / "spatial-only"
    write_analysis_wide(spatial_header, spatial_table, spatial_dir)
    spatial_reader = AnalysisWideReader.open(
        spatial_dir, tmp_path / "catalog", expected_preparation_id=spatial_header.id
    )
    assert len(spatial_reader.source.matching.societies) == 1
    assert len(spatial_reader.source.variables) == 1

    # Pure language preparation never asks for matching or a social source.
    catalog.page = lambda **kwargs: dict(
        total=len(pop.languages),
        rows=[
            dict(object_key=o.object_key, object_id=o.object_id, table=o.table)
            for o in pop.languages
        ],
    )
    language_header, language_table = prepare_analysis_wide(
        root,
        ["grambank:GB059"],
        response_variable_id="grambank:GB059",
        society_collection_id=None,
        catalog=catalog,
    )
    assert language_header.matching_id is None
    assert set(language_header.sources) == {"grambank"}
    assert {r["language_id"] for r in language_table.rows} == {"l1", "l3"}
    assert all(r["society_id"] is None for r in language_table.rows)
    language_dir = tmp_path / "language-only"
    write_analysis_wide(language_header, language_table, language_dir)
    language_reader = AnalysisWideReader.open(
        language_dir,
        tmp_path / "catalog",
        expected_preparation_id=language_header.id,
    )
    assert language_reader.binding().request.mode == "not_applicable"
    assert not language_reader.source.matching.societies

    with (root / "databases/prepared/grambank/records.sqlite").open("ab") as handle:
        handle.write(b"changed after the original validation")
    assert reader.summary().languages == 2
    assert reader.header.measurements["grambank:GB059"] == h.measurements["grambank:GB059"]


def test_saved_products_chain_original_and_frozen_reader(
    derived_preparation, tmp_path, monkeypatch
):
    import math

    from grammosaic.data.exploration.transforms import execute_transform
    from grammosaic.data.samples.analysis_wide import read_analysis_wide

    assets, variables, catalog = derived_preparation
    first = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": "dplace:converted",
            "method": {"kind": "affine", "multiplier": 0.1, "unit": "tens"},
        },
    )
    final = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": [first.variable_id],
            "output_variable_id": "dplace:log",
            "method": {"kind": "numeric", "function": "ln"},
        },
        products={first.variable_id: first},
    )
    products = {first.variable_id: first, final.variable_id: final}
    header, table = prepare_analysis_wide(
        assets.manifest["data_root"],
        ["grambank:Y1", "dplace:X1", final.variable_id],
        response_variable_id="grambank:Y1",
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        products=products,
    )
    assert set(header.derived_products) == {first.variable_id, final.variable_id}
    row = next(r for r in table.rows if r["society_id"] == "s1")
    assert row["dplace:X1"] == 12.5
    assert row[final.variable_id] == math.log(1.25)
    output = tmp_path / "derived-wide"
    write_analysis_wide(header, table, output)
    frozen, _, _ = read_analysis_wide(output, expected_preparation_id=header.id)
    assert frozen.derived_products[final.variable_id] == final
    # Reading uses the preparation snapshot even when the live product object changes.
    final.observations[0].value = 99
    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide_reader.open_analysis_context",
        lambda *args, **kwargs: catalog,
    )
    reader = AnalysisWideReader.open(
        output,
        tmp_path / "catalog",
        expected_preparation_id=header.id,
    )
    assert next(r for r in reader.page().rows if r["society_id"] == "s1")["dplace:log"] == math.log(
        1.25
    )
    assert reader.read_location(reader.location("/derived_products/dplace:log"))[
        "input_variable_ids"
    ] == ["dplace:converted"]
    assert reader.summary().variable_coverage["dplace:log"]["usable"] == 4
    assert reader.page({"scope": {"glottocodes": ["lang0001"]}}).total == 2
    assert reader.page({"scope": {"glottocodes": []}}).total == 0
    assert reader.page({"scope": {"excluded_family_roots": ["F"]}}).total == 0


def test_saved_undefined_reason_and_source_mismatch(derived_preparation):
    from grammosaic.data.exploration.transforms import execute_transform

    assets, variables, catalog = derived_preparation
    product = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": ["dplace:X2"],
            "output_variable_id": "dplace:logzero",
            "method": {"kind": "numeric", "function": "ln"},
        },
    )
    kwargs = dict(
        response_variable_id="grambank:Y1",
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        products={product.variable_id: product},
    )
    header, table = prepare_analysis_wide(
        assets.manifest["data_root"],
        ["grambank:Y1", product.variable_id],
        **kwargs,
    )
    row = next(r for r in table.rows if r["society_id"] == "s2")
    assert row[product.variable_id] is None
    assert row[product.variable_id + "__status"] == "transform_undefined"
    assert row[product.variable_id + "__transform_reason"] == "nonpositive_log_input"
    reader = AnalysisWideReader(
        header,
        table,
        [
            header.measurements["grambank:Y1"],
            product.definition,
        ],
        catalog,
    )
    assert (
        next(r for r in reader.page().rows if r["society_id"] == "s2")[
            product.variable_id + "__usable"
        ]
        is False
    )
    missing = product.model_copy(deep=True)
    missing.observations = []
    with pytest.raises(ValueError, match="exact original observations"):
        prepare_analysis_wide(
            assets.manifest["data_root"],
            ["grambank:Y1", product.variable_id],
            **{**kwargs, "products": {product.variable_id: missing}},
        )
    product.read_assets_id = "another-snapshot"
    with pytest.raises(ValueError, match="another read asset snapshot"):
        prepare_analysis_wide(
            assets.manifest["data_root"],
            ["grambank:Y1", product.variable_id],
            **kwargs,
        )


def test_derived_cards_bind_and_freeze_actual_model_input(
    derived_preparation, tmp_path, monkeypatch
):
    import json
    import math

    from research_methods import execution as storage

    from grammosaic.app.relationships.design import ResearchDesign, bind_design
    from grammosaic.data.exploration.transforms import execute_transform
    from grammosaic.data.samples.frozen_review import FrozenPreparationReader
    from grammosaic.modeling.methods import additive_service as service
    from grammosaic.modeling.methods.additive_support import collect_support
    from tests.fixtures.modeling.additive import reader_and_spec
    from tests.fixtures.modeling.additive_saved import fake_bm, mock_prepare_files

    assets, variables, catalog = derived_preparation
    products = {}
    for command in (
        dict(
            input_variable_ids=["dplace:X1"],
            output_variable_id="dplace:log",
            method={"kind": "numeric", "function": "ln"},
        ),
        dict(
            input_variable_ids=["dplace:Xcat"],
            output_variable_id="dplace:merged",
            method=dict(
                kind="category_merge",
                mapping=[
                    dict(from_code="cat-0", to_code="group-a", label="A"),
                    dict(from_code="cat-1", to_code="group-a", label="A"),
                    dict(from_code="cat-2", to_code="group-b", label="B"),
                ],
            ),
        ),
    ):
        product = execute_transform(assets, variables, command)
        products[product.variable_id] = product
    assert any(o.object_id == "s6" for o in products["dplace:merged"].observations)
    header, table = prepare_analysis_wide(
        assets.manifest["data_root"],
        ["grambank:Y1", *products],
        response_variable_id="grambank:Y1",
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        products=products,
    )
    assert all(r["society_id"] != "s6" for r in table.rows)
    assert any(o.object_id == "s6" for o in header.derived_products["dplace:merged"].observations)
    source = tmp_path / "formal-preparation"
    write_analysis_wide(header, table, source)
    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide_reader.open_analysis_context",
        lambda *args, **kwargs: catalog,
    )
    reader = AnalysisWideReader.open(
        source,
        tmp_path / "catalog",
        expected_preparation_id=header.id,
    )
    _, template = reader_and_spec(["continuous"])
    design = ResearchDesign.model_validate(
        dict(
            y_id="grambank:Y1",
            y_codes={"Y1-0": 0, "Y1-1": 1},
            society_collection_id="sample",
            intercept_prior=template.intercept_prior,
            scope=template.scope,
            parameters=template.parameters,
            terms=[
                dict(
                    variable_id="dplace:log",
                    kind="continuous",
                    representation_reason="saved ln",
                    unit=products["dplace:log"].definition.value_domain.unit,
                    scale=dict(kind="language_weighted_sd"),
                    prior=dict(center=0.0, sd=1.0),
                ),
                dict(
                    variable_id="dplace:merged",
                    kind="nominal",
                    representation_reason="saved merge",
                    code_ids=["group-a", "group-b"],
                    prior=dict(pairwise_log_odds_sd=1.0),
                ),
            ],
        )
    )
    measurements = [
        NS(
            variable_id=v.description.id,
            variable=v.description,
            source=reader.location(f"/measurements/{v.description.id}"),
        )
        for i, v in enumerate(reader.source.variables)
    ]
    spec = bind_design(
        design,
        NS(
            value=reader.options([v.description.id for v in reader.source.variables]),
            measurements=measurements,
        ),
    )
    catalog.header["bindings"]["tree_identity"] = "synthetic-tree"
    facts = collect_support(reader, spec)
    assert facts["counts"].contributions == 4
    assert next(r for r in facts["rows"] if r["original_society_id"] == "s1")["values"][
        "dplace:log"
    ] == math.log(12.5)
    merged = next(t for t in spec.terms if t.variable_id == "dplace:merged")
    assert {level.code_id for level in merged.levels} == {"group-a", "group-b"}
    assert {reader.read_location(level.source)["code"] for level in merged.levels} == {
        "group-a",
        "group-b",
    }
    # Only numerical resource construction/executor are synthetic; preparation,
    # codebook resolution, support, file freezing and all input readers run normally.
    catalog.header["source_table_content_ids"] = {"glottolog": {"languoids": "synthetic"}}
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *a, **k: reader)
    monkeypatch.setattr(source_binding, "build_phylogeny", lambda *a, **k: (fake_bm(reader), {}))

    def prepare_only(action, input_dir, output_dir, **kwargs):
        assert action == "prepare"
        mock_prepare_files(output_dir)

    monkeypatch.setattr(storage, "run_r", prepare_only)
    output = tmp_path / "model-input"
    view = service.prepare_saved(source, tmp_path / "catalog", spec, output, resources=None)
    saved = service.read_input(output, expected_input_id=view.input_id)
    assert saved["specification"]["terms"][0]["variable_id"] in products
    assert {c["id"] for c in json.loads((output / "codebooks.json").read_text())} == {
        "grambank:Y1",
        *products,
    }
    measurement = service.read_measurement(output, "dplace:merged", expected_input_id=view.input_id)
    assert {c["code"] for c in measurement["variable"]["value_domain"]["categories"]} == {
        "group-a",
        "group-b",
    }
    assert set(saved["derived_products"]) == set(products)
    derivation = measurement["derivation"]
    assert derivation["fixed_parameters"] == products["dplace:merged"].fixed_parameters
    assert derivation["operation_chain"] == products["dplace:merged"].operation_chain
    full_product = reader.read_location(derivation["source"])
    assert full_product == products["dplace:merged"].model_dump(mode="json")
    assert any(o["object_id"] == "s6" for o in full_product["observations"])
    assert (
        service.read_location(
            output,
            dict(input_id=view.input_id, artifact="input", pointer="/derived_products/dplace:log"),
        )["value"]["fixed_parameters"]
        == products["dplace:log"].fixed_parameters
    )
    contributions = service.read_contribution_page(output, expected_input_id=view.input_id)
    assert contributions.total == 4


def test_multi_input_saved_values_prepare_without_recalculation(derived_preparation):
    from grammosaic.data.exploration.transforms import execute_transform

    assets, variables, catalog = derived_preparation
    shifted = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": "dplace:shifted",
            "method": {"kind": "affine", "offset": 2, "unit": "test"},
        },
    )
    products = {shifted.variable_id: shifted}
    combined = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": ["dplace:X1", shifted.variable_id],
            "output_variable_id": "dplace:difference",
            "method": {"kind": "formula", "expression": "x2-x1", "unit": "test"},
        },
        products=products,
    )
    usable = next(r for r in combined.observations if r.object_id == "s1")
    assert usable.value == 2
    assert usable.raw_record["inputs"][shifted.variable_id][0]["value"] == 14.5
    # Saved values are authoritative; preparation never evaluates the expression.
    usable.value = usable.raw_value = 7.0
    products[combined.variable_id] = combined
    kwargs = dict(
        response_variable_id="grambank:Y1",
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        products=products,
    )
    _, table = prepare_analysis_wide(
        assets.manifest["data_root"], ["grambank:Y1", combined.variable_id], **kwargs
    )
    assert next(r for r in table.rows if r["society_id"] == "s1")[combined.variable_id] == 7
    logged = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": [combined.variable_id],
            "output_variable_id": "dplace:logged_composite",
            "method": {"kind": "numeric", "function": "ln"},
        },
        products=products,
    )
    assert set(logged.observations[0].raw_record["inputs"]) == {combined.variable_id}
    products[logged.variable_id] = logged
    _, chained_table = prepare_analysis_wide(
        assets.manifest["data_root"], ["grambank:Y1", logged.variable_id], **kwargs
    )
    import math

    assert next(r for r in chained_table.rows if r["society_id"] == "s1")[
        logged.variable_id
    ] == pytest.approx(math.log(7))
    combined.observations[0].raw_record["inputs"]["dplace:X1"][0]["ordinal"] = 99999
    with pytest.raises(ValueError, match="exact original input observations"):
        prepare_analysis_wide(
            assets.manifest["data_root"], ["grambank:Y1", combined.variable_id], **kwargs
        )


@pytest.mark.parametrize("mode", ["any", "all"])
def test_binary_composite_y_prepares_and_adopts_event_codes(derived_preparation, mode):
    from grammosaic.data.exploration.transforms import execute_transform
    from grammosaic.research.measurement_interpretations import product_reading
    from grammosaic.research.objects import PlanDefinition
    from grammosaic.research.plan_defaults import adopt_starting_design

    assets, variables, catalog = derived_preparation
    binary = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": ["grambank:Y1"],
            "output_variable_id": "grambank:event",
            "method": {"kind": "binary", "selected_codes": ["Y1-1"]},
        },
    )
    assert {c.code for c in binary.definition.value_domain.categories} == {"0", "1"}
    products = {binary.variable_id: binary}
    composite = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": [binary.variable_id],
            "output_variable_id": "grambank:composite",
            "method": {"kind": "composite", "mode": mode},
        },
        products=products,
    )
    products[composite.variable_id] = composite
    assert composite.definition.value_domain.declared_scale == "nominal"
    assert {r.value for r in composite.observations if r.status == "usable"} <= {"0", "1"}
    for product in (binary, composite):
        adopted = adopt_starting_design(
            PlanDefinition(y_id=product.variable_id),
            [product.variable_id],
            lambda _, product=product: [product_reading(product)],
        )
        assert adopted.y_codes == {"0": 0, "1": 1}
        _, table = prepare_analysis_wide(
            assets.manifest["data_root"],
            [product.variable_id, "dplace:X1"],
            response_variable_id=product.variable_id,
            society_collection_id="sample",
            catalog=catalog,
            read_assets=assets,
            products=products,
        )
        assert {r[product.variable_id] for r in table.rows} <= {"0", "1"}


@pytest.mark.parametrize("derived_preparation", ["environmental"], indirect=True)
def test_environmental_pca_prepares_only_explicit_society_collection(
    derived_preparation, tmp_path, monkeypatch
):
    from grammosaic.data.exploration import component_product, fit_reduction

    assets, variables, catalog = derived_preparation
    calculation = fit_reduction(
        assets,
        variables,
        {
            "input_variable_ids": ["dplace:Eco1", "dplace:Eco2"],
            "method": {"kind": "reduction", "algorithm": "pca"},
        },
        calculation_id="environmental-fit",
    )
    product = component_product(calculation, 1, "dplace:ecology")
    # The source includes another society collection, retained as original evidence.
    assert "s6" in {row.object_id for row in product.observations}
    header, table = prepare_analysis_wide(
        assets.manifest["data_root"],
        ["grambank:Y1", product.variable_id],
        response_variable_id="grambank:Y1",
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        products={product.variable_id: product},
    )
    assert header.society_collection_id == "sample"
    rows = {row["society_id"]: row for row in table.rows}
    assert "s6" not in rows
    assert rows["s2"][product.variable_id] is None
    expected = {row.object_id: row.value for row in product.observations}
    for identifier in ["s1", "s3", "s4"]:
        assert rows[identifier][product.variable_id] == expected[identifier]
    # Exact input coverage is still validated inside the selected collection.
    missing = product.model_copy(deep=True)
    missing.observations = [row for row in missing.observations if row.object_id != "s3"]
    with pytest.raises(ValueError, match="exact original objects"):
        prepare_analysis_wide(
            assets.manifest["data_root"],
            ["grambank:Y1", product.variable_id],
            response_variable_id="grambank:Y1",
            society_collection_id="sample",
            catalog=catalog,
            read_assets=assets,
            products={product.variable_id: missing},
        )

    from research_methods import execution as storage

    from grammosaic.app.relationships.design import ResearchDesign, bind_design
    from grammosaic.data.samples.frozen_review import FrozenPreparationReader
    from grammosaic.modeling.methods import additive_service as service
    from tests.fixtures.modeling.additive_saved import mock_prepare_files

    source = tmp_path / "environmental-preparation"
    write_analysis_wide(header, table, source)
    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide_reader.open_analysis_context",
        lambda *a, **k: catalog,
    )
    reader = AnalysisWideReader.open(
        source,
        tmp_path / "catalog",
        expected_preparation_id=header.id,
    )
    design = ResearchDesign.model_validate(
        {
            "y_id": "grambank:Y1",
            "y_codes": {"Y1-0": 0, "Y1-1": 1},
            "society_collection_id": "sample",
            "intercept_prior": {"center": 0.0, "sd": 1.0},
            "parameters": {"phylogeny": None, "spatial": None},
            "scope": {"family_roots": None, "society_areas": None},
            "terms": [
                {
                    "variable_id": product.variable_id,
                    "kind": "continuous",
                    "representation_reason": "frozen environmental PCA",
                    "unit": "dimensionless",
                    "scale": {"kind": "language_weighted_sd"},
                    "prior": {"center": 0.0, "sd": 1.0},
                }
            ],
        }
    )
    specification = bind_design(
        design,
        NS(
            value=reader.options([v.description.id for v in reader.source.variables]),
            measurements=[
                NS(
                    variable_id=v.description.id,
                    variable=v.description,
                    source=reader.location(f"/measurements/{v.description.id}"),
                )
                for i, v in enumerate(reader.source.variables)
            ],
        ),
    )
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *a, **k: reader)

    def prepare_only(action, input_dir, output_dir, **kwargs):
        assert action == "prepare"
        mock_prepare_files(output_dir)

    monkeypatch.setattr(storage, "run_r", prepare_only)
    catalog.header["source_table_content_ids"] = {"glottolog": {"languoids": "synthetic"}}
    output = tmp_path / "environmental-model-input"
    view = service.prepare_saved(
        source, tmp_path / "catalog", specification, output, resources=None
    )
    saved = service.read_input(output, expected_input_id=view.input_id)
    assert saved["specification"]["terms"][0]["variable_id"] == product.variable_id
    derived = saved["derived_products"][product.variable_id]
    assert derived["fixed_parameters"] == product.fixed_parameters
    assert reader.read_location(derived["source"]) == product.model_dump(mode="json")


def test_actual_adoption_scope_and_readings_stay_frozen(derived_preparation, tmp_path, monkeypatch):
    from grammosaic.data.measurements.models import CategoryInterpretation, Interpretation
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.data.samples.analysis_wide import prepare_analysis_wide as prepare
    from tests.fixtures.data.measurement_readings import selected_readings

    assets, _, catalog = derived_preparation
    root = assets.manifest["data_root"]
    ids = ["grambank:Y1", "dplace:Xcat"]
    scope = {"glottocodes": ["lang0002"], "excluded_society_areas": ["A"]}
    actual = selected_readings(root, ids, scope=scope)
    original = actual["measurements"]["grambank:Y1"]
    local = Interpretation(
        id="explicit-local-reading",
        measurement=content_reference(original),
        research_id="synthetic",
        author="expert",
        statement="This comparison retains known absence",
        basis="Synthetic expert reading",
        category_rules=[
            CategoryInterpretation(
                code="Y1-1",
                semantic="unknown",
                support="project_interpreted",
                basis="Synthetic ambiguity",
            )
        ],
    )
    actual["interpretations"][original.id].append(local)
    actual["execution_input"].materials[0].interpretations.append(content_reference(local))
    header, table = prepare(
        root,
        ids,
        response_variable_id=original.id,
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        **actual,
    )
    assert {row["language_id"] for row in table.rows} == {"l2"}
    assert all(row["society_id"] is None for row in table.rows)
    assert header.execution_input.parameters["scope"] == scope
    assert {item.object_id for item in header.scope_exclusions["languages"]} == {"l4"}
    assert all(
        item.reasons == ["scope:glottocodes"] for item in header.scope_exclusions["languages"]
    )
    assert "s3" in {item.object_id for item in header.scope_exclusions["societies"]}
    assert header.interpretations[original.id][-1] == local
    destination = tmp_path / "frozen-actual-reading"
    write_analysis_wide(header, table, destination)
    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide_reader.open_analysis_context",
        lambda *args, **kwargs: catalog,
    )
    monkeypatch.setattr(
        "grammosaic.data.sources.database.SourceDatabase.variables",
        lambda *args, **kwargs: pytest.fail("Frozen reader must not read current definitions"),
    )
    reader = AnalysisWideReader.open(
        destination,
        tmp_path / "catalog",
        expected_preparation_id=header.id,
    )
    # Changing the caller's current definition/readings does not rewrite the frozen input.
    original.name = "Changed current name"
    local.category_rules[0].semantic = "substantive"
    assert reader.header.measurements[original.id].name != original.name
    assert reader.header.interpretations[original.id][-1].category_rules[0].semantic == "unknown"
    schema = reader.schema()
    assert (
        reader.read_location(schema["measurement_readings"][original.id]["definition_source"])["id"]
        == original.id
    )
    assert (
        reader.read_location(schema["measurement_readings"][original.id]["interpretations_source"])[
            -1
        ]["category_rules"][0]["semantic"]
        == "unknown"
    )
    assert reader.page().rows[0][original.id] == "Y1-0"
