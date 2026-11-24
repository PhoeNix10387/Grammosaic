"""Native foundation preparation remains independent from mutable public sources."""

import pytest

from grammosaic.data.samples.foundation_context import (
    freeze_foundation_context,
    open_analysis_context,
)


def test_frozen_context_independence_and_integrity(tmp_path):
    objects = [
        dict(
            object_key="grambank:a",
            object_id="a",
            source="grambank",
            language_reference=dict(reference_id="tree:a", match_kind="grafted_leaf"),
        )
    ]
    context = freeze_foundation_context(
        tmp_path / "context",
        objects=objects,
        sources={},
        references=[dict(reference_id="tree:a", kind="grafted_leaf")],
        phylogeny=dict(nodes=[dict(node_id="a", parent_id="root", branch_length="2")]),
        classification_nodes=[],
        provenance={},
    )
    objects[0]["object_id"] = "changed"
    reopened = open_analysis_context(context.directory, expected_id=context.id)
    assert reopened.by_key("grambank:a")["object_id"] == "a"
    selected = reopened.select(["grambank:a"])
    selected["grambank:a"]["object_id"] = "changed again"
    assert reopened.by_key("grambank:a")["object_id"] == "a"
    assert reopened.header["phylogeny"]["nodes"][0]["parent_id"] == "root"
    with pytest.raises(ValueError, match="identity"):
        open_analysis_context(context.directory, expected_id="different")
    (context.directory / "context.json").write_text("{}")
    from grammosaic.data.sources.frozen import FrozenAssetChangedError

    with pytest.raises(FrozenAssetChangedError):
        context.check()


def test_missing_frozen_object_is_never_replaced(tmp_path):
    context = freeze_foundation_context(
        tmp_path / "context",
        objects=[],
        sources={},
        references=[],
        phylogeny={},
        classification_nodes=[],
        provenance={},
    )
    with pytest.raises(KeyError):
        context.select(["grambank:absent"])


def test_installed_foundation_round_trip_without_public_reads(tmp_path, monkeypatch):
    from pathlib import Path

    from grammosaic.data.measurements.models import Adoption, ExecutionInput
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.data.samples.analysis_wide import write_analysis_wide
    from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
    from grammosaic.data.samples.foundation_preparation import prepare_foundation_wide
    from grammosaic.data.sources.foundation import FoundationData

    root = Path(__file__).resolve().parents[3] / "research-data"
    if not (root / "associations").exists():
        pytest.skip("Optional read-only research-data release is not installed")
    foundation = FoundationData(root)
    ids = ["grambank:GB059", "dplace:EA066"]
    definitions = {v: foundation.definition(v) for v in ids}
    readings = {v: [default_interpretation(d)] for v, d in definitions.items()}
    execution = ExecutionInput(
        research_id="r",
        execution_id="e",
        parameters={"scope": {}},
        materials=[
            Adoption(
                research_id="r",
                material_id=v.replace(":", "-"),
                measurement=content_reference(definitions[v]),
                interpretations=[content_reference(i) for i in readings[v]],
            )
            for v in ids
        ],
    )
    header, table, context = prepare_foundation_wide(
        foundation,
        ids,
        response_variable_id=ids[0],
        society_collection_id="dplace-dataset-ea",
        measurements=definitions,
        interpretations=readings,
        execution_input=execution,
        context_directory=tmp_path / "context",
    )
    assert header.language_count > 1000
    assert any(r["society_id"] is None and r[ids[1] + "__status"] == "no_pair" for r in table.rows)
    assert all(k.startswith("grambank:") for k in header.object_keys["language"].values())
    write_analysis_wide(header, table, tmp_path / "wide")
    monkeypatch.setattr(
        FoundationData, "open", lambda *_: pytest.fail("Frozen read used public sources")
    )
    reader = AnalysisWideReader.open(
        tmp_path / "wide", context.directory, expected_preparation_id=header.id
    )
    assert reader.summary().languages == header.language_count
    assert reader.catalog.header["phylogeny"]["nodes"]
    topology = reader.classification_topology()
    assert topology.language_count == header.language_count
    assert topology.nodes and any(n.name for n in topology.nodes)
    from grammosaic.data.samples.language_area import read_language_areas

    areas = read_language_areas(
        reader.catalog, [o.object_key for o in reader.source.population.languages]
    )
    assert areas and any(o["area"] for o in areas.values())


def _installed_foundation():
    from pathlib import Path

    from grammosaic.data.sources.foundation import FoundationData

    root = Path(__file__).resolve().parents[3] / "research-data"
    if not (root / "associations").exists():
        pytest.skip("Optional read-only research-data release is not installed")
    return FoundationData(root)


def _execution(definitions, readings, scope):
    from grammosaic.data.measurements.models import Adoption, ExecutionInput
    from grammosaic.data.measurements.store import content_reference

    return ExecutionInput(
        research_id="r",
        execution_id="e",
        parameters={"scope": scope},
        materials=[
            Adoption(
                research_id="r",
                material_id=v.replace(":", "-"),
                measurement=content_reference(d),
                interpretations=[content_reference(i) for i in readings[v]],
            )
            for v, d in definitions.items()
        ],
    )


