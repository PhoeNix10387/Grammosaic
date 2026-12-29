"""Software publication preserves installed scientific assets and research state."""

import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from grammosaic.config import ResourceConfig
from scripts.ops import cli_runtime, publish_internal, service_processes


@pytest.fixture
def publication(tmp_path, monkeypatch):
    monkeypatch.delenv("GRAMMOSAIC_FRONTEND_PORT", raising=False)
    monkeypatch.delenv("GRAMMOSAIC_BACKEND_PORT", raising=False)
    monkeypatch.setattr(sys, "argv", ["publish_internal"])
    project = tmp_path / "project"
    for directory in ("grammosaic", "scripts", "frontend", "tests/fixtures"):
        (project / directory).mkdir(parents=True)
    for name in publish_internal.RELEASE_SCRIPTS:
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(publish_internal.PROJECT_ROOT / name, project / name)
    style = Path("grammosaic/research/visual_style.json")
    (project / style).parent.mkdir(parents=True)
    shutil.copy2(publish_internal.PROJECT_ROOT / style, project / style)
    (project / "frontend/src").mkdir()
    for name in publish_internal.FRONTEND_INPUTS:
        path = project / "frontend" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
    (project / "scripts/dev/env.local.sh").write_text("export LOCAL_ONLY_TOKEN=local-secret\n")
    skills = Path("grammosaic/assistant/skills/packages")
    shutil.copytree(publish_internal.PROJECT_ROOT / skills, project / skills)
    (project / "pyproject.toml").write_text('[project]\nname = "test"\n')
    config = ResourceConfig(
        research_data_root=tmp_path / "public-sources",
        variable_search_root=tmp_path / "variable-index",
        runtime_root=tmp_path / "runtime",
        database_url_override=None,
        registration_invite_code="isolated-publication-secret",
    )
    # Publication must not interpret or change scientific installation pointers.
    asset_pointer = config.variable_search_root / "current.json"
    asset_pointer.parent.mkdir(parents=True)
    asset_pointer.write_bytes(b"installed asset owned by the data installer")
    database = config.runtime_root / "state/accounts.sqlite3"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE preserved_research (input_id TEXT)")
        connection.execute("INSERT INTO preserved_research VALUES ('original-input')")

    monkeypatch.setattr(publish_internal, "PROJECT_ROOT", project)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(publish_internal, "ResourceConfig", lambda: config)
    monkeypatch.setattr(publish_internal.shutil, "which", lambda name: name)
    home = tmp_path / "pm2"
    home.mkdir()
    monkeypatch.setenv("PM2_HOME", str(home))
    monkeypatch.setattr(
        service_processes, "process_directory",
        lambda pid: config.runtime_root / "current-release",
    )
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(
        cli_runtime,
        "cli_runtime_info",
        lambda *, codex_home: {
            "model": cli_runtime.MODEL,
            "reasoning_effort": cli_runtime.REASONING_EFFORT,
            "cli_version": "codex-cli test",
            "codex_home": str(codex_home or tmp_path / "codex"),
        },
        raising=False,
    )
    commands = []
    states = {}

    def run(command, **kwargs):
        commands.append(command)
        stdout = ""
        if command[-1] == "--check":
            stdout = json.dumps({
                "cli": {}, "cli_proxy_configured": True, "write_barrier": True,
                "foundation": "fixture-data",
                "cuda_visible_devices": kwargs["env"]["CUDA_VISIBLE_DEVICES"],
            })
        if command[:2] in (["pm2", "jlist"], ["pm2", "save"]):
            rows = [
                {"name": name, "status": state, "env": {},
                 "pm_cwd": str(config.runtime_root / "current-release")}
                for name, state in states.items()
            ]
            if command[1] == "jlist":
                stdout = json.dumps([
                    {"name": row["name"], "pid": 123, "pm2_env": row} for row in rows
                ])
            else:
                dump = home / "dump.pm2"
                if dump.exists():
                    shutil.copyfile(dump, home / "dump.pm2.bak")
                if rows or "--force" in command:
                    dump.write_text(json.dumps(rows))
        if command[:2] == ["pm2", "stop"]:
            states[command[-1]] = "stopped"
        if command[:2] == ["pm2", "delete"]:
            states.pop(command[-1], None)
        if command[:2] == ["pm2", "start"]:
            entry = next(
                app for app in json.loads(Path(command[2]).read_bytes())["apps"]
                if app["name"] == command[-1]
            )
            states[command[-1]] = "online" if entry.get("autostart", True) else "stopped"
        if command == ["npm", "run", "build"]:
            assert (kwargs["cwd"].parent / style).is_file()
            from grammosaic.app.report_fonts import FONT_FILE, FRONTEND_FONT

            font = kwargs["cwd"] / FRONTEND_FONT
            (font / "files").mkdir(parents=True)
            (font / "LICENSE").write_text("font license")
            (font / FONT_FILE).write_bytes(b"font bytes")
            output = kwargs["cwd"] / "dist"
            output.mkdir()
            (output / "world-reference.topo.json").write_text("synthetic map bytes")
            (output / "index.html").write_text("<main>Current UI</main>")
        return SimpleNamespace(returncode=0, stdout=stdout)

    monkeypatch.setattr(publish_internal.subprocess, "run", run)
    monkeypatch.setattr(publish_internal, "check_endpoints", lambda *a, **kw: None)

    return SimpleNamespace(
        config=config, commands=commands, database=database, asset_pointer=asset_pointer,
        states=states,
    )


