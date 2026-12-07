"""Software publication preserves installed scientific assets and research state."""

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from grammosaic.config import ResourceConfig
from scripts.ops import publish_internal


@pytest.fixture
def publication(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["publish_internal"])
    project = tmp_path / "project"
    for directory in ("grammosaic", "scripts", "frontend", "tests/fixtures", "data"):
        (project / directory).mkdir(parents=True)
    for name in ("scripts/__init__.py", "scripts/ops/__init__.py", "scripts/dev/env.sh",
                 "scripts/ops/serve_workspace.py", "scripts/ops/codex_surrogate.py"):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(publish_internal.PROJECT_ROOT / name, project / name)
    style = Path("grammosaic/research/visual_style.json")
    (project / style).parent.mkdir(parents=True)
    shutil.copy2(publish_internal.PROJECT_ROOT / style, project / style)
    (project / "frontend/package.json").write_text("{}")
    skills = Path("grammosaic/assistant/skills/packages")
    shutil.copytree(publish_internal.PROJECT_ROOT / skills, project / skills)
    (project / "pyproject.toml").write_text('[project]\nname = "test"\n')
    config = ResourceConfig(
        data_root=project / "data",
        runtime_root=tmp_path / "runtime",
        database_url_override=None,
        model_provider="deepseek",
        deepseek_native_web=False,
        DEEPSEEK_API_KEY="deepseek-test-key",
        PARATERA_API_KEY="paratera-test-key",
    )
    # Publication must not interpret or change scientific installation pointers.
    asset_pointer = config.runtime_root / "data/area-baseline/current.json"
    asset_pointer.parent.mkdir(parents=True)
    asset_pointer.write_bytes(b"installed asset owned by the data installer")
    database = config.runtime_root / "state/accounts.sqlite3"
    database.parent.mkdir()
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE preserved_research (input_id TEXT)")
        connection.execute("INSERT INTO preserved_research VALUES ('original-input')")

    monkeypatch.setattr(publish_internal, "PROJECT_ROOT", project)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(publish_internal, "ResourceConfig", lambda: config)
    monkeypatch.setattr(publish_internal.shutil, "which", lambda _: "pm2")
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if command == ["npm", "run", "build"]:
            assert (kwargs["cwd"].parent / style).is_file()
            (kwargs["cwd"] / "node_modules").mkdir()
            output = kwargs["cwd"] / "dist"
            output.mkdir()
            (output / "world-reference.topo.json").write_text("synthetic map bytes")
            (output / "index.html").write_text("<main>Current UI</main>")
        return SimpleNamespace(returncode=1 if command[:2] == ["pm2", "describe"] else 0)

    monkeypatch.setattr(publish_internal.subprocess, "run", run)
    monkeypatch.setattr(
        publish_internal.urllib.request,
        "urlopen",
        lambda *args, **kwargs: nullcontext(SimpleNamespace(status=200)),
    )

    return SimpleNamespace(
        config=config, commands=commands, database=database, asset_pointer=asset_pointer
    )


def test_publication_uses_installed_assets_without_rebuilding_or_rebinding(publication):
    config, commands, database = publication.config, publication.commands, publication.database
    publish_internal.main()

    release = (config.runtime_root / "current-release").resolve()
    assert json.loads((release / "manifest.json").read_text())["release"] == release.name
    deployment = json.loads((release / "deployment.json").read_text())
    assert deployment["model_provider"] == "deepseek"
    assert deployment["deepseek_native_web"] is False
    assert "deepseek_api_key" not in deployment
    assert "paratera_api_key" not in deployment
    assert (release / "frontend/dist/index.html").read_text() == "<main>Current UI</main>"
    assert {p.name for p in (release / "frontend").iterdir()} == {"dist", "public"}
    map_name = "world-reference.topo.json"
    assert (release / "frontend/public" / map_name).samefile(release / "frontend/dist" / map_name)
    assert not (release / "tests").exists()
    assert not (release / "scripts/experiments").exists()
    assert (release / "scripts/ops/serve_workspace.py").is_file()
    assert list(release.parent.iterdir()) == [release]
    assert (release / "data").resolve() == config.data_root
    assert publication.asset_pointer.read_bytes() == (
        b"installed asset owned by the data installer"
    )
    service = json.loads((config.runtime_root / "internal-service.json").read_text())
    assert service["apps"][0]["env"] == {"CUDA_VISIBLE_DEVICES": "0"}
    for path in (database, release / "accounts-before.sqlite3"):
        with sqlite3.connect(path) as connection:
            assert connection.execute("SELECT input_id FROM preserved_research").fetchall() == [
                ("original-input",)
            ]
    assert [
        "pm2",
        "start",
        str(config.runtime_root / "internal-service.json"),
        "--only",
        publish_internal.NAME,
    ] in commands


