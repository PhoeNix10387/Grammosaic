"""Check published trees, exact source text, branches and root-preserving subsets."""

from decimal import Decimal

import pytest
from research_data.edge import EdgeReader
from research_data.preprocessing.edge import _parse, prepare
from research_data.source_catalog import SOURCE_FORMATS, pinned_sources, source_format
from snapshot_paths import pinned_upstream

SOURCE = pinned_upstream("edge") / "summary.tree"


def test_edge_archive_is_checked_against_release_version():
    lock = pinned_sources()["edge"]
    source = {"provenance": lock}
    metadata = {"source": source, "tables": {}, "format": SOURCE_FORMATS["edge"]}
    assert source_format(metadata) == SOURCE_FORMATS["edge"]
    source["provenance"] = {**lock, "version": "wrong"}
    with pytest.raises(ValueError, match="archive and revision"):
        source_format(metadata)


def test_published_trees_roundtrip(tmp_path):
    if not SOURCE.exists():
        pytest.skip("Local EDGE summary source is unavailable")
    prepare(SOURCE, tmp_path)
    parsed, translation = _parse(SOURCE.read_text())
    with EdgeReader(tmp_path / "data.sqlite") as db:
        assert db.rawtree().encode("utf-8") == SOURCE.read_bytes()
        assert len(list(db.languages())) == 6636
        assert [t["tree_id"] for t in db.trees()] == ["STATE_1", "STATE_0"]
        for original in parsed:
            result = db.tree(original.name)
            assert len(result["nodes"]) == 13271
            assert len(result["edges"]) == 13270
            assert len(result["leaves"]) == 6636
            assert {r["source_label"] for r in result["leaves"]} == set(
                translation.values()
            )
            for node, published in zip(
                result["nodes"], original.newick.walk(), strict=True
            ):
                assert node["source_name"] == published.name
                assert node["branch_length_raw"] == published._length
                assert node["branch_length"] == (
                    Decimal(published._length)
                    if published._length is not None
                    else None
                )
                assert node["comments"] == published.comments
            by_id = {r["node_id"]: r for r in result["nodes"]}
            root = result["tree"]["root_id"]
            assert by_id[root]["parent_id"] is None
            assert all(
                e["parent_id"] in by_id and e["child_id"] in by_id
                for e in result["edges"]
            )
            subset = db.tree(original.name, ["1", "87"])
            assert len(subset["leaves"]) == 2
            assert subset["tree"]["root_id"] == root
            subset_ids = {r["node_id"] for r in subset["nodes"]}
            for leaf in subset["leaves"]:
                current = leaf["node_id"]
                while current is not None:
                    assert current in subset_ids
                    current = by_id[current]["parent_id"]
            assert all(n == by_id[n["node_id"]] for n in subset["nodes"])
        assert db.trees()[0]["annotated_node_count"] == 13271
        assert db.trees()[1]["annotated_node_count"] == 0
        with pytest.raises(KeyError):
            db.tree("unknown")
        with pytest.raises(KeyError):
            db.tree("STATE_1", ["missing"])
        with pytest.raises(ValueError):
            db.tree("STATE_1", [])
    with pytest.raises(FileExistsError):
        prepare(SOURCE, tmp_path)


def test_quoted_translate_and_missing_lengths(tmp_path):
    source = tmp_path / "example.tree"
    source.write_text(
        "#NEXUS\nBegin trees;\nTranslate\n1 'abcd1234_Language(A)_Family',\n2 efgh5678_Other_Family\n;tree source = (1[&note=one]:1.000000000000000000001,2)Root:0.0;End;\n"
    )
    prepare(source, tmp_path / "prepared")
    with EdgeReader(tmp_path / "prepared/data.sqlite") as db:
        result = db.tree("source")
        assert result["nodes"][0]["source_name"] == "Root"
        assert result["nodes"][1]["branch_length"] == Decimal("1.000000000000000000001")
        assert result["nodes"][2]["branch_length"] is None
        root, tip, _ = result["nodes"]
        anchored = db.tree("source", node_ids=[root["node_id"]])
        assert anchored["nodes"] == [root] and not anchored["leaves"] and not anchored["edges"]
        assert db.tree("source", node_ids=[tip["node_id"]]) == db.tree("source", ["1"])
        assert not db.tree("source", node_ids=[])["nodes"]
        with pytest.raises(KeyError, match="Unknown EDGE nodes"):
            db.tree("source", node_ids=["not-on-this-tree"])
        with pytest.raises(ValueError, match="either"):
            db.tree("source", ["1"], node_ids=[tip["node_id"]])
        assert db.rawtree() == source.read_text()