def test_build_stages_only_current_inputs_and_hashes_every_output(publication, monkeypatch):
    project = publish_internal.PROJECT_ROOT
    for name in (
        "frontend/public/snapshot/source.csv", "frontend/public/preview.json",
        "frontend/.env.production", "frontend/.npmrc", "grammosaic/.env",
        "grammosaic/research/preview.json", "grammosaic/research/scratch.sqlite3",
        "grammosaic/assistant/skills/packages/research/notes.md",
    ):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not a release input")
    (project / "frontend/src/entry.tsx").write_text("// entry")
    run = publish_internal.subprocess.run

    def check_inputs(command, **kwargs):
        if command[:2] == ["npm", "ci"]:
            build = kwargs["cwd"]
            assert {
                str(path.relative_to(build)) for path in build.rglob("*") if path.is_file()
            } == {*publish_internal.FRONTEND_INPUTS, "src/entry.tsx"}
        return run(command, **kwargs)

    monkeypatch.setattr(publish_internal.subprocess, "run", check_inputs)
    publish_internal.main()
    release = (publication.config.runtime_root / "current-release").resolve()
    actual = {
        str(path.relative_to(release)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in release.rglob("*") if path.is_file() and path != release / "manifest.json"
    }
    assert actual == json.loads((release / "manifest.json").read_text())["files"]
    assert hashlib.sha256(b"not a release input").hexdigest() not in actual.values()
    assert "grammosaic/assistant/skills/packages/research/SKILL.md" in actual
    assert "export PYTHONDONTWRITEBYTECODE=1" in (release / "launch.sh").read_text()


@pytest.mark.parametrize("name", [
    "frontend/public/world-reference.topo.json", "grammosaic/research/local.py",
    "grammosaic/research/temporary", "scripts/ops/cli_runtime.py",
])
def test_release_cannot_follow_source_links(publication, name):
    target = publish_internal.PROJECT_ROOT / name
    target.unlink(missing_ok=True)
    target.symlink_to(
        publication.database.parent if name.endswith("temporary") else publication.database
    )
    with pytest.raises(RuntimeError, match="symlink|redirection"):
        publish_internal.main()
    assert not publication.commands
    assert not (publication.config.runtime_root / "current-release").exists()


def test_publication_does_not_freeze_another_checkout(publication, monkeypatch):
    other = publication.config.runtime_root.parent / "other/research_methods/__init__.py"
    other.parent.mkdir(parents=True)
    other.write_text("# another checkout")
    monkeypatch.setattr(publish_internal.research_methods, "__file__", str(other))
    with pytest.raises(RuntimeError, match="research_methods.*this checkout"):
        publish_internal.main()
    assert not publication.commands
    assert not (publication.config.runtime_root / "releases").exists()


@pytest.mark.parametrize("option", ["--verification-root", "--recovery-target"])
def test_private_outputs_never_land_in_public_source(publication, monkeypatch, option):
    frontend = publish_internal.PROJECT_ROOT / "frontend"
    alias = publication.database.parent / "target"
    alias.symlink_to(frontend / "public", target_is_directory=True)
    target = alias / "candidate"
    flags = ["--build-only", "--frontend-port", "19019", "--backend-port", "19020"]
    args = flags if option == "--verification-root" else []
    monkeypatch.setattr(sys, "argv", ["publish_internal", option, str(target), *args])
    with pytest.raises(ValueError, match="outside the source trees"):
        publish_internal.main()
    assert not target.exists()
    assert not publication.commands


def test_offline_publication_does_not_mask_missing_wal(publication):
    path = publication.database
    path.with_name(path.name + "-shm").write_bytes(b"unresolved")
    with pytest.raises(ValueError, match="Incomplete SQLite WAL"):
        publish_internal.main()
    assert not path.with_name(path.name + "-wal").exists()
    assert not publication.states


def test_installed_ports_reach_both_service_launchers(publication, monkeypatch):
    monkeypatch.setenv("GRAMMOSAIC_FRONTEND_PORT", "9021")
    monkeypatch.setenv("GRAMMOSAIC_BACKEND_PORT", "9022")
    publish_internal.main()
    root = publication.config.runtime_root
    release = root / "current-release"
    assert "--host 127.0.0.1 --port 9022" in (release / "launch.sh").read_text()
    frontend = json.loads((root / "internal-service.json").read_text())["apps"][1]
    assert frontend["env"]["GRAMMOSAIC_FRONTEND_PORT"] == "9021"
    assert frontend["env"]["GRAMMOSAIC_BACKEND_PORT"] == "9022"
    settings = json.loads((release / "deployment.json").read_text())
    assert "http://127.0.0.1:9021" in settings["extra_browser_origins"]


def test_publication_and_private_snapshot_share_one_maintenance_window(publication, monkeypatch):
    from scripts.ops.restore_workspace import restore_runtime

    root = publication.config.runtime_root
    target = root.parent / "offline"
    monkeypatch.setattr(sys, "argv", ["publish_internal", "--recovery-target", str(target)])
    publish_internal.main()
    manifest = json.loads((target / "snapshot.json").read_text())
    assert manifest["release"] == (root / "current-release").resolve().name
    assert manifest["foundation"] == "fixture-data"
    restored = root.parent / "recovered"
    restore_runtime(target, restored, current=root, foundation="fixture-data")
    with sqlite3.connect(restored / "state/accounts.sqlite3") as db:
        assert db.execute("SELECT * FROM preserved_research").fetchone() == ("original-input",)


def test_isolated_build_reserves_installed_ports(publication, monkeypatch):
    monkeypatch.setenv("GRAMMOSAIC_FRONTEND_PORT", "9021")
    monkeypatch.setenv("GRAMMOSAIC_BACKEND_PORT", "9022")
    target = publication.config.runtime_root.parent / "trial"
    monkeypatch.setattr(sys, "argv", [
        "publish_internal", "--build-only", "--verification-root", str(target),
        "--frontend-port", "19021", "--backend-port", "9021",
    ])
    with pytest.raises(SystemExit):
        publish_internal.main()
    assert not target.exists()


def test_publication_uses_installed_assets_without_rebuilding_or_rebinding(publication):
    config, commands, database = publication.config, publication.commands, publication.database
    publish_internal.main()

    release = (config.runtime_root / "current-release").resolve()
    manifest = json.loads((release / "manifest.json").read_text())
    assert manifest["release"] == release.name
    assert manifest["assistant_runtime"] == {
        "model": "gpt-6.3-astra",
        "reasoning_effort": "high",
        "transport": "codex_cli",
        "cli_version": "codex-cli test",
        "codex_home": str(config.runtime_root / "cli-state/production"),
        "persistent_threads": True,
        "runtime_root": str(config.runtime_root),
        "api_workers": 1,
        "research_task_workers": 4,
    }
    deployment = json.loads((release / "deployment.json").read_text())
    assert deployment["web_provider"] == "codex"
    assert "registration_invite_code" not in deployment
    secret = config.registration_invite_code.get_secret_value()
    for filename in ("deployment.json", "manifest.json", "launch.sh", "launch-frontend.sh"):
        assert secret not in (release / filename).read_text()
    assert "scripts/dev/env.local.sh" not in manifest["files"]
    assert not (release / "scripts/dev/env.local.sh").exists()
    assert (release / "frontend/dist/index.html").read_text() == "<main>Current UI</main>"
    assert {p.name for p in (release / "frontend").iterdir()} == {"dist", "public"}
    from grammosaic.app.report_fonts import FONT_FILE, RELEASE_FONT

    font = release / "frontend" / RELEASE_FONT
    assert (font / "LICENSE").read_text() == "font license"
    assert (font / FONT_FILE).read_bytes() == b"font bytes"
    assert f"frontend/{RELEASE_FONT}/{FONT_FILE}" in manifest["files"]
    map_name = "world-reference.topo.json"
    assert (release / "frontend/public" / map_name).samefile(release / "frontend/dist" / map_name)
    assert not (release / "tests").exists()
    assert not (release / "scripts/experiments").exists()
    assert (release / "scripts/ops/serve_workspace.py").is_file()
    assert (release / "scripts/ops/cli_runtime.py").is_file()
    assert list(release.parent.iterdir()) == [release]
    assert deployment["research_data_root"] == str(config.research_data_root)
    assert deployment["variable_search_root"] == str(config.variable_search_root)
    assert "data_root" not in deployment
    assert not (release / "data").is_symlink()
    assert not (release / "data").exists()
    assert publication.asset_pointer.read_bytes() == (
        b"installed asset owned by the data installer"
    )
    service = json.loads((config.runtime_root / "internal-service.json").read_text())
    assert service["apps"][0]["kill_timeout"] == publish_internal.STOP_SECONDS * 1000
    assert service["apps"][0]["env"] == {
        "CUDA_VISIBLE_DEVICES": "0",
        "CODEX_HOME": str(config.runtime_root / "cli-state/production"),
    }
    frontend = service["apps"][1]
    assert frontend["name"] == publish_internal.FRONTEND
    assert Path(frontend["env"]["XDG_CONFIG_HOME"]).is_relative_to(config.runtime_root)
    assert frontend["script"] == "caddy" and frontend["cwd"] == str(
        config.runtime_root / "current-release"
    )
    launcher = (release / "launch.sh").read_text()
    assert "--host 127.0.0.1 --port 9020" in launcher
    assert "--no-access-log" in launcher
    assert "--no-access-log" in (
        Path(__file__).resolve().parents[2] / "scripts/dev/run_api.sh"
    ).read_text()
    assert "export GRAMMOSAIC_CODEX_MODE=continuous" in launcher
    assert commands.count(["pm2", "save", "--force"]) == 2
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
            Path("models/bayesian_regression/regression_input.R"),
            Path("models/bayesian_regression/prior.R"),
            Path("method_references.json"),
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
    from research_methods.method_references import method_references
    assert method_references("predictive-check")[0]["url"]
    for path in ("validation.R", "models/bayesian_regression/regression_input.R",
                 "models/bayesian_regression/prior.R"):
        resource = importlib.resources.files("research_methods").joinpath(path)
        assert resource.is_file() and pathlib.Path(resource).resolve().is_relative_to(root)
        assert resource.read_text()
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
    "failure", ["backup", "manifest", "switch", "definition", "initialize", "health", "persist"]
)
def test_publication_failure_preserves_original_service(publication, monkeypatch, failure):
    from grammosaic.app.accounts import initialization

    root = publication.config.runtime_root
    old_release = root / "releases/previous"
    old_release.mkdir(parents=True)
    (old_release / "manifest.json").write_text(json.dumps({"service": {"write_barrier": True}}))
    current = root / "current-release"
    current.symlink_to(old_release, target_is_directory=True)
    definition = root / "internal-service.json"
    original_definition = json.dumps({"apps": [
        {"name": publish_internal.NAME}, {"name": publish_internal.FRONTEND}
    ]}).encode()
    definition.write_bytes(original_definition)
    previous = {publish_internal.NAME: "online", publish_internal.FRONTEND: "stopped"}
    publication.states.update(previous)
    publish_internal.initialize_schema(str(publication.config.database_url), runtime_root=root)

    reached = False

    def fail(*args, **kwargs):
        nonlocal reached
        reached = True
        raise OSError("synthetic publication failure")

    if failure == "backup":
        monkeypatch.setattr(sqlite3, "connect", fail)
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
    elif failure == "persist":
        persist = publish_internal.Services.persist

        def interrupt(services, states):
            persist(services, states)
            if states != previous:
                current.unlink()
                fail()

        monkeypatch.setattr(publish_internal.Services, "persist", interrupt)
    else:
        def reject_candidate(release, *args, **kwargs):
            if release != old_release:
                fail()

        monkeypatch.setattr(publish_internal, "check_endpoints", reject_candidate)

    with pytest.raises((OSError, RuntimeError), match="synthetic publication failure|healthy"):
        publish_internal.main()
    assert reached
    assert current.resolve() == old_release
    assert definition.read_bytes() == original_definition
    assert publication.states == previous
    assert not (root / "next-release").exists()
    assert not (root / "release-pending").exists()
    if failure in {"backup", "manifest", "definition"}:
        assert ["pm2", "stop", publish_internal.NAME] not in publication.commands
        return
    assert [
        "pm2", "start", str(definition), "--only", publish_internal.NAME
    ] in publication.commands
    assert ["pm2", "stop", publish_internal.FRONTEND] not in publication.commands
    for name in ("dump.pm2", "dump.pm2.bak"):
        rows = json.loads((Path(os.environ["PM2_HOME"]) / name).read_text())
        assert {item["name"]: item["status"] for item in rows} == previous


