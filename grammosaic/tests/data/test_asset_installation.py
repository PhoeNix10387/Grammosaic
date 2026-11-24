"""Application installation validates public resources without rebuilding them."""

import sqlite3
from types import SimpleNamespace

import pytest

from grammosaic.assistant.variables.search import foundation_lexical_path
from scripts.ops import install_data_assets


def config(tmp_path):
    return SimpleNamespace(
        research_data_root=tmp_path / "foundation",
        variable_search_root=None,
        runtime_root=tmp_path / "runtime",
    )


def test_missing_foundation_never_creates_application_output(tmp_path, monkeypatch):
    settings = config(tmp_path)

    class MissingFoundation:
        def __init__(self, root):
            pass

        @property
        def id(self):
            raise FileNotFoundError("Missing prepared connection")

    monkeypatch.setattr(install_data_assets, "FoundationData", MissingFoundation)
    with pytest.raises(FileNotFoundError, match="connection"):
        install_data_assets.install(settings)
    assert not settings.runtime_root.exists()
    assert not settings.research_data_root.exists()


def test_install_preserves_existing_keyword_index_and_checks_identity(tmp_path, monkeypatch):
    settings = config(tmp_path)
    target = foundation_lexical_path(
        settings.runtime_root / "data/foundation-search", SimpleNamespace(fingerprint="definitions")
    )
    target.parent.mkdir(parents=True)
    with sqlite3.connect(target) as db:
        db.execute("CREATE TABLE metadata(key TEXT, value TEXT)")
        db.execute("INSERT INTO metadata VALUES ('catalog_fingerprint', 'definitions')")
    before = target.read_bytes()
    checks = []
    monkeypatch.setattr(
        install_data_assets,
        "FoundationData",
        lambda root: SimpleNamespace(id="release", check=lambda: checks.append("foundation")),
    )
    catalog = SimpleNamespace(fingerprint="definitions", check=lambda: checks.append("catalog"))
    monkeypatch.setattr(install_data_assets, "FoundationCatalog", lambda root: catalog)
    monkeypatch.setattr(
        install_data_assets,
        "build_foundation_lexical",
        lambda *args: pytest.fail("Existing keyword index must be preserved"),
    )
    result = install_data_assets.install(settings)
    assert result["id"] == "release"
    assert checks == ["foundation", "catalog", "foundation"]
    assert target.read_bytes() == before
    catalog.fingerprint = "changed"
    built = []
    monkeypatch.setattr(
        install_data_assets,
        "build_foundation_lexical",
        lambda current, path: built.append(path),
    )
    changed = install_data_assets.install(settings)
    expected = foundation_lexical_path(target.parent, catalog)
    assert built == [expected]
    assert changed["keyword_index"] == str(expected)
    assert target.read_bytes() == before


def test_install_builds_only_keyword_index_after_validation(tmp_path, monkeypatch):
    settings = config(tmp_path)
    calls = []
    monkeypatch.setattr(
        install_data_assets,
        "FoundationData",
        lambda root: SimpleNamespace(id="release", check=lambda: calls.append("validate")),
    )
    catalog = SimpleNamespace(fingerprint="definitions", check=lambda: calls.append("catalog"))
    monkeypatch.setattr(install_data_assets, "FoundationCatalog", lambda root: catalog)
    monkeypatch.setattr(
        install_data_assets,
        "build_foundation_lexical",
        lambda current, target: calls.append((current, target)),
    )
    install_data_assets.install(settings)
    assert calls == [
        "validate",
        (
            catalog,
            foundation_lexical_path(settings.runtime_root / "data/foundation-search", catalog),
        ),
        "catalog",
        "validate",
    ]
