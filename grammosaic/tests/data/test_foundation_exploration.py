"""Native foundation exploration retains source populations and meanings."""

import pytest

from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.measurements.foundation import FoundationMeasurementSource
from grammosaic.data.sources.foundation import FoundationData
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.code_foundation import code_foundation as code_foundation


def test_overlapping_first_reads_share_only_the_installed_metadata(code_foundation, monkeypatch):
    from collections import Counter
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from research_data import snapshot

    from grammosaic.data.samples import identity

    data, _ = code_foundation
    calls = Counter()
    original_digest = snapshot.prepared_digest
    original_objects = data.connections.objects
    original_key = identity.key
    first_read = Barrier(4)

    def digest(path):
        calls[path] += 1
        return original_digest(path)

    def objects(**kw):
        calls["source"] += 1
        return original_objects(**kw)

    def fingerprint(*parts):
        calls["nodes"] += 1
        return original_key(*parts)

    monkeypatch.setattr(snapshot, "prepared_digest", digest)
    monkeypatch.setattr(identity, "key", fingerprint)
    monkeypatch.setattr(data.connections, "objects", objects)

    def load(_):
        first_read.wait(timeout=10)
        connections = data.connections
        return (
            data.id, connections.classification_content_id,
            connections.classification_nodes(), connections.observation_endpoints("grambank"),
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        values = list(pool.map(load, range(4)))
    assert all(item[:2] == values[0][:2] for item in values)
    assert all(item[2] is values[0][2] and item[3] is values[0][3] for item in values)
    files = {path: 1 for path, _ in data._installation.values()}
    assert calls == {**files, "source": 1, "nodes": 1}


def test_classification_warmup_is_nonblocking_and_retryable(code_foundation, monkeypatch):
    from threading import Event

    from grammosaic.app.assets import DataAssets

    data, _ = code_foundation
    assets = DataAssets(data)
    nodes = data.connections.classification_nodes
    entered, release = Event(), Event()

    def unavailable():
        entered.set()
        assert release.wait(timeout=10)
        raise OSError("test classification unavailable")

    try:
        monkeypatch.setattr(data.connections, "classification_nodes", unavailable)
        pending = assets.prewarm_classification()
        assert entered.wait(timeout=10)
        assert assets.status()["state"] == "ready"
        release.set()
        assert pending.result(timeout=10) is None
        monkeypatch.setattr(data.connections, "classification_nodes", nodes)
        retry = assets.prewarm_classification().result(timeout=10)
        assert retry == data.connections.classification_content_id
        assert data.connections.classification_content_id
    finally:
        release.set()
        assets.close()


def test_only_fixed_population_metadata_is_reused(code_foundation, monkeypatch):
    from grammosaic.data.samples import identity
    from grammosaic.data.sources.frozen import FrozenAssetChangedError

    data, catalog = code_foundation
    connections = data.connections
    expected = identity.key("nodes", connections.classification_nodes())
    calls = []
    original_key = identity.key
    original_objects = connections.objects

    def fingerprint(*parts):
        if parts[0] == "nodes":
            calls.append("nodes")
        return original_key(*parts)

    def read_objects(*args, **kwargs):
        calls.append(kwargs.get("source"))
        return original_objects(*args, **kwargs)

    monkeypatch.setattr(identity, "key", fingerprint)
    monkeypatch.setattr(connections, "objects", read_objects)
    query = {"variables": ["grambank:Y1"]}
    initial = read_observations(data, catalog, query)
    assert initial.topology.glottolog_table_content_id == expected
    assert initial.observations
    first = initial.observations[0]
    original = first.name
    first.name = "edited in this view only"
    empty = read_observations(data, catalog, {**query, "family_roots": []})
    again = read_observations(data, catalog, query)
    assert not empty.observations
    assert again.observations[0].name == original
    assert again.topology.glottolog_table_content_id == expected
    assert calls.count("nodes") == calls.count("grambank") == 1

    # The tiny fixture has its own installation. A replacement must invalidate it.
    (data.root / "databases/glottolog/prepared/data.sqlite").touch()
    with pytest.raises(FrozenAssetChangedError):
        read_observations(data, catalog, query)


@pytest.fixture(scope="module")
def data(public_data_root):
    pytest.importorskip("research_data.linking.language_society")
    if not (public_data_root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation assets unavailable")
    return FoundationData(public_data_root)


def test_dataset_and_collection_are_distinct(data):
    population = read_observations(
        data,
        None,
        {
            "variables": ["dplace:EA066", "dplace:BirdRichness"],
            "society_collection_id": "dplace-dataset-ea",
        },
    )
    assert [v.coverage.units for v in population.variables] == [1291, 1291]
    assert {v.collection_id for v in population.variables} == {"dplace-dataset-ea"}
    assert all(
        r.object_key == f"dplace:dplace-dataset-ea:{r.object_id}" for r in population.observations
    )
    assert all(v.object_binding.object_fields == ["society_id"] for v in population.variables)
    assert population.topology.language_count == 0


def test_full_language_population_includes_excluded_and_own_geography(data):
    population = read_observations(data, None, {"variables": ["grambank:GB020"]})
    objects = {o["object_id"]: o for o in data.connections.objects(source="grambank")}
    assert {r.object_key for r in population.observations} == set(objects)
    excluded = {k for k, o in objects.items() if not o["language_reference"]["eligible"]}
    assert excluded and excluded <= {r.object_key for r in population.observations}
    assert population.variables[0].coverage.unobserved_units > 0
    assert population.topology.language_count == len(objects)
    assert all(n.id.startswith("glottolog:") for n in population.topology.nodes)
    for row in population.observations:
        geography = objects[row.object_key]["geography"]
        assert row.society_area == geography["area"]
        assert row.latitude == (
            float(geography["latitude"]) if geography["coordinate_status"] == "valid" else None
        )


def test_duplicate_null_and_absent_records_stay_distinct(data, monkeypatch):
    original = FoundationMeasurementSource.observation_records
    captured = {}

    def synthetic(self, measurement, binding=None):
        records = list(original(self, measurement, binding))
        first, second, third = (r[0] for r in records[:3])
        captured.update(
            first=first.conditions["object_id"],
            second=second.conditions["object_id"],
            third=third.conditions["object_id"],
        )
        yield records[0]
        yield first.model_copy(update={"source_id": "synthetic-duplicate"}), records[0][1]
        yield second.model_copy(update={"physical_state": "null", "value": None, "code": None}), records[1][1]
        yield from (
            r for r in records[3:] if r[0].conditions["object_id"] != third.conditions["object_id"]
        )

    monkeypatch.setattr(FoundationMeasurementSource, "observation_records", synthetic)
    population = read_observations(data, None, {"variables": ["grambank:GB020"]})
    rows = population.observations
    duplicates = [r for r in rows if r.object_key == captured["first"]]
    assert len(duplicates) == 2
    assert all(r.unit_observation_count == 2 and r.unit_usable is None for r in duplicates)
    assert next(r for r in rows if r.object_key == captured["second"]).physical_state == "null"
    absent = next(r for r in rows if r.object_key == captured["third"])
    assert absent.status == "no_observation" and absent.raw_record is None
    assert population.variables[0].coverage.multiple_observation_units == 1


def test_scope_uses_source_classification_and_endpoint_area(data):
    all_languages = read_observations(data, None, {"variables": ["grambank:GB020"]})
    root = next(r.family_root for r in all_languages.observations if r.family_root)
    scoped = read_observations(
        data, None, {"variables": ["grambank:GB020"], "family_roots": [root]}
    )
    assert scoped.observations
    assert all(r.family_root == root for r in scoped.observations)
    excluded = read_observations(
        data, None, {"variables": ["grambank:GB020"], "excluded_family_roots": [root]}
    )
    assert not any(r.family_root == root for r in excluded.observations)
    society = read_observations(
        data, None, {"variables": ["dplace:EA066"], "society_areas": ["S Africa"]}
    )
    assert society.observations and all(r.society_area == "S Africa" for r in society.observations)
    with pytest.raises(InvalidInputError):
        read_observations(
            data, None, {"variables": ["grambank:GB020"], "family_roots": ["edge:bad"]}
        )


def test_unknown_scope_keeps_unknown_membership(data, monkeypatch):
    # Simulate a different installation without changing the shared reader's population.
    data = FoundationData(data.root)
    original = data.connections.objects

    def unknown(*args, **kwargs):
        objects = original(*args, **kwargs)
        obj = dict(objects[0])
        obj.update(glottocode=None, geography={**obj["geography"], "area": None})
        return [obj, *objects[1:]]

    monkeypatch.setattr(data.connections, "objects", unknown)
    language = read_observations(
        data,
        None,
        {
            "variables": ["grambank:GB020"],
            "family_roots": ["__unknown__"],
            "glottocodes": ["__unknown__"],
        },
    )
    assert len(language.observations) == 1 and language.observations[0].glottocode is None
    society = read_observations(
        data, None, {"variables": ["dplace:BirdRichness"], "society_areas": ["__unknown__"]}
    )
    assert society.observations and all(r.society_area is None for r in society.observations)


def test_saved_definition_and_derived_projection_keep_canonical_identity(data):
    from grammosaic.data.exploration.transforms import TransformCommand, execute_transform
    from grammosaic.data.variables.catalog import FoundationCatalog

    catalog = FoundationCatalog(data.root)

    identity = "dplace:BirdRichness"
    definition = data.definition(identity).model_copy(
        update={"name": "Frozen scientific definition"}
    )
    source = read_observations(
        data, None, {"variables": [identity]}, measurement_definitions={identity: definition}
    )
    assert source.variables[0].measurement.name == "Frozen scientific definition"
    product = execute_transform(
        data,
        catalog,
        TransformCommand(
            input_variable_ids=[identity],
            output_variable_id="dplace:bird-log",
            method={"kind": "numeric", "function": "ln"},
        ),
    )
    result = read_observations(
        data, None, {"variables": [product.variable_id]}, products={product.variable_id: product}
    )
    assert {r.object_key for r in result.observations} == {
        r.object_key for r in source.observations
    }
    assert all(r.object_key.startswith("dplace:dplace-dataset-") for r in result.observations)
    assert result.variables[0].measurement == product.definition


def test_adopted_interpretation_projects_saved_native_codes(data):
    from grammosaic.data.measurements.models import CategoryInterpretation, Interpretation
    from grammosaic.data.measurements.store import content_reference

    identity = "grambank:GB020"
    definition = data.definition(identity)
    original = read_observations(data, None, {"variables": [identity]})
    code = next(r.raw_code for r in original.observations if r.status == "usable")
    adoption = Interpretation(
        id="research:adopted-native-code",
        measurement=content_reference(definition),
        author="researcher",
        statement="Treat this code as unresolved in this research",
        basis="scientific review",
        category_rules=[
            CategoryInterpretation(
                code=code,
                semantic="unknown",
                support="project_interpreted",
                basis="review",
            )
        ],
    )
    projected = read_observations(
        data,
        None,
        {"variables": [identity]},
        measurement_definitions={identity: definition},
        interpretations={identity: [adoption]},
    )
    changed = [r for r in projected.observations if r.raw_code == code]
    assert changed and all(r.status == "unknown" and r.value is None for r in changed)
    assert {r.object_key for r in projected.observations} == {
        r.object_key for r in original.observations
    }
    assert projected.variables[0].adopted_interpretations == [adoption]