@pytest.mark.parametrize("origin", ["live", "dump.pm2", "dump.pm2.bak"])
def test_pm2_save_never_adopts_a_neighbor(publication, origin):
    if origin == "live":
        publication.states["other"] = "online"
    else:
        (Path(os.environ["PM2_HOME"]) / origin).write_text('[{"name":"other"}]')
    with pytest.raises(RuntimeError, match="dedicated PM2 home"):
        publish_internal.main()
    assert all(c[1] in ("ping", "jlist") for c in publication.commands if c[0] == "pm2")


def test_pm2_cold_configuration_preserves_absence_and_checks_backup(publication, monkeypatch):
    root = publication.config.runtime_root
    service = service_processes.Services(root, service_processes.process_environment())
    publication.states.update(dict.fromkeys(service_processes.APPS, "stopped"))
    service.persist(publication.states)
    actual = service.run

    def stale_copy(*command):
        if command[0] != "save":
            return actual(*command)
        return SimpleNamespace(returncode=0)

    publication.states.clear()
    monkeypatch.setattr(service, "run", stale_copy)
    with pytest.raises(RuntimeError, match="Saved PM2"):
        service.persist({})
    monkeypatch.setattr(service, "run", actual)
    service.persist({})
    assert service.saved(required=True) == [{}, {}]