@pytest.mark.parametrize("package", ["research_data", "research_literature", "research_methods"])
def test_release_freezes_foundation_code_resources_and_imports(publication, package):
    publish_internal.main()
    release = (publication.config.runtime_root / "current-release").resolve()
    source = getattr(publish_internal, package)
    source_root = Path(source.__file__).resolve().parent
    snapshot = release / package
    assert not list(snapshot.rglob("__pycache__"))
    assert not list(snapshot.rglob("*.pyc"))
    manifest = json.loads((release / "manifest.json").read_text())["files"]
    source_files = {
        path.relative_to(source_root)
        for path in source_root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }
    if package == "research_methods":
        assert {
            Path("validation.R"),
            Path("predictive.py"),
            Path("dependence/components.R"),
            Path("models/binary/r/loo_runner.R"),
        } <= source_files
    for relative in source_files:
        frozen = snapshot / relative
        assert frozen.read_bytes() == (source_root / relative).read_bytes()
        assert not frozen.samefile(source_root / relative)
        assert (
            manifest[str(frozen.relative_to(release))]
            == hashlib.sha256(frozen.read_bytes()).hexdigest()
        )

    # A fresh interpreter must resolve every method module from the release even
    # though the maintained environment also has the editable foundation installed.
    check = """
import importlib, importlib.resources, importlib.util, pathlib, pkgutil
package = importlib.import_module(PACKAGE)
root = pathlib.Path.cwd() / PACKAGE
for name in [package.__name__, *[
    item.name for item in pkgutil.walk_packages(
        package.__path__, package.__name__ + '.'
    )
]]:
    module = importlib.import_module(name)
    assert pathlib.Path(module.__file__).resolve().is_relative_to(root), module.__file__
if PACKAGE == 'research_methods':
    from research_methods.models.binary.execution import R_FILES
    assert root / "models/binary/r/additive_runner.R" in R_FILES
    assert all(path.is_file() and path.is_relative_to(root) for path in R_FILES)
if PACKAGE == 'research_literature':
    from research_literature.search.qwen import QwenEncoder
    assert QwenEncoder.__module__ == 'research_literature.search.qwen'
    assert importlib.util.find_spec('research_literature.search.query_encoder') is None
    resource = importlib.resources.files('research_literature.commands').joinpath(
        'parsing-policy.json'
    )
    assert pathlib.Path(resource).resolve().is_relative_to(root)
    assert resource.read_text()
""".replace("PACKAGE", repr(package))
    # Publication's subprocess.run is mocked to prevent npm/PM2/service execution.
    with subprocess.Popen(
        [sys.executable, "-c", check],
        cwd=release,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        stdout, stderr = process.communicate(timeout=60)
    assert process.returncode == 0, stdout + stderr


@pytest.mark.parametrize(
    "failure", ["backup", "manifest", "switch", "definition", "initialize", "health"]
)
def test_publication_failure_preserves_original_service(publication, monkeypatch, failure):
    from grammosaic.app.accounts import initialization

    root = publication.config.runtime_root
    old_release = root / "releases/previous"
    old_release.mkdir(parents=True)
    current = root / "current-release"
    current.symlink_to(old_release, target_is_directory=True)
    definition = root / "internal-service.json"
    original_definition = b'{"apps": [{"name": "original", "env": {"GPU": "original"}}]}'
    definition.write_bytes(original_definition)
    run = publish_internal.subprocess.run

    def existing(command, **kwargs):
        result = run(command, **kwargs)
        if command[:2] == ["pm2", "describe"]:
            result.returncode = 0
        return result

    monkeypatch.setattr(publish_internal.subprocess, "run", existing)

    def fail(*args, **kwargs):
        raise OSError("synthetic publication failure")

    if failure == "backup":
        monkeypatch.setattr(publish_internal.sqlite3, "connect", fail)
    elif failure in {"manifest", "definition"}:
        write = Path.write_text
        name = "manifest.json" if failure == "manifest" else "internal-service.json"

        def write_failure(path, *args, **kwargs):
            if path.name == name:
                fail()
            return write(path, *args, **kwargs)

        monkeypatch.setattr(Path, "write_text", write_failure)
    elif failure == "switch":
        monkeypatch.setattr(Path, "replace", fail)
    elif failure == "initialize":
        monkeypatch.setattr(initialization, "initialize_accounts", fail)
    else:
        monkeypatch.setattr(publish_internal.urllib.request, "urlopen", fail)
        monkeypatch.setattr(publish_internal.time, "sleep", lambda _: None)

    with pytest.raises((OSError, RuntimeError), match="synthetic publication failure|healthy"):
        publish_internal.main()
    assert current.resolve() == old_release
    assert definition.read_bytes() == original_definition
    if failure in {"backup", "manifest"}:
        assert ["pm2", "stop", publish_internal.NAME] not in publication.commands
        return
    assert publication.commands[-1] == [
        "pm2", "start", str(definition), "--only", publish_internal.NAME
    ]


def test_invalid_database_does_not_stop_existing_service(publication):
    publication.database.unlink()
    with pytest.raises(RuntimeError, match="existing SQLite"):
        publish_internal.main()
    assert ["pm2", "stop", publish_internal.NAME] not in publication.commands


def test_publication_resolves_external_foundation_paths(publication, monkeypatch):
    config = publication.config.model_copy(
        update={
            "research_data_root": Path("../selected-data"),
            "variable_search_root": Path("runtime/custom-search"),
            "models_root": Path("../model-assets/huggingface/hub"),
            "literature_root": Path("../research-literature/library"),
        }
    )
    monkeypatch.setattr(publish_internal, "ResourceConfig", lambda: config)
    publish_internal.main()
    release = (config.runtime_root / "current-release").resolve()
    deployment = json.loads((release / "deployment.json").read_text())
    assert deployment["research_data_root"] == str(config.research_data_root.resolve())
    assert deployment["variable_search_root"] == str(config.variable_search_root.resolve())
    assert deployment["models_root"] == str(config.models_root.resolve())
    assert deployment["literature_root"] == str(config.literature_root.resolve())
    assert not (release / "research_literature/search/query_encoder.py").exists()


def test_publication_preserves_selected_gpu_when_shell_has_no_override(publication, monkeypatch):
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES")
    definition = publication.config.runtime_root / "internal-service.json"
    definition.write_text(json.dumps({"apps": [
        {"name": publish_internal.NAME, "env": {"CUDA_VISIBLE_DEVICES": "1"}}
    ]}))
    publish_internal.main()
    assert json.loads(definition.read_text())["apps"][0]["env"] == {"CUDA_VISIBLE_DEVICES": "1"}


def test_idle_release_waits_for_preparation_and_independent_checks(tmp_path):
    path = tmp_path / "test.sqlite3"
    uploads = tmp_path / "uploads"
    with sqlite3.connect(path) as db:
        for name in ("tasks", "preparations", "relationship_jobs", "code_runs"):
            db.execute(f"CREATE TABLE workspace_{name}(status TEXT, payload JSON)")
        db.execute("INSERT INTO workspace_preparations VALUES ('running','{}')")
        db.execute("INSERT INTO workspace_relationship_jobs VALUES ('succeeded',?)",
                   (json.dumps({"predictive": {"posterior": "running"}}),))
    with pytest.raises(SystemExit, match="preparation, model or diagnostic"):
        publish_internal.require_idle(path, uploads)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE workspace_preparations SET status='ready'")
        db.execute("UPDATE workspace_relationship_jobs SET payload='{}'")
    directory = uploads / "study" / "paper"
    directory.mkdir(parents=True)
    (directory / "prepare").touch()
    (directory / "text.json").write_text('{"status":"ready"}')
    with pytest.raises(SystemExit, match="document preparation"):
        publish_internal.require_idle(path, uploads)
    (directory / "metadata.json").write_text('{"status":"failed"}')
    publish_internal.require_idle(path, uploads)

@pytest.mark.parametrize("failure", ["build", "busy"])
def test_unpublished_build_is_discarded(publication, monkeypatch, failure):
    def stop(*args, **kwargs):
        if failure == "busy":
            raise SystemExit("busy")
        raise RuntimeError("build")

    if failure == "build":
        monkeypatch.setattr(publish_internal.subprocess, "run", stop)
    else:
        monkeypatch.setattr(sys, "argv", ["publish_internal", "--if-idle"])
        monkeypatch.setattr(publish_internal, "require_idle", stop)
    with pytest.raises((RuntimeError, SystemExit), match=failure):
        publish_internal.main()
    assert list((publication.config.runtime_root / "releases").iterdir()) == []
    assert not (publication.config.runtime_root / "current-release").is_symlink()
    assert ["pm2", "stop", publish_internal.NAME] not in publication.commands


def test_build_only_preserves_offline_baseline_until_promotion(publication, monkeypatch):
    root = publication.config.runtime_root
    previous = root / "releases/previous"
    previous.mkdir(parents=True)
    (root / "current-release").symlink_to(previous)
    definition = root / "internal-service.json"
    definition.write_bytes(b"stopped service")
    monkeypatch.setattr(sys, "argv", ["publish_internal", "--build-only"])
    publish_internal.main()

    candidate, = (d for d in previous.parent.iterdir() if d != previous)
    assert json.loads((candidate / "manifest.json").read_text())["files"]["accounts-before.sqlite3"]
    assert (root / "current-release").resolve() == previous
    assert (candidate / "scripts/__init__.py").is_file()
    assert (candidate / "scripts/ops/__init__.py").is_file()
    assert definition.read_bytes() == b"stopped service"
    assert not any(command[0] == "pm2" for command in publication.commands)

def test_open_tab_can_fetch_old_hashed_assets_after_switch(tmp_path):
    from grammosaic.app.http import create_app
    from fastapi.testclient import TestClient
    from scripts.ops.serve_workspace import mount_workbench

    shared = tmp_path / "web-assets"
    previous, current = (tmp_path / version for version in ("one", "two"))
    for release, tag in ((previous, "11111111"), (current, "22222222")):
        assets = release / "frontend/dist/assets"
        assets.mkdir(parents=True)
        (assets / f"ReportPanel-{tag}.js").write_text(tag)
        (assets / f"style-{tag}.css").write_text("body{}")
        (assets / "draft.txt").write_text(tag)
        (assets.parent / "index.html").write_text(tag)
        publish_internal.retain_frontend_assets(release, shared)
    app = create_app(ResourceConfig(runtime_root=tmp_path / "runtime", database_url_override=None))
    mount_workbench(app, current / "frontend/dist", shared)
    client = TestClient(app)
    assert client.get("/").text == "22222222"
    assert client.get("/").headers["cache-control"] == "no-store"
    assert not (shared / "draft.txt").exists()
    for tag in ("11111111", "22222222"):
        asset = client.get(f"/assets/ReportPanel-{tag}.js")
        assert asset.text == tag
        assert "immutable" in asset.headers["cache-control"]
    assert client.get("/assets/missing-aaaaaaaa.js").status_code == 404
    assert client.get("/api/missing").status_code == 404
    (current / "frontend/dist/assets/ReportPanel-11111111.js").write_text("different")
    client.close()
    app.state.database.dispose()
    with pytest.raises(RuntimeError, match="Conflicting content"):
        publish_internal.retain_frontend_assets(current, shared)
