"""The mandatory, read-only keyword path must work without semantic resources."""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.assistant.variables import search
from grammosaic.config import ResourceConfig
from grammosaic.data.variables import catalog
from scripts.ops import install_data_assets, serve_workspace
from tests.fixtures.assistant.discovery import Catalog


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    monkeypatch.setattr(catalog, "FoundationCatalog", lambda _: Catalog())
    monkeypatch.setattr(install_data_assets, "FoundationCatalog", lambda _: Catalog())
    monkeypatch.setattr(
        install_data_assets, "FoundationData",
        lambda _: SimpleNamespace(id="test", check=lambda: None),
    )
    return ResourceConfig(
        _env_file=None,
        runtime_root=tmp_path / "runtime",
        research_data_root=tmp_path / "sources",
        literature_root=tmp_path / "library",
        variable_search_root=tmp_path / "shared",
        environment="test",
        cli_scope="test",
    )


@pytest.mark.parametrize("kind", ["shared", "production", "production_cli", "local"])
def test_missing_index_is_never_built_by_preflight_or_warmup(config, kind):
    if kind != "shared":
        config = config.model_copy(update={"variable_search_root": None})
    if kind == "production":
        config = config.model_copy(update={"environment": "production"})
    if kind == "production_cli":
        config = config.model_copy(update={"cli_scope": "production"})
    service = Retrieval(config)
    with pytest.raises(FileNotFoundError, match="install_data_assets"):
        serve_workspace.check_retrieval_indexes(config)
    with pytest.raises(FileNotFoundError, match="install_data_assets"):
        service.warmup()
    assert service.status()["keyword_state"] == "failed"
    assert not service.root.exists()
    if kind == "local":
        assert service.lexical("alienability", 1)[0]["card"]["id"] == "grambank:GB059"
        service.warmup()
        assert service.status()["state"] == "ready"
    else:
        with pytest.raises(FileNotFoundError, match="install_data_assets"):
            service.lexical("alienability", 1)
        assert not service.root.exists()


@pytest.mark.parametrize("table", ["source_fts", "definition_fts"])
@pytest.mark.parametrize("action", ["DROP TABLE", "DELETE FROM"])
def test_query_failure_invalidates_ready_release_without_rewriting_it(config, table, action):
    install_data_assets.install(config)
    service = Retrieval(config)
    service.warmup()
    assert service.status()["state"] == "ready"
    path = service.keyword_index()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"{action} {table}")
    damaged = path.read_bytes()
    for operation in (
        service.warmup,
        lambda: serve_workspace.check_retrieval_indexes(config),
        lambda: install_data_assets.install(config),
        lambda: service.lexical("alienability", 1),
    ):
        with pytest.raises(ValueError, match=table):
            operation()
        assert path.read_bytes() == damaged
        assert list(path.parent.iterdir()) == [path]
    status = service.status()
    assert status["state"] == status["keyword_state"] == "failed"
    assert "已就绪" not in status["stage"]


def test_empty_mandatory_catalogue_cannot_pass_on_its_metadata_alone(config):
    install_data_assets.install(config)
    service = Retrieval(config)
    path = service.keyword_index()
    with closing(sqlite3.connect(path)) as db, db:
        for table in (
            "definition_fts", "source_fts", "links", "source_links",
            "entries", "source_entries", "measurements",
        ):
            db.execute(f"DELETE FROM {table}")
    empty = path.read_bytes()
    for check in (service.warmup, lambda: serve_workspace.check_retrieval_indexes(config)):
        with pytest.raises(ValueError, match="Missing measurement definitions"):
            check()
        assert path.read_bytes() == empty
    assert service.status()["keyword_state"] == "failed"


@pytest.mark.parametrize("suffix", ["-wal", "-journal"])
def test_published_search_cannot_silently_discard_sidecar(config, suffix):
    install_data_assets.install(config)
    service = Retrieval(config)
    path = service.keyword_index()
    sidecar = path.with_name(path.name + suffix)
    sidecar.write_bytes(b"unsealed")
    for operation in (service.keyword_index, lambda: search.VariableSearch(path).lexical("noun")):
        with pytest.raises(ValueError, match="unsealed"):
            operation()
    assert sidecar.read_bytes() == b"unsealed"


def test_warmup_checks_both_channels_once_per_revision(config, monkeypatch):
    install_data_assets.install(config)
    serve_workspace.check_retrieval_indexes(config)
    service = Retrieval(config)
    path = search.foundation_lexical_path(service.root, Catalog())
    seen = []
    real_check = search.verify_lexical

    def check(path, fingerprint):
        seen.append(path)
        return real_check(path, fingerprint)

    monkeypatch.setattr(search, "verify_lexical", check)
    path.chmod(0o444)
    path.parent.chmod(0o555)
    try:
        before = search.lexical_signature(path)
        service.warmup()
        assert service.status()["semantic_state"] == "unavailable"
        assert service.lexical("alienability", 1)[0]["card"]["id"] == "grambank:GB059"
        assert service.lexical("background", 1, scope="sources")
        assert not service.lexical("notarealword12345", 1)
        service.warmup()
        assert seen == [path]
        assert before == search.lexical_signature(path)
        assert list(path.parent.iterdir()) == [path]
    finally:
        path.parent.chmod(0o700)
        path.chmod(0o600)
    service.warmup()
    assert seen == [path, path]