def test_pm2_flushes_both_recovery_files_and_their_directory(publication, monkeypatch):
    service = service_processes.Services(
        publication.config.runtime_root, service_processes.process_environment(),
    )
    home = Path(os.environ["PM2_HOME"])
    written = []
    flush = os.fsync

    def track(fd):
        path = Path(f"/proc/self/fd/{fd}").resolve()
        if path.is_relative_to(home):
            written.append(path)
        flush(fd)

    monkeypatch.setattr(os, "fsync", track)
    service.persist(publication.states)
    assert written == [home / "dump.pm2", home / "dump.pm2.bak", home]


def test_real_pm2_cwd_must_follow_the_running_pid(publication, monkeypatch):
    root = publication.config.runtime_root
    old = root / "old"
    old.mkdir()
    (root / "current-release").symlink_to(old, target_is_directory=True)
    service = service_processes.Services(root, service_processes.process_environment())
    publication.states[publish_internal.NAME] = "online"
    monkeypatch.setattr(service_processes, "process_directory", lambda pid: old)
    assert service.states() == publication.states
    (root / "new").mkdir()
    publish_internal.point_to(root / "current-release", root / "new")
    with pytest.raises(RuntimeError, match="wrong release"):
        service.states()


@pytest.mark.parametrize("interrupted_save", [1, 2])
def test_unverified_rollback_cannot_open_writes(publication, monkeypatch, interrupted_save):
    from grammosaic.platform.handover import accepting_writes

    root = publication.config.runtime_root
    dump = Path(os.environ["PM2_HOME"]) / "dump.pm2"
    original = service_processes.Services.run
    saves = 0

    def truncate(service, *command):
        nonlocal saves
        result = original(service, *command)
        if command[0] == "save":
            saves += 1
            if saves == interrupted_save:
                dump.write_bytes(b"[{")
                raise OSError("Interrupted while writing PM2 dump")
        return result

    monkeypatch.setattr(service_processes.Services, "run", truncate)
    with pytest.raises(RuntimeError, match="Invalid PM2 recovery file"):
        publish_internal.main()
    assert saves == interrupted_save
    assert not accepting_writes(root)
    assert not publication.states
    assert not (root / "current-release").exists()
    assert dump.read_bytes() == b"[{"


