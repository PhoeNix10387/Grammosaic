"""Read retained catalog objects independently of current public source algorithms."""

import json
import random
from copy import deepcopy

import pytest

from grammosaic.data.samples.catalog_context import CATALOG_CONTEXT_VERSION, catalog_coverage
from grammosaic.data.samples.catalog_context_store import CatalogContextReader
from grammosaic.data.samples.readable_utils import key
from tests.fixtures.data.legacy_catalog_context import write_catalog_context


@pytest.fixture
def frozen_catalog(tmp_path):
    rows = []
    for source, identifier, background in (
        ("grambank", "language", False),
        ("wals", "range", True),
    ):
        rows.append(
            dict(
                object_key=key(source, identifier),
                source=source,
                table="languages.csv",
                object_id=identifier,
                catalog_background=background,
                society_collection_id=None,
                native_record=dict(ID=identifier, Glottocode="aaaa0001"),
                native_point=dict(state="missing"),
                analysis_point=dict(
                    state="valid", method="scope_medoid", latitude=1.0, longitude=2.0
                ),
                point_review_candidate=None,
                area=dict(state="assigned", area="Frozen Area"),
                classification=dict(language_classification_state="language"),
                exact_tree=dict(language_edge_mapping_state="not_matched"),
                phylogeny=dict(
                    kind="borrowed_leaf",
                    donor_tip_id="17",
                    donor_glottocode="bbbb0001",
                    reference_id="edge:17",
                ),
            )
        )
    result = dict(
        version=CATALOG_CONTEXT_VERSION,
        objects=rows,
        coverage=catalog_coverage(rows),
        references=dict(exact_edge_leaves={"bbbb0001": "17"}),
    )
    result["id"] = key(CATALOG_CONTEXT_VERSION, result)
    directory = tmp_path / "catalog"
    write_catalog_context(result, directory)
    return directory, result


def test_frozen_reads_preserve_adopted_values_without_source_or_random_draw(
    frozen_catalog, monkeypatch
):
    directory, saved = frozen_catalog
    monkeypatch.setattr(random, "Random", lambda *args: pytest.fail("Frozen read tried to redraw"))
    reader = CatalogContextReader(directory, expected_id=saved["id"])
    assert reader.page(include_background=False)["total"] == 1
    assert reader.page(source="wals")["total"] == 1
    assert reader.object("grambank", "language") == saved["objects"][0]
    assert reader.by_key(saved["objects"][0]["object_key"]) == saved["objects"][0]
    keys = [row["object_key"] for row in saved["objects"]]
    assert reader.select(keys) == {row["object_key"]: row for row in saved["objects"]}
    assert reader.object("grambank", "language")["phylogeny"]["reference_id"] == "edge:17"
    assert reader.header["coverage"] == saved["coverage"]
    with pytest.raises(KeyError):
        reader.select(["missing"])
    with pytest.raises(KeyError):
        reader.object("grambank", "missing")


def test_frozen_pointer_identity_and_write_once(frozen_catalog):
    directory, saved = frozen_catalog
    with pytest.raises(FileExistsError):
        write_catalog_context(saved, directory)
    pointer = directory.parent / "current.json"
    pointer.write_text(
        json.dumps(dict(version=saved["version"], id=saved["id"], directory="catalog"))
    )
    assert CatalogContextReader(pointer, expected_id=saved["id"]).id == saved["id"]
    with pytest.raises(ValueError, match="version changed"):
        CatalogContextReader(directory, expected_id="another")
    pointer.write_text(
        json.dumps(dict(version=saved["version"], id=saved["id"], directory="../catalog"))
    )
    with pytest.raises(ValueError, match="Invalid catalog context pointer"):
        CatalogContextReader(pointer)


def test_frozen_catalog_detects_changed_bytes_and_revokes_open_reader(frozen_catalog):
    directory, saved = frozen_catalog
    reader = CatalogContextReader(directory, expected_id=saved["id"])
    with (directory / "catalog.json").open("a") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="checksum|changed"):
        CatalogContextReader(directory)
    with pytest.raises(ValueError, match="checksum|changed"):
        reader.page()


@pytest.mark.parametrize("change", ["coverage", "donor"])
def test_fixture_rejects_inconsistent_frozen_metadata(frozen_catalog, tmp_path, change):
    _, original = frozen_catalog
    value = deepcopy(original)
    if change == "coverage":
        value["coverage"]["grambank"]["objects"] += 1
    else:
        value["objects"][0]["phylogeny"]["donor_tip_id"] = "different"
    value["id"] = key(CATALOG_CONTEXT_VERSION, {k: v for k, v in value.items() if k != "id"})
    with pytest.raises(ValueError):
        write_catalog_context(value, tmp_path / "invalid")
