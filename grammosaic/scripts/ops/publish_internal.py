"""Build an isolated 9019 release, back up SQLite and switch the internal PM2 service.

With --if-idle the handover is deferred while research work is active.
Credentials remain in the external secrets file loaded by the process launcher.
"""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import research_data
import research_literature
import research_methods

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.config import PROJECT_ROOT, ResourceConfig, variable_search_root

NAME = "grammosaic-internal"
FRONTEND = "grammosaic-frontend"
FRONTEND_PORT = 9019
BACKEND_PORT = 9020
API_WORKERS = 1


def require_idle(path, uploads):
    """Check the same store used by the running release just before handover."""
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute(
            """SELECT
               EXISTS(SELECT 1 FROM workspace_tasks WHERE status IN ('queued','running','stopping')),
               EXISTS(SELECT 1 FROM workspace_preparations WHERE status IN ('queued','running')),
               EXISTS(SELECT 1 FROM workspace_relationship_jobs WHERE status IN ('queued','running')
                      OR json_extract(payload,'$.ess_status')='running'
                      OR json_extract(payload,'$.predictive.prior')='running'
                      OR json_extract(payload,'$.predictive.posterior')='running'),
               EXISTS(SELECT 1 FROM workspace_code_runs
                      WHERE json_extract(payload,'$.status') IN ('queued','running'))"""
        ).fetchone()
    busy = [label for label, active in zip(
        ("assistant", "preparation", "model or diagnostic", "code"), row, strict=True
    ) if active]
    if any(not all((marker.parent / f"{kind}.json").is_file() for kind in ("text", "metadata"))
           for marker in uploads.glob("*/*/prepare")):
        busy.append("document preparation")
    if busy:
        raise SystemExit("Release deferred: active " + ", ".join(busy))


def retain_frontend_assets(release, directory):
    """Keep immutable browser URLs available across releases, including the first upgrade."""
    from grammosaic.app.http import FINGERPRINTED_ASSET

    assets = release / "frontend/dist/assets"
    if not assets.is_dir():
        return
    directory.mkdir(parents=True, exist_ok=True)
    for original in assets.iterdir():
        if not FINGERPRINTED_ASSET.fullmatch(original.name) or not original.is_file() or original.is_symlink():
            continue
        target = directory / original.name
        try:
            # Both locations are in the runtime filesystem. Linking publishes complete bytes atomically.
            target.hardlink_to(original)
        except FileExistsError:
            if not target.samefile(original):
                with original.open("rb") as a, target.open("rb") as b:
                    if hashlib.file_digest(a, "sha256").digest() != hashlib.file_digest(b, "sha256").digest():
                        raise RuntimeError(f"Conflicting content for immutable browser asset {target.name}")