def test_publication_backs_up_the_same_file_it_pins_with_connection_options(
    publication, monkeypatch
):
    from grammosaic.platform.database import sqlite_file

    monkeypatch.chdir(publication.config.runtime_root)
    path = publication.database.rename(publication.database.with_name("study #1.db"))
    url = "sqlite+pysqlite:///file:state/study%20%231.db?timeout=2&mode=rw&uri=true"
    config = publication.config.model_copy(update={"database_url_override": url})
    monkeypatch.setattr(publish_internal, "ResourceConfig", lambda: config)
    publish_internal.main()
    release = (config.runtime_root / "current-release").resolve()
    deployment = json.loads((release / "deployment.json").read_text())
    monkeypatch.chdir(release)
    target = sqlite_file(deployment["database_url_override"])
    assert target.path == path and dict(target.url.query) == {
        "mode": "rw",
        "timeout": "2",
        "uri": "true",
    }
    with sqlite3.connect(release / "accounts-before.sqlite3") as snapshot:
        assert snapshot.execute("SELECT * FROM preserved_research").fetchone() == (
            "original-input",
        )
        assert not snapshot.execute(
            "SELECT 1 FROM sqlite_master WHERE name='workspace_tasks'"
        ).fetchone()
    with sqlite3.connect(path) as active:
        assert active.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_tasks'").fetchone()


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


@pytest.mark.parametrize("timed_out", [False, True])
def test_failed_launcher_check_does_not_print_environment_or_stop_service(
    publication, monkeypatch, timed_out,
):
    run = publish_internal.subprocess.run

    def broken(cmd, **kwargs):
        if cmd[-1] == "--check":
            if timed_out:
                raise subprocess.TimeoutExpired(cmd, 75, stderr="local-secret")
            raise subprocess.CalledProcessError(1, cmd, stderr="local-secret")
        return run(cmd, **kwargs)

    monkeypatch.setattr(publish_internal.subprocess, "run", broken)
    reason = "超时" if timed_out else "失败"
    with pytest.raises(RuntimeError, match=f"启动检查{reason}") as error:
        publish_internal.main()
    assert "local-secret" not in str(error.value)
    assert not any(cmd[0] == "pm2" for cmd in publication.commands)
    assert not (publication.config.runtime_root / "current-release").exists()


def test_publication_preserves_gpu_but_isolates_cli_from_shell_and_previous_release(
    publication, monkeypatch
):
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES")
    monkeypatch.setenv("CODEX_HOME", "/desktop/codex")
    definition = publication.config.runtime_root / "internal-service.json"
    definition.write_text(json.dumps({"apps": [
        {"name": publish_internal.NAME,
         "env": {"CUDA_VISIBLE_DEVICES": "1", "CODEX_HOME": "/previous/codex"}}
    ]}))
    publish_internal.main()
    assert json.loads(definition.read_text())["apps"][0]["env"] == {
        "CUDA_VISIBLE_DEVICES": "1",
        "CODEX_HOME": str(publication.config.runtime_root / "cli-state/production"),
    }
    release = (publication.config.runtime_root / "current-release").resolve()
    launcher = (release / "launch.sh").read_text()
    assert "/desktop/codex" not in launcher and "/previous/codex" not in launcher
    assert json.loads((release / "deployment.json").read_text())["cli_scope"] == "production"


