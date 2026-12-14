"""Software publication preserves installed scientific assets and research state."""

import hashlib
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import shutil
import sqlite3
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
import httpx

from grammosaic.config import ResourceConfig
from scripts.ops import codex_surrogate, publish_internal


@pytest.fixture
def publication(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["publish_internal"])
    project = tmp_path / "project"
    for directory in ("grammosaic", "scripts", "frontend", "tests/fixtures", "data"):
        (project / directory).mkdir(parents=True)
    for name in ("scripts/__init__.py", "scripts/ops/__init__.py", "scripts/dev/env.sh",
                 "scripts/ops/serve_workspace.py", "scripts/ops/codex_surrogate.py", "scripts/ops/Caddyfile"):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(publish_internal.PROJECT_ROOT / name, project / name)
    style = Path("grammosaic/research/visual_style.json")
    (project / style).parent.mkdir(parents=True)
    shutil.copy2(publish_internal.PROJECT_ROOT / style, project / style)
    (project / "frontend/package.json").write_text("{}")
    (project / "scripts/dev/env.local.sh").write_text("export LOCAL_ONLY_TOKEN=local-secret\n")
    skills = Path("grammosaic/assistant/skills/packages")
    shutil.copytree(publish_internal.PROJECT_ROOT / skills, project / skills)
    (project / "pyproject.toml").write_text('[project]\nname = "test"\n')
    config = ResourceConfig(
        data_root=project / "data",
        runtime_root=tmp_path / "runtime",
        database_url_override=None,
        model_provider="deepseek",
        deepseek_native_web=False,
        deepseek_base_url="https://dev:provider-url-secret@example.test/",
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
    monkeypatch.setattr(publish_internal.shutil, "which", lambda name: name)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(
        codex_surrogate,
        "cli_runtime_info",
        lambda *, codex_home: {
            "model": codex_surrogate.MODEL,
            "reasoning_effort": codex_surrogate.REASONING_EFFORT,
            "cli_version": "codex-cli test",
            "codex_home": str(codex_home or tmp_path / "codex"),
        },
        raising=False,
    )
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
    assert {
        "model_provider", "deepseek_model", "deepseek_native_web", "paratera_model",
    }.isdisjoint(deployment)
    assert "deepseek_api_key" not in deployment
    assert "deepseek_base_url" not in deployment
    assert "paratera_api_key" not in deployment
    assert "scripts/dev/env.local.sh" not in manifest["files"]
    assert not (release / "scripts/dev/env.local.sh").exists()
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
    assert service["apps"][0]["env"] == {
        "CUDA_VISIBLE_DEVICES": "0", "CODEX_HOME": str(config.runtime_root / "cli-state/production"),
    }
    frontend = service["apps"][1]
    assert frontend["name"] == publish_internal.FRONTEND
    assert Path(frontend["env"]["XDG_CONFIG_HOME"]).is_relative_to(config.runtime_root)
    assert frontend["script"] == "caddy" and frontend["cwd"] == str(config.runtime_root / "current-release")
    launcher = (release / "launch.sh").read_text()
    assert "--host 127.0.0.1 --port 9020" in launcher
    assert "export GRAMMOSAIC_CODEX_MODE=continuous" in launcher
    assert commands[-1] == ["pm2", "save"]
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
            result.returncode = int(command[-1] != publish_internal.NAME)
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


def test_publication_backs_up_the_same_file_it_pins_with_connection_options(publication, monkeypatch):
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
    assert target.path == path and dict(target.url.query) == {"mode": "rw", "timeout": "2", "uri": "true"}
    with sqlite3.connect(release / "accounts-before.sqlite3") as snapshot:
        assert snapshot.execute("SELECT * FROM preserved_research").fetchone() == ("original-input",)
        assert not snapshot.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_tasks'").fetchone()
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


def test_publication_preserves_gpu_but_isolates_cli_from_shell_and_previous_release(publication, monkeypatch):
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES")
    monkeypatch.setenv("CODEX_HOME", "/desktop/codex")
    definition = publication.config.runtime_root / "internal-service.json"
    definition.write_text(json.dumps({"apps": [
        {"name": publish_internal.NAME,
         "env": {"CUDA_VISIBLE_DEVICES": "1", "CODEX_HOME": "/previous/codex"}}
    ]}))
    publish_internal.main()
    assert json.loads(definition.read_text())["apps"][0]["env"] == {
        "CUDA_VISIBLE_DEVICES": "1", "CODEX_HOME": str(publication.config.runtime_root / "cli-state/production"),
    }
    release = (publication.config.runtime_root / "current-release").resolve()
    launcher = (release / "launch.sh").read_text()
    assert "/desktop/codex" not in launcher and "/previous/codex" not in launcher
    assert json.loads((release / "deployment.json").read_text())["cli_scope"] == "production"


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


def test_verification_build_uses_fresh_sqlite_and_alternate_loopback_ports(publication, monkeypatch):
    root = publication.config.runtime_root
    project = publication.config.data_root.parent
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
        assert connection.execute("SELECT input_id FROM preserved_research").fetchone() == ("original-input",)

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
            self.wfile.write(json.dumps([self.path, self.headers["Host"], self.headers["Origin"],
                                         self.headers["Cookie"], self.rfile.read(3).decode()]).encode())

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        frontend_port = free.getsockname()[1]
    with ThreadingHTTPServer(("127.0.0.1", 0), Api) as api:
        threading.Thread(target=api.serve_forever, daemon=True).start()
        env = {**os.environ, "GRAMMOSAIC_FRONTEND_PORT": str(frontend_port),
               "GRAMMOSAIC_BACKEND_PORT": str(api.server_port), "GRAMMOSAIC_RETAINED_ASSETS": str(shared)}
        origin = f"http://127.0.0.1:{frontend_port}"
        with subprocess.Popen([caddy, "run", "--config", str(publish_internal.PROJECT_ROOT / "scripts/ops/Caddyfile")],
                              cwd=current, env=env) as server, httpx.Client(base_url=origin, trust_env=False) as client:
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
                response = client.post("/api/check", headers={"Origin": origin, "Cookie": "testsession=abc"}, content="abc")
                assert response.json() == ["/api/check", f"127.0.0.1:{frontend_port}", origin, "testsession=abc", "abc"]
            finally:
                server.terminate()
                api.shutdown()
    (current / "frontend/dist/assets/ReportPanel-11111111.js").write_text("different")
    with pytest.raises(RuntimeError, match="Conflicting content"):
        publish_internal.retain_frontend_assets(current, shared)
