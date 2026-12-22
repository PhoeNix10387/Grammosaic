"""Inventory follows selected metadata without touching scientific runtime assets."""

import hashlib
import json
import sqlite3
from types import SimpleNamespace

import pytest
from research_data.source_catalog import PUBLIC_SOURCES
from research_data.source_tools import ASSOCIATIONS

from grammosaic.config import ResourceConfig
from scripts.ops import inventory_resources as resources


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(value).encode()
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def database(path, tables, *, metadata=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        for name, count in tables.items():
            db.execute(f'CREATE TABLE "{name}" (id INTEGER)')
            db.executemany(f'INSERT INTO "{name}" VALUES (?)', [(i,) for i in range(count)])
        if metadata is not None:
            db.execute("CREATE TABLE metadata (key TEXT, value TEXT)")
            db.executemany(
                "INSERT INTO metadata VALUES (?,?)",
                [(k, json.dumps(v)) for k, v in metadata.items()],
            )


@pytest.fixture
def installed(tmp_path, monkeypatch):
    config = ResourceConfig(
        research_data_root=tmp_path / "foundation",
        literature_root=tmp_path / "library",
        runtime_root=tmp_path / "runtime",
        data_root=tmp_path / "unused-legacy-data",
        variable_search_root=tmp_path / "custom-search",
    )
    for name in PUBLIC_SOURCES:
        database(
            config.research_data_root / "databases" / name / "prepared/data.sqlite",
            {"observations": 3},
            metadata={
                "format": name + "-v2",
                "tables": {"observations": {}},
                "source": {"snapshot_commit": "selected-source"},
            },
        )
    for name in ASSOCIATIONS:
        database(
            config.research_data_root / "associations" / name / "prepared/data.sqlite",
            {"objects": 2},
            metadata={"format": name + "-v1"},
        )
    database(
        config.literature_root / "releases/selected-literature/catalog.sqlite",
        dict.fromkeys(("works", "documents", "representations", "source_passages"), 2),
    )
    with sqlite3.connect(config.literature_root / "releases/selected-literature/catalog.sqlite") as db:
        db.execute("CREATE TABLE document_state (hybrid_indexed INTEGER, search_allowed INTEGER)")
        db.execute("INSERT INTO document_state VALUES (1,1)")
    search = config.literature_root / "releases/selected-literature"
    database(search / "search.sqlite", {"passages": 7})
    with sqlite3.connect(search / "search.sqlite") as db:
        db.execute("ALTER TABLE passages ADD COLUMN document_id TEXT")
        db.execute("UPDATE passages SET document_id = id % 2")
    release = search / "manifest.json"
    digest = write_json(
        release,
        {"id": "selected-literature","search": {"documents": 2, "rows": 7}},
    )
    write_json(
        config.literature_root / "current.json",
        {"release": "releases/selected-literature/manifest.json", "sha256": digest},
    )
    variable = config.variable_search_root / "releases/selected"
    database(
        variable / "lexical.sqlite",
        dict.fromkeys(("measurements", "entries", "source_entries", "links", "source_links"), 4),
    )
    digest = write_json(variable / "manifest.json", {"entries": 4, "chunks": 5})
    write_json(
        config.variable_search_root / "current.json",
        {"release": "releases/selected", "manifest_sha256": digest},
    )
    catalog = SimpleNamespace(fingerprint="isolated-test-catalog")
    monkeypatch.setattr(resources, "FoundationCatalog", lambda root: catalog)
    keyword_path = resources.foundation_lexical_path(config.variable_search_root, catalog)
    database(keyword_path, dict.fromkeys(resources.VARIABLE_TABLES, 6))
    # Decoys must never be opened; vectors and scientific models need not exist.
    (config.literature_root / "retrieval.sqlite").write_bytes(b"legacy decoy")
    (config.variable_search_root / "lexical-obsolete.sqlite").write_bytes(b"obsolete decoy")
    return config


def test_inventory_follows_selected_resources_read_only(installed):
    files = [p for p in installed.runtime_root.parent.rglob("*") if p.is_file()]
    before = {p: p.read_bytes() for p in files}
    result = resources.inventory(installed)
    assert len(result["prepared_sources"]) == 6
    assert len(result["prepared_connections"]) == 3
    assert result["prepared_sources"]["grambank"]["counts"] == {"observations": 3}
    assert result["prepared_sources"]["grambank"]["source_version"] == "selected-source"
    assert result["prepared_connections"]["geographic-areas"]["counts"] == {"objects": 2}
    assert result["literature_release"]["id"] == "selected-literature"
    assert result["literature_search"]["counts"] == {"passages": 7}
    assert result["variable_search"]["counts"]["measurements"] == 6
    assert result["variable_semantic_search"]["counts"]["measurements"] == 4
    assert result["literature_coverage"] == {
        "indexed_documents": 2,
        "vectors_file_present": False,
        "hybrid_runtime_checked": False,
    }
    assert before == {p: p.read_bytes() for p in files}
    assert set(files) == {p for p in installed.runtime_root.parent.rglob("*") if p.is_file()}


def test_inventory_rejects_changed_selected_metadata(installed):
    selected = installed.variable_search_root / "releases/selected/manifest.json"
    selected.write_text("{}")
    with pytest.raises(ValueError, match="Selected metadata changed"):
        resources.inventory(installed)


def test_keyword_only_inventory_does_not_require_semantic_release(installed):
    (installed.variable_search_root / "current.json").unlink()
    result = resources.inventory(installed)
    assert result["variable_search"]["counts"]["measurements"] == 6
    assert result["variable_semantic_search"] is None


def test_missing_selected_index_is_reported(installed):
    (installed.variable_search_root / "releases/selected/lexical.sqlite").unlink()
    with pytest.raises(sqlite3.OperationalError):
        resources.inventory(installed)


def test_selection_cannot_escape_resource_root(tmp_path):
    digest = write_json(tmp_path / "outside.json", {})
    (tmp_path / "root").mkdir()
    with pytest.raises(ValueError, match="inside its resource root"):
        resources.selected_metadata(tmp_path / "root", "../outside.json", digest)


def test_missing_database_is_never_created(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        resources.counts(path, ("works",))
    assert not path.exists()


def test_inventory_understands_an_explicitly_empty_publication(installed, tmp_path):
    from research_literature.commands.empty_library import initialize

    empty = tmp_path / "empty-library"
    initialize(empty)
    info = resources.inventory(installed.model_copy(update={"literature_root": empty}))
    assert info["literature_release"]["id"] == "empty"
    assert info["literature_catalogue"] == {"works": 0, "documents": 0}
    assert info["literature_search"]["counts"] == {"passages": 0}
    assert info["literature_search"]["metadata"] is None
    assert info["literature_coverage"]["vectors_file_present"] is False