@pytest.mark.parametrize("stage", ["queued", "running", "stopping"])
def test_idle_release_waits_for_assistant_calculations_and_uploads(tmp_path, stage):
    path = tmp_path / "test.sqlite3"
    uploads = tmp_path / "uploads"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE workspace_tasks(status TEXT)")
        db.execute("CREATE TABLE workspace_code_runs(payload JSON)")
        db.execute("CREATE TABLE workspace_researches(id TEXT, payload JSON)")
        db.execute("INSERT INTO workspace_tasks VALUES (?)", (stage,))
        db.execute(
            "INSERT INTO workspace_code_runs VALUES (?)",
            (json.dumps({"status": "queued" if stage == "queued" else "running"}),),
        )
    with pytest.raises(SystemExit, match="assistant, code"):
        publish_internal.require_idle(path, uploads)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE workspace_tasks SET status='succeeded'")
    with pytest.raises(SystemExit, match="active code"):
        publish_internal.require_idle(path, uploads)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE workspace_code_runs SET payload=?", (json.dumps({"status": "failed"}),))
    directory = uploads / "study" / "paper"
    directory.mkdir(parents=True)
    original = b"unreadable pdf"
    (directory / "original").write_bytes(original)
    document = {
        "id": "paper", "purpose": "literature", "media_type": "application/pdf",
        "size": len(original), "sha256": hashlib.sha256(original).hexdigest(),
    }
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO workspace_researches VALUES ('study', ?)",
                   (json.dumps({"files": [document]}),))
    (directory / "prepare").touch()
    (directory / "text.json").write_text('{"status":"failed"}')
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


@pytest.mark.parametrize("point", ["backup", "shutdown"])
def test_commit_after_admission_closes_never_disappears(publication, monkeypatch, point):
    root = publication.config.runtime_root
    original = (
        publish_internal.save_release if point == "backup" else publish_internal.Services.stop
    )

    def late_commit(*args, **kwargs):
        original(*args, **kwargs)
        with sqlite3.connect(publication.database) as db:
            db.execute("INSERT INTO preserved_research VALUES ('late-confirmation')")

    if point == "backup":
        monkeypatch.setattr(publish_internal, "save_release", late_commit)
    else:
        monkeypatch.setattr(publish_internal.Services, "stop", late_commit)
    with pytest.raises(SystemExit, match="database changed"):
        publish_internal.main()
    assert not (root / "current-release").exists()
    assert not (root / "internal-service.json").exists()
    assert not publication.states
    with sqlite3.connect(publication.database) as db:
        assert db.execute("SELECT * FROM preserved_research").fetchall() == [
            ("original-input",), ("late-confirmation",)
        ]
    assert not list((root / "releases").iterdir())


def test_publication_inherits_omitted_policy_but_honours_explicit_revocation(
    publication, monkeypatch,
):
    config = publication.config
    old = config.runtime_root / "previous"
    old.mkdir()
    (old / "deployment.json").write_text(json.dumps({
        "extra_browser_origins": ["https://study.example"], "calculation_slots": 1,
        "web_provider": "disabled", "environment": "production", "session_lifetime_hours": 12,
    }))
    for key in ("EXTRA_BROWSER_ORIGINS", "WEB_PROVIDER", "CALCULATION_SLOTS", "ENVIRONMENT"):
        monkeypatch.delenv(f"GRAMMOSAIC_{key}", raising=False)
    current = ResourceConfig(runtime_root=config.runtime_root, _env_file=None)
    retained = publish_internal.installed_settings(current, old)
    assert retained.environment == "production"
    assert retained.session_lifetime_hours == 12
    assert retained.extra_browser_origins == ("https://study.example",)
    assert retained.calculation_slots == 1 and retained.web_provider == "disabled"
    revised = current.model_copy(update={"extra_browser_origins": (), "calculation_slots": 2})
    changed = publish_internal.installed_settings(revised, old)
    assert not changed.extra_browser_origins and changed.calculation_slots == 2


def test_new_release_cannot_redirect_an_existing_store(publication):
    config = publication.config
    old = config.runtime_root / "previous"
    old.mkdir()
    (old / "deployment.json").write_text(json.dumps({"runtime_root": str(config.runtime_root)}))
    redirected = config.model_copy(update={"database_url_override": "sqlite:///another.db"})
    with pytest.raises(RuntimeError, match="active research database"):
        publish_internal.installed_settings(redirected, old)