def test_native_derived_reading_and_scope_are_frozen(tmp_path, monkeypatch):
    from grammosaic.data.exploration.transforms import execute_transform
    from grammosaic.data.measurements.models import CategoryInterpretation, Interpretation
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.data.samples.analysis_wide import write_analysis_wide
    from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
    from grammosaic.data.samples.foundation_preparation import prepare_foundation_wide
    from grammosaic.data.variables.catalog import FoundationCatalog

    foundation = _installed_foundation()
    catalog = FoundationCatalog(foundation.root)
    products = {}
    for source, output in [
        ("grambank:GB059", "grambank:test-y"),
        ("dplace:EA066", "dplace:test-x"),
    ]:
        definition = foundation.definition(source)
        substantive = {
            r.code
            for r in default_interpretation(definition).category_rules
            if r.semantic == "substantive"
        }
        product = execute_transform(
            foundation,
            catalog,
            dict(
                input_variable_ids=[source],
                output_variable_id=output,
                method=dict(
                    kind="category_merge",
                    mapping=[
                        dict(from_code=str(c.code), to_code=str(i % 2))
                        for i, c in enumerate(definition.value_domain.categories)
                        if c.code in substantive
                    ],
                ),
            ),
        )
        products[output] = product
    definitions = {v: p.definition for v, p in products.items()}
    readings = {v: [p.interpretation] for v, p in products.items()}
    yid, xid = "grambank:test-y", "dplace:test-x"
    local = Interpretation(
        id="local-y-reading",
        measurement=content_reference(definitions[yid]),
        research_id="r",
        author="researcher",
        statement="Exclude one derived code",
        basis="Explicit test reading",
        category_rules=[
            CategoryInterpretation(
                code="0",
                semantic="unknown",
                support="project_interpreted",
                basis="Research judgement",
            )
        ],
    )
    readings[yid].append(local)
    eligible = [
        r
        for r in products[yid].observations
        if r.status == "usable" and r.value == "1" and r.glottocode
    ]
    assert eligible
    selected = eligible[0]
    scope = {"glottocodes": [selected.glottocode]}
    execution = _execution(definitions, readings, scope)
    header, table, context = prepare_foundation_wide(
        foundation,
        list(definitions),
        response_variable_id=yid,
        society_collection_id="dplace-dataset-ea",
        measurements=definitions,
        interpretations=readings,
        execution_input=execution,
        products=products,
        context_directory=tmp_path / "context",
    )
    assert table.rows and {r[yid] for r in table.rows} == {"1"}
    assert header.scope_exclusions["languages"]
    assert header.interpretations[yid][-1] == local
    assert header.execution_input.parameters["scope"] == scope
    assert header.derived_products[xid].definition == products[xid].definition
    write_analysis_wide(header, table, tmp_path / "wide")
    # Later live product, scope and interpretation edits cannot rewrite the saved adoption.
    products[yid].observations.clear()
    readings[yid].clear()
    execution.parameters["scope"] = {}
    monkeypatch.setattr(type(foundation), "open", lambda *_: pytest.fail("Public source read"))
    reader = AnalysisWideReader.open(
        tmp_path / "wide", context.directory, expected_preparation_id=header.id
    )
    assert reader.header.interpretations[yid][-1] == local
    assert reader.header.execution_input.parameters["scope"] == scope
    assert reader.header.derived_products[yid].observations
    assert reader.classification_topology().language_count == header.language_count


def test_y_only_preparation_preserves_unpaired_languages(tmp_path, monkeypatch):
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.samples.analysis_wide import write_analysis_wide
    from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
    from grammosaic.data.samples.foundation_preparation import prepare_foundation_wide

    foundation = _installed_foundation()
    yid = "grambank:GB059"
    definitions = {yid: foundation.definition(yid)}
    readings = {yid: [default_interpretation(definitions[yid])]}
    execution = _execution(definitions, readings, {})
    header, table, context = prepare_foundation_wide(
        foundation,
        [yid],
        response_variable_id=yid,
        society_collection_id=None,
        measurements=definitions,
        interpretations=readings,
        execution_input=execution,
        context_directory=tmp_path / "context",
    )
    assert header.language_count > 1000
    assert header.matching_id is None and header.society_collection_id is None
    assert all(r["society_id"] is None for r in table.rows)
    assert "dplace" not in header.sources
    write_analysis_wide(header, table, tmp_path / "wide")
    monkeypatch.setattr(type(foundation), "open", lambda *_: pytest.fail("Public source read"))
    reader = AnalysisWideReader.open(
        tmp_path / "wide", context.directory, expected_preparation_id=header.id
    )
    assert reader.summary().no_pair_languages == header.language_count
    assert reader.classification_topology().language_count == header.language_count
