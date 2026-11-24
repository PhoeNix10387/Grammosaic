from pathlib import Path

from research_literature.commands import paths


def test_library_default_is_independent_of_calling_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("RESEARCH_LITERATURE_LIBRARY", raising=False)
    monkeypatch.chdir(tmp_path)
    assert paths.default_library() == Path(paths.__file__).resolve().parents[2] / "library"


def test_library_preserves_explicit_environment_override(tmp_path, monkeypatch):
    selected = tmp_path / "isolated-library"
    monkeypatch.setenv("RESEARCH_LITERATURE_LIBRARY", str(selected))
    monkeypatch.chdir(tmp_path.parent)
    assert paths.default_library() == selected


def test_model_cache_defaults_to_shared_weights_independently_of_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("RESEARCH_LITERATURE_MODEL_CACHE", raising=False)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "unrelated-hf-home"))
    monkeypatch.chdir(tmp_path)
    assert paths.model_cache() == (
        Path(paths.__file__).resolve().parents[3] / "model-assets/huggingface/hub"
    )


def test_model_cache_preserves_explicit_environment_override(tmp_path, monkeypatch):
    selected = tmp_path / "selected-cache"
    monkeypatch.setenv("RESEARCH_LITERATURE_MODEL_CACHE", str(selected))
    assert paths.model_cache() == selected