@pytest.mark.parametrize(
    "outcome", ["success", "unverified", "new_job", "late_write", "health_failure"]
)
def test_online_switch_uses_one_barrier_and_leaves_run_directories_alone(
    publication, monkeypatch, outcome,
):
    root = publication.config.runtime_root
    previous = root / "releases/previous"
    previous.mkdir(parents=True)
    (root / "current-release").symlink_to(previous)
    service = {"cli_proxy_configured": True}
    if outcome != "unverified":
        service["write_barrier"] = True
    (previous / "manifest.json").write_text(json.dumps({"service": service}))
    (root / "internal-service.json").write_text(json.dumps({
        "apps": [{"name": name} for name in publish_internal.APPS]
    }))
    active = dict.fromkeys(publish_internal.APPS, "online")
    publication.states.update(active)
    database = publication.database
    study, run = str(uuid4()), uuid4().hex
    folder = root / "code-runs" / run
    folder.mkdir(parents=True)
    original = folder.stat().st_ino
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE workspace_tasks(status TEXT)")
        db.execute("CREATE TABLE workspace_code_runs(id TEXT, research_id TEXT, payload JSON)")
        db.execute("CREATE TABLE workspace_researches(id TEXT)")
        db.execute("INSERT INTO workspace_researches VALUES (?)", (study,))
        db.execute("INSERT INTO workspace_code_runs VALUES (?,?,?)", (
            run, study, json.dumps({"id": run, "research_id": study, "status": "succeeded"}),
        ))

    idle = publish_internal.require_idle
    stop = publish_internal.Services.stop
    backup = publish_internal.backup_sqlite
    calls = []

    def check_idle(*args):
        idle(*args)
        calls.append("idle")
        if outcome == "new_job":
            with sqlite3.connect(database) as db:
                db.execute("INSERT INTO workspace_tasks VALUES ('queued')")

    def save(source, target):
        assert publication.states == active
        calls.append("backup")
        backup(source, target)

    def shutdown(services, existing):
        stop(services, existing)
        calls.append("shutdown")
        if outcome == "late_write":
            with sqlite3.connect(database) as db:
                db.execute("INSERT INTO preserved_research VALUES ('late')")

    def endpoints(release, *ports, **kwargs):
        if release == previous:
            assert kwargs["active"] == set(active)
            calls.append("original")
        else:
            calls.append("candidate")
            if outcome == "health_failure":
                raise RuntimeError("health failure")

    monkeypatch.setattr(publish_internal, "require_idle", check_idle)
    monkeypatch.setattr(publish_internal, "check_endpoints", endpoints)
    monkeypatch.setattr(publish_internal.Services, "stop", shutdown)
    monkeypatch.setattr(publish_internal, "backup_sqlite", save)
    monkeypatch.setattr(publish_internal, "initialize_schema", lambda url, **kwargs: None)
    switch = ["idle", "idle", "backup", "shutdown"]
    if outcome == "success":
        publish_internal.main()
        assert calls == [*switch, "candidate"]
        assert (root / "current-release").resolve() != previous
    else:
        error, message, expected = {
            "unverified": (RuntimeError, "write barrier", []),
            "new_job": (SystemExit, "active assistant", ["idle"]),
            "late_write": (SystemExit, "database changed", [*switch, "original"]),
            "health_failure": (RuntimeError, "health failure", [*switch, "candidate", "original"]),
        }[outcome]
        with pytest.raises(error, match=message):
            publish_internal.main()
        assert calls == expected
        assert (root / "current-release").resolve() == previous
    assert publication.states == active
    assert folder.stat().st_ino == original and not (folder.parent / study).exists()
    with sqlite3.connect(database) as db:
        count = db.execute("SELECT count(*) FROM preserved_research").fetchone()[0]
        assert count == (2 if outcome == "late_write" else 1)


def test_lost_proxy_blocks_promotion_before_shutdown(publication, monkeypatch):
    root = publication.config.runtime_root
    original = root / "previous"
    original.mkdir()
    (root / "current-release").symlink_to(original)
    (original / "manifest.json").write_text(json.dumps({"service": {"cli_proxy_configured": True}}))
    run = publish_internal.subprocess.run

    def disabled(cmd, **kwargs):
        result = run(cmd, **kwargs)
        if cmd[-1] == "--check":
            result.stdout = json.dumps({**json.loads(result.stdout), "cli_proxy_configured": False})
        return result

    monkeypatch.setattr(publish_internal.subprocess, "run", disabled)
    with pytest.raises(RuntimeError, match="proxy is missing"):
        publish_internal.main()
    assert (root / "current-release").resolve() == original
    assert not any(command[0] == "pm2" for command in publication.commands)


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


