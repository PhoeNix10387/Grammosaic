"""Foundation keyword search is independent of old semantic releases and GPU startup."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.variables.search import build_foundation_lexical, foundation_lexical_path
from grammosaic.config import ResourceConfig


@pytest.mark.parametrize("override", [False, True])
def test_task_resource_identity_uses_selected_retrieval_root(tmp_path, override):
    runtime = tmp_path / "runtime"
    root = tmp_path / "selected" if override else runtime / "data/foundation-search"
    config = ResourceConfig(
        data_root=tmp_path / "legacy",
        runtime_root=runtime,
        literature_root=tmp_path / "literature",
        variable_search_root=root if override else None,
    )
    legacy = config.data_root / "databases/search"
    legacy.mkdir(parents=True)
    (legacy / "current.json").write_text('{"manifest_sha256": "legacy"}')
    store = SimpleNamespace(config=config)
    assert "variables" not in TaskStore.resources(store)

    assert Retrieval(config).root == root
    root.mkdir(parents=True)
    (root / "current.json").write_text('{"manifest_sha256": "current"}')
    assert TaskStore.resources(store)["variables"] == "current"


class Catalog:
    fingerprint = "source-definitions-v1"
    cards = {"grambank:V": {"id": "grambank:V"}}

    def check(self):
        pass

    def discovery_records(self, kind):
        if kind == "measurements":
            return iter(
                [
                    {
                        **self.card("grambank:V"),
                        "source": "grambank",
                        "measurement_id": "grambank:variable:V",
                    }
                ]
            )
        if kind == "sections":
            return iter(
                [
                    {
                        "section_id": "summary",
                        "text": "Possession contrast",
                        "heading_path": ["Summary"],
                        "content_role": "definition",
                    }
                ]
            )
        if kind == "links":
            return iter(
                [
                    {
                        "section_id": "summary",
                        "measurement_id": "grambank:variable:V",
                        "relation": "direct_description",
                        "scope": "measurement",
                    }
                ]
            )
        return iter([])

    def card(self, identity):
        return {
            "id": identity,
            "database": "grambank",
            "variable_id": "V",
            "name": "Alienability",
            "description": "Possession contrast",
            "object_kind": "language",
            "source_version": "snapshot",
        }


def test_keyword_builds_only_app_index_and_reuses_it(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    config = ResourceConfig(
        _env_file=None, research_data_root=source, runtime_root=tmp_path / "runtime",
        variable_search_root=None,
    )
    catalog = Catalog()
    service = Retrieval(config, catalog=catalog)
    monkeypatch.setattr(service, "encoder", lambda *a: pytest.fail("No encoder for keywords"))
    monkeypatch.setattr(service, "load", lambda: pytest.fail("No semantic manifest for keywords"))
    hits = service.lexical("Possession", 10)
    assert hits[0]["card"]["name"] == "Alienability"
    index = foundation_lexical_path(service.root, catalog)
    stamp = index.stat().st_mtime_ns
    assert service.lexical("Alienability", 10)[0]["card"] == hits[0]["card"]
    assert index.stat().st_mtime_ns == stamp
    assert list(source.iterdir()) == []
    catalog.fingerprint = "changed-definitions"
    assert service.lexical("Possession", 10) == hits
    assert foundation_lexical_path(service.root, catalog) != index
    assert index.stat().st_mtime_ns == stamp


@pytest.mark.parametrize("override", [False, True])
def test_search_root_uses_runtime_default_or_explicit_override(tmp_path, override):
    config = ResourceConfig(
        _env_file=None,
        runtime_root=tmp_path / "runtime",
        variable_search_root=tmp_path / "selected-search" if override else None,
    )
    service = Retrieval(config)
    expected = (
        tmp_path / "selected-search" if override else config.runtime_root / "data/foundation-search"
    )
    assert service.root == expected


@pytest.mark.parametrize("legacy", [False, True])
def test_foundation_warmup_keeps_keyword_ready_without_compatible_vectors(
    tmp_path, monkeypatch, legacy
):
    import json
    import sqlite3

    from grammosaic.assistant.variables.index import sha256

    config = ResourceConfig(
        _env_file=None,
        runtime_root=tmp_path / "runtime",
        variable_search_root=tmp_path / "old-search",
    )
    service = Retrieval(config, catalog=Catalog())
    service.root.mkdir()
    target = foundation_lexical_path(service.root, service.catalog)
    build_foundation_lexical(service.catalog, target)
    # Existing deployed keyword indexes must never block the new catalog cache.
    old_keyword = service.root / "lexical.sqlite"
    old_keyword.write_text("old keyword cache")
    if legacy:
        release = service.root / "old-release"
        release.mkdir()
        with sqlite3.connect(release / "lexical.sqlite") as db:
            db.execute("CREATE TABLE old_cards(id)")
        manifest = release / "manifest.json"
        manifest.write_text(json.dumps({"lexical_sha256": sha256(release / "lexical.sqlite")}))
        (service.root / "current.json").write_text(
            json.dumps({"release": "old-release", "manifest_sha256": sha256(manifest)})
        )
    monkeypatch.setattr(service, "encoder", lambda *args: pytest.fail("No model initialization"))
    monkeypatch.setattr(
        "grammosaic.assistant.tasks.retrieval.VariableIndex",
        lambda *args: pytest.fail("Old vectors must not open"),
    )
    service.warmup()
    status = service.status()
    assert status["state"] == "ready"
    assert status["keyword_state"] == "ready"
    assert status["semantic_state"] == "unavailable"
    assert "关键词" in status["stage"]
    assert service.lexical("Possession", 10)[0]["card"]["name"] == "Alienability"
    assert old_keyword.read_text() == "old keyword cache"
    # An explicit semantic request fails; it never substitutes keyword results.
    with pytest.raises((OSError, ValueError, sqlite3.Error)):
        service.semantic("Possession", 10, False)


def test_release_checks_selected_semantic_catalog_before_gpu_start(tmp_path, monkeypatch):
    import json

    from grammosaic.assistant.variables.index import TEXT_POLICY, sha256
    from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE
    from scripts.ops.serve_workspace import check_retrieval_indexes

    config = ResourceConfig(
        _env_file=None,
        runtime_root=tmp_path / "runtime",
        variable_search_root=tmp_path / "index",
        literature_root=tmp_path / "empty",
    )
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(Retrieval, "encoder", lambda *_: pytest.fail("Loaded model in preflight"))
    # The text can stay identical while a passage is linked to different measurements.
    catalog = Catalog()
    monkeypatch.setattr("grammosaic.data.variables.catalog.FoundationCatalog", lambda root: catalog)
    with pytest.raises(FileNotFoundError, match="install_data_assets"):
        check_retrieval_indexes(config)
    assert not config.variable_search_root.exists()
    build_foundation_lexical(catalog, foundation_lexical_path(config.variable_search_root, catalog))
    assert check_retrieval_indexes(config) == {"library_index": None, "variable_index": None}
    release = config.variable_search_root / "deployed"
    build_foundation_lexical(catalog, release / "lexical.sqlite")
    manifest = release / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "profile": VARIABLE_PROFILE,
                "text_policy": TEXT_POLICY,
                "lexical_sha256": sha256(release / "lexical.sqlite"),
            }
        )
    )
    pointer = config.variable_search_root / "current.json"
    pointer.write_text(json.dumps({"release": release.name, "manifest_sha256": sha256(manifest)}))
    catalog.fingerprint = "source-definitions-v2"
    with pytest.raises(ValueError, match="different source definitions"):
        check_retrieval_indexes(config)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    with pytest.raises(FileNotFoundError, match="install_data_assets"):
        check_retrieval_indexes(config)
    build_foundation_lexical(catalog, foundation_lexical_path(config.variable_search_root, catalog))
    assert check_retrieval_indexes(config)["variable_index"] == sha256(pointer)
