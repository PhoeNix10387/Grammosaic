"""Inventory follows selected metadata without touching scientific runtime assets."""

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest
from research_data.source_catalog import PUBLIC_SOURCES
from research_data.source_tools import ASSOCIATIONS
from research_literature.releases import SCHEMA
from research_literature.search.knowledge_base import catalog_content_sha256
from research_literature.search.profile import PROFILE

from grammosaic.assistant.variables.index import TEXT_POLICY, sha256
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE
from grammosaic.assistant.variables.search import build_foundation_lexical, foundation_lexical_path
from grammosaic.config import ResourceConfig
from scripts.ops import inventory_resources as resources
from tests.fixtures.assistant.discovery import Catalog


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(value).encode()
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def database(path, tables, *, metadata=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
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
        {"works": 2, "documents": 2},
    )
    search = config.literature_root / "releases/selected-literature"
    database(search / "search.sqlite", {"passages": 7})
    with closing(sqlite3.connect(search / "search.sqlite")) as db, db:
        db.execute("ALTER TABLE passages ADD COLUMN document_id TEXT")
        db.execute("UPDATE passages SET document_id = id % 2")
    release = search / "manifest.json"
    digest = write_json(
        release,
        {
            "id": "selected-literature",
            "schema": SCHEMA,
            "status": "locked",
            "catalog_content_sha256": catalog_content_sha256(search / "catalog.sqlite"),
            "readings": [],
            "search": {
                "documents": 2, "rows": 7, "profile": PROFILE["id"], "status": "complete",
                "database_sha256": sha256(search / "search.sqlite"),
            },
        },
    )
    write_json(
        config.literature_root / "current.json",
        {"release": "releases/selected-literature/manifest.json", "sha256": digest},
    )
    variable = config.variable_search_root / "releases/selected"
    catalog = Catalog()
    monkeypatch.setattr(resources, "FoundationCatalog", lambda root: catalog)
    build_foundation_lexical(catalog, variable / "lexical.sqlite")
    digest = write_json(variable / "manifest.json", {
        "profile": VARIABLE_PROFILE, "text_policy": TEXT_POLICY,
        "lexical_sha256": sha256(variable / "lexical.sqlite"),
    })
    write_json(
        config.variable_search_root / "current.json",
        {"release": "releases/selected", "manifest_sha256": digest},
    )
    keyword_path = foundation_lexical_path(config.variable_search_root, catalog)
    build_foundation_lexical(catalog, keyword_path)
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
    assert result["variable_search"]["counts"]["measurements"] == 2
    assert result["variable_semantic_search"]["counts"]["measurements"] == 2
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
    with pytest.raises(ValueError, match="Variable release changed"):
        resources.inventory(installed)


def test_keyword_only_inventory_does_not_require_semantic_release(installed):
    (installed.variable_search_root / "current.json").unlink()
    result = resources.inventory(installed)
    assert result["variable_search"]["counts"]["measurements"] == 2
    assert result["variable_semantic_search"] is None


def test_missing_selected_index_is_reported(installed):
    (installed.variable_search_root / "releases/selected/lexical.sqlite").unlink()
    with pytest.raises(FileNotFoundError):
        resources.inventory(installed)


def test_selection_cannot_escape_resource_root(installed):
    root = installed.variable_search_root
    digest = write_json(root.parent / "outside/manifest.json", {})
    write_json(root / "current.json", {"release": "../outside", "manifest_sha256": digest})
    with pytest.raises(ValueError, match="Invalid variable release path"):
        resources.inventory(installed)


def test_missing_database_is_never_created(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        resources.prepared_metadata(path)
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


def test_matching_pointer_cannot_hide_a_changed_search_database(installed):
    search = installed.literature_root / "releases/selected-literature/search.sqlite"
    with closing(sqlite3.connect(search)) as db, db:
        db.execute("UPDATE passages SET document_id=1 WHERE id=0")
    with pytest.raises(ValueError):
        resources.inventory(installed)


def test_same_counts_with_the_wrong_source_are_not_a_selected_index(installed):
    keyword = foundation_lexical_path(installed.variable_search_root, Catalog())
    with closing(sqlite3.connect(keyword)) as db, db:
        db.execute("UPDATE metadata SET value='other' WHERE key='catalog_fingerprint'")
    with pytest.raises(ValueError, match="different source definitions"):
        resources.inventory(installed)


def test_matching_checksum_cannot_reassign_a_release_id(installed):
    root = installed.literature_root
    release = root / "releases/selected-literature/manifest.json"
    manifest = json.loads(release.read_bytes())
    digest = write_json(release, {**manifest, "id": "unrelated"})
    write_json(
        root / "current.json",
        {"release": str(release.relative_to(root)), "sha256": digest},
    )
    with pytest.raises(ValueError, match="identity"):
        resources.inventory(installed)


def test_inventory_uses_deployed_paths_and_will_not_overwrite_a_pointer(
    installed, tmp_path, monkeypatch,
):
    release = tmp_path / "deployed.json"
    write_json(release, installed.model_dump(mode="json"))
    monkeypatch.setenv("GRAMMOSAIC_LITERATURE_ROOT", str(tmp_path / "not-selected"))
    output = tmp_path / "audit/summary.json"
    resources.main(["--deployment", str(release), str(output)])
    assert json.loads(output.read_bytes())["literature_release"]["id"] == "selected-literature"
    pointer = installed.literature_root / "current.json"
    before = pointer.read_bytes()
    with pytest.raises(FileExistsError):
        resources.main(["--deployment", str(release), str(pointer)])
    assert pointer.read_bytes() == before