def frontend_environment(runtime_root, frontend_port=FRONTEND_PORT, backend_port=BACKEND_PORT):
    root = runtime_root.resolve()
    return {
        "GRAMMOSAIC_RETAINED_ASSETS": str(root / "web-assets"),
        "GRAMMOSAIC_FRONTEND_PORT": str(frontend_port),
        "GRAMMOSAIC_BACKEND_PORT": str(backend_port),
        "XDG_CONFIG_HOME": str(root / "services/config"),
        "XDG_DATA_HOME": str(root / "services/data"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if-idle", action="store_true", help="Defer handover while research work is active")
    parser.add_argument("--build-only", action="store_true", help="Save a complete release and recovery backup without switching or starting the service")
    parser.add_argument("--verification-root", type=Path, help="Initialize a new isolated runtime for a verification build")
    parser.add_argument("--frontend-port", type=int, default=FRONTEND_PORT)
    parser.add_argument("--backend-port", type=int, default=BACKEND_PORT)
    args = parser.parse_args()
    config = ResourceConfig()
    ports = {args.frontend_port, args.backend_port}
    service_ports = {FRONTEND_PORT, BACKEND_PORT}
    if args.verification_root:
        if (not args.build_only or args.if_idle or len(ports) != 2
                or ports & service_ports or not all(1024 <= port <= 65535 for port in ports)):
            parser.error("Verification requires --build-only and two distinct non-service ports between 1024 and 65535")
        root = args.verification_root.resolve()
        service_root = config.runtime_root.resolve()
        if root.exists() or (root.is_relative_to(service_root)
                             and not root.is_relative_to(service_root / "development")):
            parser.error("Verification requires a new runtime outside the service state directories")
        from scripts.ops.initialize_workspace import initialize

        config = type(config)(**{
            **config.model_dump(),
            "runtime_root": root,
            "variable_search_root": variable_search_root(config).resolve(),
            "database_url_override": None,
            "extra_browser_origins": (),
        })
        root.mkdir(parents=True)
        initialize(config)
    elif (args.frontend_port, args.backend_port) != (FRONTEND_PORT, BACKEND_PORT):
        parser.error("Alternate ports require --verification-root")
    releases = config.runtime_root / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    with tempfile.TemporaryDirectory(dir=releases, prefix=".build-") as scratch:
        publish(config, args, Path(scratch), releases / name)


def publish(config, args, scratch, destination):
    from grammosaic.assistant.tasks.runtime import RESEARCH_TASK_WORKERS
    from scripts.ops.codex_surrogate import cli_runtime_info

    path = Path(config.database_url.removeprefix("sqlite+pysqlite:///"))
    if not config.database_url.startswith("sqlite+pysqlite:///") or not path.is_file():
        raise RuntimeError("Expected existing SQLite account store; no initialization is performed")
    definition = config.runtime_root / "internal-service.json"
    previous_definition = (
        definition.read_bytes() if not args.verification_root and definition.exists() else None
    )
    try:
        previous_apps = json.loads(previous_definition).get("apps", []) if previous_definition else []
    except json.JSONDecodeError:
        if not args.build_only:
            raise
        previous_apps = []
    previous_backend = next((app.get("env", {}) for app in previous_apps if app.get("name") == NAME), {})
    config = config.model_copy(update={"cli_scope": "test" if args.verification_root else "production"})
    assistant_runtime = {
        **cli_runtime_info(codex_home=config.codex_home),
        "transport": "codex_cli",
        "persistent_threads": True,
        "runtime_root": str(config.runtime_root.resolve()),
        "api_workers": API_WORKERS,
        "research_task_workers": RESEARCH_TASK_WORKERS,
    }
    release = scratch / "software"
    release.mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(PROJECT_ROOT / "grammosaic", release / "grammosaic", ignore=ignore)
    for name in ("scripts/__init__.py", "scripts/ops/__init__.py", "scripts/dev/env.sh",
                 "scripts/ops/serve_workspace.py", "scripts/ops/codex_surrogate.py", "scripts/ops/Caddyfile"):
        target = release / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROJECT_ROOT / name, target)
    if args.verification_root:
        caddyfile = release / "scripts/ops/Caddyfile"
        site = f":{{$GRAMMOSAIC_FRONTEND_PORT:{FRONTEND_PORT}}} {{\n"
        upstream = f"127.0.0.1:{{$GRAMMOSAIC_BACKEND_PORT:{BACKEND_PORT}}}"
        caddy_config = caddyfile.read_text()
        if site not in caddy_config or upstream not in caddy_config:
            raise RuntimeError("Could not isolate the verification frontend listener")
        caddyfile.write_text(
            caddy_config.replace(site, f":{args.frontend_port} {{\n\tbind 127.0.0.1\n", 1)
            .replace(upstream, f"127.0.0.1:{args.backend_port}", 1)
        )
    local_env = PROJECT_ROOT / "scripts/dev/env.local.sh"
    skills = SkillRegistry(release / "grammosaic/assistant/skills/packages")
    for skill in skills.catalogue():
        for part in skill["parts"]:
            skills.load(skill["id"], part)
    shutil.copy2(PROJECT_ROOT / "pyproject.toml", release / "pyproject.toml")
    # Freeze the installed foundation code with this application release. Its
    # selected library stays external; later development must not alter this code.
    for foundation in (research_data, research_literature, research_methods):
        shutil.copytree(
            Path(foundation.__file__).parent,
            release / foundation.__name__,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    # Pinned inputs and the ordinary account store are shared across releases.
    (release / "data").symlink_to(config.data_root.resolve(), target_is_directory=True)
    settings = config.model_dump(mode="json")
    settings.update(
        runtime_root=str(config.runtime_root.resolve()),
        database_url_override=(
            f"sqlite+pysqlite:///{path.resolve()}" if config.database_url_override else None
        ),
        data_root=str(config.data_root.resolve()),
        models_root=str(config.models_root.resolve()),
        literature_root=str(config.literature_root.resolve()),
        research_data_root=str(config.research_data_root.resolve()),
        variable_search_root=(
            str(config.variable_search_root.resolve()) if config.variable_search_root else None
        ),
    )
    settings["extra_browser_origins"] = sorted(
        set(config.extra_browser_origins)
        | {f"http://{host}:{args.frontend_port}" for host in ("localhost", "127.0.0.1")}
    )
    (release / "deployment.json").write_text(json.dumps(settings, indent=2))
    build = release / "frontend"
    shutil.copytree(PROJECT_ROOT / "frontend", build, ignore=shutil.ignore_patterns(
        "node_modules", "dist", "*.tsbuildinfo",
    ))
    for command in (["npm", "ci", "--offline"], ["npm", "run", "build"]):
        subprocess.run(command, cwd=build, check=True)
    if not (build / "dist/index.html").is_file():
        raise RuntimeError("Frontend build is missing index.html")
    build = build.rename(scratch / "frontend-build")
    (release / "frontend").mkdir()
    (build / "dist").rename(release / "frontend/dist")
    # Reports read the same cartography locally as the browser downloads.
    public = release / "frontend/public"
    public.mkdir()
    (public / "world-reference.topo.json").hardlink_to(
        release / "frontend/dist/world-reference.topo.json"
    )
    launcher = release / "launch.sh"
    launcher.write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\n"
        'cd -- "$(dirname -- "${BASH_SOURCE[0]}")"\n'
        'grammosaic_launch_secrets_file="${GRAMMOSAIC_SECRETS_FILE:-}"\n'
        f"install_env=${{GRAMMOSAIC_INSTALL_ENV:-{shlex.quote(str(local_env.resolve()))}}}\n"
        'if [[ -f "$install_env" ]]; then source "$install_env"; fi\n'
        'if [[ -n "$grammosaic_launch_secrets_file" ]]; then\n'
        '  export GRAMMOSAIC_SECRETS_FILE="$grammosaic_launch_secrets_file"\n'
        "fi\n"
        "source scripts/dev/env.sh\n"
        'export GRAMMOSAIC_DEPLOYMENT_FILE="$PWD/deployment.json"\n'
        "export GRAMMOSAIC_CODEX_SOL=continuous\n"
        f'export CODEX_HOME={shlex.quote(assistant_runtime["codex_home"])}\n'
        "exec python -m uvicorn scripts.ops.serve_workspace:create_published_app "
        f"--factory --host 127.0.0.1 --port {args.backend_port} --workers {API_WORKERS}\n"
    )
    frontend_env = frontend_environment(config.runtime_root, args.frontend_port, args.backend_port)
    frontend_launcher = release / "launch-frontend.sh"
    frontend_launcher.write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\n"
        'cd -- "$(dirname -- "${BASH_SOURCE[0]}")"\n'
        + "".join(f"export {key}={shlex.quote(value)}\n" for key, value in frontend_env.items())
        + "exec caddy run --config scripts/ops/Caddyfile\n"
    )
    # Hash immutable software while the current service is still available.
    files = [release / "deployment.json", release / "pyproject.toml", launcher, frontend_launcher]
    for directory in (
        "grammosaic",
        "research_data",
        "research_literature",
        "research_methods",
        "scripts",
        "frontend/dist",
        "frontend/public",
    ):
        files.extend(p for p in (release / directory).rglob("*") if p.is_file())
    hashes = {}
    for file in files:
        if "__pycache__" not in file.parts:
            with file.open("rb") as stream:
                hashes[str(file.relative_to(release))] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    if args.build_only:
        if args.if_idle:
            require_idle(path, config.runtime_root / "uploads")
        save_release(release, destination, path, hashes, assistant_runtime)
        print(f"Prepared release {destination} with verified SQLite recovery backup")
        return
    # Do not store the current shell's credentials in PM2's process definition.
    clean = {
        k: os.environ[k]
        for k in (
            "HOME",
            "PATH",
            "LANG",
            "PM2_HOME",
            "GRAMMOSAIC_SECRETS_FILE",
            "CUDA_VISIBLE_DEVICES",
            "GRAMMOSAIC_INSTALL_ENV",
        )
        if k in os.environ
    }
    pm2 = shutil.which("pm2")
    if not pm2:
        raise RuntimeError("PM2 is required for the internal service")

    def manage(*args, check=True):
        return subprocess.run([pm2, *args], env=clean, capture_output=True, text=True, check=check)

    current = config.runtime_root / "current-release"
    previous = current.resolve() if current.is_symlink() else None
    staged = config.runtime_root / "next-release"
    gpu = clean.get("CUDA_VISIBLE_DEVICES")
    if gpu is None:
        gpu = previous_backend.get("CUDA_VISIBLE_DEVICES")
    caddy = shutil.which("caddy")
    if not caddy:
        for app in previous_apps:
            if app.get("name") == FRONTEND:
                caddy = shutil.which(app["script"])
                break
    if not caddy:
        raise RuntimeError("Caddy 2 is required to serve the published frontend")
    retained = config.runtime_root / "web-assets"
    subprocess.run([caddy, "validate", "--config", "scripts/ops/Caddyfile"],
                   env={**clean, **frontend_env}, cwd=release, check=True)
    next_definition = json.dumps(
        {
            "apps": [
                {
                    "name": NAME,
                    "script": str(current / "launch.sh"),
                    "interpreter": "/bin/bash",
                    "cwd": str(current),
                    "env": {
                        "CODEX_HOME": assistant_runtime["codex_home"],
                        **({"CUDA_VISIBLE_DEVICES": gpu} if gpu is not None else {}),
                    },
                    "autorestart": True,
                    "kill_timeout": 15000,
                    "restart_delay": 2000,
                    "time": True,
                },
                {
                    "name": FRONTEND,
                    "script": caddy,
                    "args": ["run", "--config", "scripts/ops/Caddyfile"],
                    "interpreter": "none",
                    "cwd": str(current),
                    "env": frontend_env,
                    "autorestart": True,
                    "restart_delay": 2000,
                    "time": True,
                }
            ]
        }
    )
    existing = [app for app in (NAME, FRONTEND) if manage("describe", app, check=False).returncode == 0]
    if args.if_idle:
        require_idle(path, config.runtime_root / "uploads")
    if previous:
        retain_frontend_assets(previous, retained)
    retain_frontend_assets(release, retained)
    # SQLite online backup captures one consistent snapshot while the current
    # process continues serving tabs. The live database is shared through handover.
    prepared = scratch / destination.name
    save_release(release, prepared, path, hashes, assistant_runtime)
    if args.if_idle:
        require_idle(path, config.runtime_root / "uploads")
    prepared.rename(destination)
    switched = False
    definition_changed = False
    try:
        for app in existing:
            manage("stop", app)
        staged.unlink(missing_ok=True)
        staged.symlink_to(destination.resolve(), target_is_directory=True)
        staged.replace(current)
        switched = True
        definition_changed = True
        definition.write_text(next_definition)
        from sqlalchemy.schema import CreateIndex

        from grammosaic.app.accounts.initialization import initialize_accounts
        from grammosaic.app.storage import ARTIFACT_READING_INDEX, PATH_ARTIFACT_INDEX, PROPOSAL_START_INDEX, TABLES
        from grammosaic.platform.database import Base, Database

        database = Database(config.database_url)
        try:
            # Register account metadata before resolving owner foreign keys. Existing
            # account/session tables and rows are retained by checkfirst initialization.
            initialize_accounts(database)
            Base.metadata.create_all(database.engine, tables=TABLES, checkfirst=True)
            # create_all skips indexes on an existing table.
            with database.engine.begin() as connection:
                for index in (PATH_ARTIFACT_INDEX, ARTIFACT_READING_INDEX, PROPOSAL_START_INDEX):
                    connection.execute(CreateIndex(index, if_not_exists=True))
        finally:
            database.dispose()
        for app in existing:
            manage("delete", app)
        for app in (NAME, FRONTEND):
            manage("start", str(definition), "--only", app)
        for url in ("http://127.0.0.1:9020/openapi.json", "http://127.0.0.1:9019/",
                    "http://127.0.0.1:9019/openapi.json"):
            for _ in range(60):
                try:
                    with urllib.request.urlopen(url, timeout=3) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError(f"Published endpoint did not become healthy: {url}")
        manage("save")
    except Exception:
        for app in (FRONTEND, NAME):
            manage("delete", app, check=False)
        if switched:
            if previous:
                staged.unlink(missing_ok=True)
                staged.symlink_to(previous, target_is_directory=True)
                staged.replace(current)
            else:
                current.unlink()
        if definition_changed:
            if previous_definition is not None:
                definition.write_bytes(previous_definition)
            else:
                definition.unlink(missing_ok=True)
        for app in existing:
            manage("start", str(definition), "--only", app)
        raise
    print(f"Published frontend 9019 and local API 9020 · release {destination.name} · SQLite recovery verified")


def save_release(release, destination, path, hashes, assistant_runtime):
    backup = release / "accounts-before.sqlite3"
    with (
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as source,
        sqlite3.connect(backup) as target,
    ):
        source.backup(target)
        if target.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Recovery backup failed integrity check")
    with backup.open("rb") as stream:
        hashes[backup.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    (release / "manifest.json").write_text(
        json.dumps({
            "release": destination.name,
            "assistant_runtime": assistant_runtime,
            "files": hashes,
        }, indent=2)
    )
    release.rename(destination)


if __name__ == "__main__":
    main()
