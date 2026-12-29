from grammosaic.config import PROJECT_ROOT, ResourceConfig


def test_shared_weights_are_independent_of_data_root_and_cwd(tmp_path, monkeypatch):
    for name in ("MODELS_ROOT", "LITERATURE_ROOT", "DATABASE_URL_OVERRIDE"):
        monkeypatch.delenv(f"GRAMMOSAIC_{name}", raising=False)
    monkeypatch.chdir(tmp_path)
    config = ResourceConfig(
        _env_file=None, research_data_root=tmp_path / "public", runtime_root=tmp_path / "runtime"
    )
    assert config.models_root == PROJECT_ROOT.parent / "model-assets/huggingface/hub"
    assert config.literature_root == PROJECT_ROOT.parent / "research-literature/library"
    assert config.database_url.endswith("/runtime/state/accounts.sqlite3")


def test_explicit_external_model_cache_override_remains_supported(tmp_path):
    custom = tmp_path / "external-model-cache"
    assert ResourceConfig(models_root=custom).models_root == custom


def test_external_model_cache_environment_override(tmp_path, monkeypatch):
    custom = tmp_path / "external-model-cache"
    monkeypatch.setenv("GRAMMOSAIC_MODELS_ROOT", str(custom))
    assert ResourceConfig(_env_file=None).models_root == custom


def test_literature_store_can_be_selected_independently(tmp_path):
    selected = tmp_path / "selected-library"
    config = ResourceConfig(research_data_root=tmp_path / "public", literature_root=selected)
    assert config.literature_root == selected
    changed = config.model_copy(update={"research_data_root": tmp_path / "other-public"})
    assert changed.literature_root == selected