def test_verification_build_uses_fresh_sqlite_and_alternate_loopback_ports(
    publication, monkeypatch
):
    root = publication.config.runtime_root
    project = publish_internal.PROJECT_ROOT
    isolated = root / "development" / "verification"
    codex_home = isolated.parent / "codex"
    local_env = project / "scripts/dev/env.local.sh"
    local_env.write_text("export GRAMMOSAIC_SECRETS_FILE=/production/secrets.env\n")
    (project / "scripts/dev/env.sh").write_text(
        'printf "%s\\n" "$GRAMMOSAIC_SECRETS_FILE"\nexit 0\n'
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("GRAMMOSAIC_DATABASE_URL_OVERRIDE", publication.config.database_url)
    monkeypatch.setattr(sys, "argv", [
        "publish_internal", "--build-only", "--verification-root", str(isolated),
        "--frontend-port", "19019", "--backend-port", "19020",
    ])
    publish_internal.main()

    release, = (isolated / "releases").iterdir()
    deployment = json.loads((release / "deployment.json").read_text())
    assert deployment["runtime_root"] == str(isolated)
    assert deployment["database_url_override"] is None
    assert deployment["extra_browser_origins"] == ["http://127.0.0.1:19019", "http://localhost:19019"]
    backend_launcher = (release / "launch.sh").read_text()
    assert str(codex_home) not in backend_launcher
    assert str(isolated / "cli-state/test") in backend_launcher
    assert deployment["cli_scope"] == "test"
    assert "--port 19020" in backend_launcher
    frontend_launcher = (release / "launch-frontend.sh").read_text()
    assert "export GRAMMOSAIC_FRONTEND_PORT=19019\n" in frontend_launcher
    assert "export GRAMMOSAIC_BACKEND_PORT=19020\n" in frontend_launcher
    caddy_config = (release / "scripts/ops/Caddyfile").read_text()
    assert ":19019 {\n\tbind 127.0.0.1" in caddy_config
    assert "reverse_proxy 127.0.0.1:19020" in caddy_config
    assert ":9019" not in caddy_config
    assert ":9020" not in caddy_config
    with subprocess.Popen(
        ["/bin/bash", str(release / "launch.sh")],
        env={
            **os.environ,
            "GRAMMOSAIC_INSTALL_ENV": str(local_env),
            "GRAMMOSAIC_SECRETS_FILE": str(isolated / "secrets.env"),
        },
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        stdout, _ = process.communicate(timeout=5)
    assert process.returncode == 0
    assert stdout.strip() == str(isolated / "secrets.env")
    assert not (root / "current-release").exists()
    assert not (isolated / "current-release").exists()
    assert not any(command[0] == "pm2" for command in publication.commands)
    for path in (isolated / "state/accounts.sqlite3", release / "accounts-before.sqlite3"):
        with sqlite3.connect(path) as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
            assert "workspace_tasks" in tables
            assert "preserved_research" not in tables
    with sqlite3.connect(publication.database) as connection:
        assert connection.execute("SELECT input_id FROM preserved_research").fetchone() == (
            "original-input",
        )


def test_open_tab_can_fetch_old_hashed_assets_after_switch(tmp_path):
    caddy = shutil.which("caddy")
    if not caddy:
        pytest.skip("requires Caddy 2")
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
    class Api(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    [
                        self.path,
                        self.headers["Host"],
                        self.headers["Origin"],
                        self.headers["Cookie"],
                        self.rfile.read(3).decode(),
                    ]
                ).encode()
            )

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        frontend_port = free.getsockname()[1]
    with ThreadingHTTPServer(("127.0.0.1", 0), Api) as api:
        threading.Thread(target=api.serve_forever, daemon=True).start()
        env = {
            **os.environ,
            "GRAMMOSAIC_FRONTEND_PORT": str(frontend_port),
            "GRAMMOSAIC_BACKEND_PORT": str(api.server_port),
            "GRAMMOSAIC_RETAINED_ASSETS": str(shared),
        }
        origin = f"http://127.0.0.1:{frontend_port}"
        with (
            subprocess.Popen(
                [
                    caddy,
                    "run",
                    "--config",
                    str(publish_internal.PROJECT_ROOT / "scripts/ops/Caddyfile"),
                ],
                cwd=current,
                env=env,
            ) as server,
            httpx.Client(base_url=origin, trust_env=False) as client,
        ):
            try:
                for _ in range(100):
                    try:
                        document = client.get("/")
                        break
                    except httpx.ConnectError:
                        time.sleep(0.05)
                else:
                    pytest.fail("Frontend did not start")
                assert document.text == "22222222"
                assert document.headers["cache-control"] == "no-store"
                assert not (shared / "draft.txt").exists()
                for tag in ("11111111", "22222222"):
                    asset = client.get(f"/assets/ReportPanel-{tag}.js")
                    assert asset.text == tag
                    assert "immutable" in asset.headers["cache-control"]
                missing = client.get("/assets/missing-aaaaaaaa.js")
                assert missing.status_code == 404
                assert missing.headers["cache-control"] == "no-store"
                response = client.post(
                    "/api/check",
                    headers={"Origin": origin, "Cookie": "testsession=abc"},
                    content="abc",
                )
                assert response.json() == [
                    "/api/check",
                    f"127.0.0.1:{frontend_port}",
                    origin,
                    "testsession=abc",
                    "abc",
                ]
            finally:
                server.terminate()
                api.shutdown()
    (current / "frontend/dist/assets/ReportPanel-11111111.js").write_text("different")
    with pytest.raises(RuntimeError, match="Conflicting content"):
        publish_internal.retain_frontend_assets(current, shared)
