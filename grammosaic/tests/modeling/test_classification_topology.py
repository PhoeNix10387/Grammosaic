"""Read-only classification against the existing compact-wide fixture and source store."""

from copy import deepcopy

import pytest

from grammosaic.data.samples.classification_topology import read_classification_topology
from tests.fixtures.modeling.classification_topology import example as example  # noqa: F401


def test_original_nodes_members_and_unknowns_are_preserved(example):
    reader, root, _ = example
    before = deepcopy(reader.table.rows)
    result = read_classification_topology(reader, data_root=root)
    assert result.binding.source_preparation_id == reader.header.id
    assert result.binding.catalog_context_id == reader.catalog.id
    assert result.language_count == result.reference_languages == 8
    assert result.unknown_language_count == 3
    mappings = {m.language_id: m for m in result.languages}
    assert mappings["a"].node_id == mappings["b"].node_id == "glottolog:lang0001"
    assert mappings["language2"].node_id == "glottolog:dial0001"
    assert mappings["language4"].state == "missing_glottocode"
    assert mappings["language5"].state == "node_not_found"
    assert mappings["language6"].state == "incomplete_path"
    assert mappings["language6"].missing_node_ids == ["glottolog:lost0001"]
    assert result.missing_node_ids == ["glottolog:lost0001"]
    nodes = {n.id: n for n in result.nodes}
    assert nodes["glottolog:lang0001"].name == "First language"
    assert nodes["glottolog:dial0001"].level == "dialect"
    assert nodes["glottolog:part0001"].parent_id == "glottolog:lost0001"
    assert nodes["glottolog:isol0001"].parent_id is None
    assert not any(e.child_id == "glottolog:part0001" for e in result.edges)
    assert "glottolog:part0001" in result.display_root_ids  # fragment, not a new family root
    assert all("length" not in n.model_dump() for n in result.nodes)
    assert all("length" not in e.model_dump() for e in result.edges)
    assert reader.table.rows == before


def test_actual_subtree_keeps_ancestors_but_not_unselected_descendants(example):
    reader, root, _ = example
    result = reader.classification_topology(language_ids=["language2"], data_root=root)
    assert {n.id for n in result.nodes} == {
        "glottolog:fami0001",
        "glottolog:lang0001",
        "glottolog:dial0001",
    }
    assert {(e.parent_id, e.child_id) for e in result.edges} == {
        ("glottolog:fami0001", "glottolog:lang0001"),
        ("glottolog:lang0001", "glottolog:dial0001"),
    }
    assert result.display_root_ids == ["glottolog:fami0001"]
    assert {n.id for n in result.nodes if not n.ancestor_only} == {"glottolog:dial0001"}
    assert [m.language_id for m in result.languages] == ["language2"]
    assert (
        reader.classification_topology(language_ids=["b"], data_root=root).nodes
        == reader.classification_topology(language_ids=["a"], data_root=root).nodes
    )


def test_same_wide_scope_and_language_intersection_include_empty_views(example):
    reader, root, _ = example
    query = {"scope": {"family_roots": ["fami0001"]}}
    result = reader.classification_topology(query, data_root=root)
    assert {m.language_id for m in result.languages} == {"a", "b", "language2", "language7"}
    assert "glottolog:isol0001" not in {n.id for n in result.nodes}
    outside = reader.classification_topology(query, language_ids=["language3"], data_root=root)
    assert outside.nodes == outside.languages == outside.edges == []
    empty = reader.classification_topology(language_ids=[], data_root=root)
    assert empty.nodes == empty.languages == empty.edges == []
    assert empty.reference_languages == 8 and empty.language_count == 0
    for ids in (["absent-language"], ["a", "a"], "a"):
        with pytest.raises(ValueError, match="language IDs"):
            reader.classification_topology(language_ids=ids, data_root=root)
    with pytest.raises(ValueError, match="Unknown group"):
        reader.classification_topology({"scope": {"family_roots": ["absent"]}}, data_root=root)


@pytest.mark.parametrize("field", ["source", "content"])
def test_original_glottolog_binding_cannot_be_replaced(example, field):
    reader, root, _ = example
    if field == "source":
        reader.catalog.header["sources"]["glottolog"]["version"] = "another-version"
    else:
        reader.catalog.header["source_table_content_ids"]["glottolog"]["languoids"] = (
            "another-content"
        )
    with pytest.raises(ValueError, match="differs from the original catalog"):
        reader.classification_topology(data_root=root)


def test_original_catalog_path_conflict_is_not_hidden_as_unknown(example):
    reader, root, _ = example
    original = reader.catalog_contexts()[reader.source.population.languages[0].object_key]
    original["classification_path"] = ["fami0001", "made-up-parent", "lang0001"]
    with pytest.raises(ValueError, match="ancestor path differ"):
        reader.classification_topology(language_ids=["a"], data_root=root)
