"""Republishing software does not silently select a different set of research assets."""

import json

from grammosaic.config import ResourceConfig, variable_search_root
from scripts.ops.publish_internal import installed_settings


def test_software_upgrade_preserves_selected_assets_and_honors_explicit_change(
    tmp_path, monkeypatch,
):
    root = tmp_path / "runtime"
    release = root / "current-release"
    release.mkdir(parents=True)
    selected = {
        "public_software": False,
        "research_data_root": tmp_path / "public",
        "variable_search_root": tmp_path / "index",
        "literature_root": tmp_path / "library",
        "models_root": tmp_path / "models",
    }
    for name in selected:
        monkeypatch.delenv(f"GRAMMOSAIC_{name.upper()}", raising=False)
    (release / "deployment.json").write_text(
        json.dumps({"runtime_root": root, **selected}, default=str)
    )

    def inherited(**changes):
        config = ResourceConfig(runtime_root=root, _env_file=None, **changes)
        return installed_settings(config, release)

    settings = inherited()
    assert {key: getattr(settings, key) for key in selected} == selected
    assert inherited(public_software=True).public_software

    monkeypatch.setenv("GRAMMOSAIC_LITERATURE_ROOT", str(tmp_path / "new-library"))
    updated = inherited(variable_search_root=None, research_data_root=tmp_path / "new-public")
    assert updated.literature_root == tmp_path / "new-library"
    assert updated.research_data_root == tmp_path / "new-public"
    assert variable_search_root(updated) == root / "data/foundation-search"
    assert updated.models_root == selected["models_root"]
