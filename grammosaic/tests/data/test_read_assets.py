"""Source locators preserve original payloads; verified assets are independent and revoked."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.read_assets import ReadAssets
from tests.fixtures.data.legacy_read_assets import build_read_assets
from tests.fixtures.data.preparation import entity, minimal_glottolog, observation, society
from tests.fixtures.data.preparation import sources as sources


@pytest.fixture
def assets(sources, tmp_path):
    root, write = sources
    for source in ("grambank", "wals"):
        write(
            source,
            ["Y"],
            [observation("same", "Y", "l1", 0), observation("same", "Y", "l1", None)],
            [entity("l1", "lang0001")],
        )
    write("dplace", ["B"], [observation("b", "B", "s1", False)], [society("s1", "lang0001")])
    output = tmp_path / "reads"
    minimal_glottolog(root, ["lang0001"])
    manifest = build_read_assets(root, output)
    return root, output, manifest


def test_locators_cards_and_concurrent_reads(assets):
    root, output, manifest = assets
    reader = ReadAssets(output, expected_id=manifest["id"])
    source = SourceDatabase(root / "databases/prepared/grambank")
    assert reader.variables(["grambank:Y"])[0] == source.variable("grambank:Y")
    with source.connect() as db:
        actual = list(reader.records("grambank", "observations.csv", ["grambank:Y"], db))
        with pytest.raises(ValueError, match="different source database"):
            list(reader.records("wals", "observations.csv", ["wals:Y"], db))
        with pytest.raises(KeyError):
            list(reader.records("grambank", "absent", ["grambank:Y"], db))
    assert [r[2] for r in actual] == list(source.records("observations.csv"))
    assert [r[0] for r in actual] == [1, 2]
    card = reader.variables(["grambank:Y"])[0]
    card.meaning.name = "changed"
    assert reader.variables(["grambank:Y"])[0].meaning.name != "changed"
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(
            v[0].id == "grambank:Y"
            for v in pool.map(lambda _: reader.variables(["grambank:Y"]), range(6))
        )
    with pytest.raises(KeyError):
        reader.variables(["grambank:absent"])
    with pytest.raises(ValueError, match="identity"):
        ReadAssets(output, expected_id="wrong")


@pytest.mark.parametrize("target", ["source", "asset", "manifest"])
def test_asset_change_revokes_handle(assets, target):
    root, output, _ = assets
    reader = ReadAssets(output)
    paths = {
        "source": root / "databases/prepared/grambank/records.sqlite",
        "asset": output / "reads.sqlite",
        "manifest": output / "manifest.json",
    }
    with paths[target].open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(ValueError, match="revoked"):
        reader.variables(["grambank:Y"])
    with pytest.raises(ValueError, match="revoked"):
        reader.check()
    with pytest.raises((ValueError, OSError)):
        ReadAssets(output)


def test_build_does_not_overwrite(assets):
    root, output, _ = assets
    with pytest.raises(FileExistsError):
        build_read_assets(root, output)


def test_card_profile_and_schema_reads_do_not_load_shared_or_area_metadata(assets):
    _, output, _ = assets
    reader = ReadAssets(output)
    assert reader._metadata == {}
    reader.variables(["grambank:Y"])
    reader.matching_profile("grambank", "sample")
    schema = reader.metadata("schemas:grambank")
    assert set(reader._metadata) == {"schemas:grambank"}
    schema.clear()
    assert reader.metadata("schemas:grambank")


def test_changes_during_asset_query_revoke_before_return(assets):
    _, output, _ = assets
    reader = ReadAssets(output)
    with (
        pytest.raises(ValueError, match="revoked"),
        reader.connect(),
        (output / "reads.sqlite").open("ab") as handle,
    ):
        handle.write(b"changed")
    with pytest.raises(ValueError, match="revoked"):
        reader.check()


def test_changes_during_observation_iteration_revoke_on_completion(assets):
    root, output, _ = assets
    reader = ReadAssets(output)
    source = SourceDatabase(root / "databases/prepared/grambank")
    with source.connect() as db:
        rows = reader.records("grambank", "observations.csv", ["grambank:Y"], db)
        next(rows)
        with source.path.open("ab") as handle:
            handle.write(b"changed")
        with pytest.raises(ValueError, match="revoked"):
            list(rows)
        assert [row[1] for row in db.execute("PRAGMA database_list")] == ["main"]


def test_frozen_profile_does_not_replay_matching_and_returns_independent_values(
    assets, monkeypatch
):
    from grammosaic.data.samples.matching import validate_matching

    _, output, _ = assets
    reader = ReadAssets(output)

    def forbid(*args, **kwargs):
        pytest.fail("Replayed matching for a byte-verified public profile")

    monkeypatch.setattr("grammosaic.data.samples.matching.validate_matching", forbid)
    population, matching = reader.matching_profile("grambank", "sample")
    validate_matching(population, matching)
    expected = population.id, matching.id
    matching.societies = ()
    population.languages = ()
    again = reader.matching_profile("grambank", "sample")
    assert (again[0].id, again[1].id) == expected
    assert again[0].languages and again[1].societies


def test_reuse_of_verified_dependency_still_revokes_on_change(assets):
    from grammosaic.data.sources.frozen import digest

    root, output, _ = assets
    reader = ReadAssets(output)
    path = root / "databases/prepared/grambank/records.sqlite"
    expected = digest(path)
    assert reader.dependency_digest(path) == expected
    # Public manifest mutation cannot modify the private verified checksum map.
    reader.manifest["dependencies"][str(path)] = "0" * 64
    assert reader.dependency_digest(path) == expected
    with path.open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(ValueError, match="revoked"):
        reader.dependency_digest(path)


def test_reopened_public_assets_reuse_proofs_and_keep_identity_boundaries(
    assets, tmp_path, monkeypatch
):
    root, output, manifest = assets
    cache = tmp_path / "private-runtime" / "proofs.json"
    first = ReadAssets(output, expected_id=manifest["id"], verification_cache=cache)
    expected = first.variables(["grambank:Y"]), first.matching_profile("grambank", "sample")
    assert first._guard.byte_verified_files > 2

    def no_hash(*args, **kwargs):
        pytest.fail("Rehashed an unchanged, already byte-verified source")

    monkeypatch.setattr("grammosaic.data.sources.frozen.digest", no_hash)
    again = ReadAssets(output, expected_id=manifest["id"], verification_cache=cache)
    assert again._guard.byte_verified_files == 0
    assert again._guard.reused_files == first._guard.byte_verified_files
    assert (
        again.variables(["grambank:Y"]),
        again.matching_profile("grambank", "sample"),
    ) == expected
    with pytest.raises(ValueError, match="identity"):
        ReadAssets(output, expected_id="wrong", verification_cache=cache)
    source = root / "databases/prepared/grambank/records.sqlite"
    with source.open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(ValueError, match="revoked"):
        again.variables(["grambank:Y"])


@pytest.mark.parametrize("source", ["grambank", "wals"])
def test_analysis_scope_precedes_matching_and_preserves_original_sources(sources, tmp_path, source):
    from grammosaic.data.samples.analysis_scope import QUARANTINED_GRAMBANK, RULE
    from grammosaic.data.samples.matching import validate_matching
    from grammosaic.data.sources.frozen import digest
    from tests.fixtures.data.legacy_matching_population import read_matching_population

    root, write = sources
    ids = ["ordinary", *sorted(QUARANTINED_GRAMBANK)]
    # Excluded Grambank records would otherwise compete for the same society;
    # the same native IDs in a different database must remain eligible.
    write(
        source,
        ["Y"],
        [observation(identifier, "Y", identifier, 1) for identifier in ids],
        [
            entity(identifier, "lang0001", Latitude=0, Longitude=10 if i == 0 else i - 1)
            for i, identifier in enumerate(ids)
        ],
    )
    write(
        "dplace",
        ["X"],
        [],
        [
            society("s1", "lang0001", Latitude=0, Longitude=0),
            society("s2", "lang0001", collection="other", Latitude=0, Longitude=0),
        ],
        contributions=[{"ID": "sample"}, {"ID": "other"}],
    )
    minimal_glottolog(root, ["lang0001"])
    paths = list((root / "databases/prepared").glob("*/records.sqlite"))
    before = {path: digest(path) for path in paths}
    output = tmp_path / "scoped-assets"
    manifest = build_read_assets(root, output)
    assert manifest["rules"]["language_scope"] == RULE
    reader = ReadAssets(output)
    for collection in ("sample", "other"):
        pop, matching = reader.matching_profile(source, collection)
        direct = read_matching_population(
            root / "databases/prepared",
            language_source=source,
            society_collection_id=collection,
        )
        assert direct == pop
        validate_matching(pop, matching)
        assert {o.object_id for o in pop.languages} == (
            {"ordinary"} if source == "grambank" else set(ids)
        )
        selected = next(
            o for o in pop.languages if o.object_key == matching.societies[0].language_object_key
        )
        assert selected.object_id == ("ordinary" if source == "grambank" else "cent2060")
        assert {link.language.object_id for link in pop.correspondences} == {
            o.object_id for o in pop.languages
        }
    assert before == {path: digest(path) for path in paths}
    assert len(
        list(SourceDatabase(root / "databases/prepared" / source).records("observations.csv"))
    ) == len(ids)
    assert {
        row["ID"]
        for row in SourceDatabase(root / "databases/prepared" / source).records("objects.csv")
    } == set(ids)


def test_assets_without_current_scope_binding_require_rebuild(assets):
    from grammosaic.data.sources.frozen import identity

    _, output, manifest = assets
    del manifest["rules"]["language_scope"]
    manifest["id"] = identity({k: v for k, v in manifest.items() if k != "id"})
    (output / "manifest.json").write_text(json.dumps(manifest))
    # The current installation reuse check opens ReadAssets, so it cannot reuse
    # a release that omitted the scope rule, even if its bytes are intact.
    with pytest.raises(ValueError, match="scientific rule version changed"):
        ReadAssets(output, expected_id=manifest["id"])


def test_profile_rejects_quarantined_members_instead_of_filtering_on_read(assets):
    from grammosaic.data.samples.matching import content_id
    from grammosaic.data.samples.matching_types import MatchingObject
    from grammosaic.data.samples.readable_utils import object_key
    from grammosaic.data.sources.frozen import digest, identity

    _, output, manifest = assets
    pop, matching = ReadAssets(output).matching_profile("grambank", "sample")
    # An otherwise consistent profile can still include an excluded, unpaired
    # catalog member; a declared scope rule must not silently bless that profile.
    pop.languages += (
        MatchingObject(
            object_key=object_key("grambank", pop.sources["grambank"], "objects.csv", "cent2060"),
            object_id="cent2060",
            table="objects.csv",
            name="Range record",
            latitude=None,
            longitude=None,
            endpoint=None,
        ),
    )
    pop.id = content_id(pop)
    matching.population_id = pop.id
    matching.id = content_id(matching)
    with sqlite3.connect(output / "reads.sqlite") as db:
        db.execute(
            "UPDATE matching_profiles SET population=?,matching=? WHERE source=?",
            (pop.model_dump_json(), matching.model_dump_json(), "grambank"),
        )
    manifest["files"]["reads.sqlite"] = digest(output / "reads.sqlite")
    manifest["id"] = identity({k: v for k, v in manifest.items() if k != "id"})
    (output / "manifest.json").write_text(json.dumps(manifest))
    reader = ReadAssets(output)
    with pytest.raises(ValueError, match="quarantined grambank range records: cent2060"):
        reader.matching_profile("grambank", "sample")
    assert not reader._matching_profiles


@pytest.mark.parametrize("collection", ["dplace-dataset-binford", "dplace-dataset-ccmc"])
def test_native_collections_are_available_when_profiles_are_built(sources, tmp_path, collection):
    from grammosaic.data.samples.preparation_selection import installed_collections
    from tests.fixtures.data.legacy_matching_population import read_matching_population

    root, write = sources
    write("wals", ["Y"], [observation("y", "Y", "l1", 0)], [entity("l1", "lang0001")])
    write(
        "dplace",
        ["B"],
        [observation("b", "B", "s1", False)],
        [society("s1", "lang0001", collection=collection)],
        contributions=[{"ID": collection}],
    )
    minimal_glottolog(root, ["lang0001"])
    population = read_matching_population(
        root / "databases/prepared", language_source="wals", society_collection_id=collection
    )
    assert [obj.object_id for obj in population.societies] == ["s1"]
    output = tmp_path / "reads"
    build_read_assets(root, output)
    reader = ReadAssets(output)
    assert installed_collections(reader, "wals") == [{"id": collection, "name": collection}]
    assert reader.matching_profile("wals", collection)[0] == population


@pytest.mark.parametrize("collection", ["dplace-dataset-binford", "dplace-dataset-ccmc"])
def test_missing_native_collection_profiles_remain_unavailable(assets, collection):
    from grammosaic.data.samples.preparation_selection import installed_collections
    from tests.fixtures.data.legacy_matching_population import read_matching_population

    root, output, _ = assets
    reader = ReadAssets(output)
    assert collection not in {item["id"] for item in installed_collections(reader, "wals")}
    with pytest.raises(ValueError, match="Unknown or inactive matching profile"):
        read_matching_population(
            root / "databases/prepared",
            language_source="wals",
            society_collection_id=collection,
            read_assets=reader,
        )


def test_relocated_sources_keep_original_asset_bindings(assets, tmp_path):
    from grammosaic.data.variables.catalog import VariableCatalog

    root, output, _ = assets
    original = root / "databases/prepared/grambank"
    original_raw = root / "public/grambank"
    source_root = tmp_path / "research-data/sources/grambank"
    source_root.mkdir(parents=True)
    destination = source_root / "data"
    original.rename(destination)
    original.symlink_to(destination, target_is_directory=True)
    original_raw.rename(source_root / "raw")
    original_raw.symlink_to(source_root / "raw", target_is_directory=True)

    reader = ReadAssets(output)
    expected = reader.variables(["grambank:Y"])[0]
    moved = SourceDatabase(destination)
    snapshot = next((source_root / "raw").iterdir())
    assert moved.variable("grambank:Y") == expected
    assert moved.variable("grambank:Y", read_assets=reader, snapshot=snapshot) == expected
    assert SourceDatabase(original).variable("grambank:Y") == expected
    catalog = VariableCatalog(root / "databases/prepared")
    assert (destination / "records.sqlite").resolve() in catalog._dependencies
    catalog.check()
    with moved.connect() as db:
        rows = list(reader.records("grambank", "observations.csv", ["grambank:Y"], db))
    assert len(rows) == 2
    assert reader.dependency_digest(destination / "records.sqlite")
    reader.check()


def test_source_snapshot_location_survives_custom_layout_relocation(assets, tmp_path):
    import os
    import shutil

    root, _, _ = assets
    original = SourceDatabase(root / "databases/prepared/grambank")
    expected = original.variable("grambank:Y")
    description = original.description()
    snapshot = root / "public/grambank" / Path(description["source"]).name
    destination = tmp_path / "portable"
    db_folder = destination / "prepared"
    raw_folder = destination / "separate-snapshots/source"
    shutil.copytree(original.path.parent, db_folder)
    shutil.copytree(snapshot, raw_folder)
    description["source"] = os.path.relpath(raw_folder, db_folder)
    description["source_location"] = {
        "path": description["source"],
        "relative_to": "prepared_directory",
    }
    with sqlite3.connect(db_folder / "records.sqlite") as db:
        db.execute(
            "UPDATE metadata SET value=? WHERE key='preparation'", (json.dumps(description),)
        )
    moved = tmp_path / "moved"
    destination.rename(moved)
    actual = SourceDatabase(moved / "prepared").variable("grambank:Y")
    assert actual.meaning == expected.meaning
    assert actual.id == expected.id
