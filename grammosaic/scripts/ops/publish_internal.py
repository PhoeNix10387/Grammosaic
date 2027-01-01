"""Build an isolated release, back up SQLite and switch the internal PM2 service.

With --if-idle the handover is deferred while research work is active.
Credentials remain in the external secrets file loaded by the process launcher.
"""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path

import research_data
import research_literature
import research_methods

import grammosaic
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.config import PROJECT_ROOT, ResourceConfig, variable_search_root
from grammosaic.platform.database import sqlite_file
from grammosaic.platform.handover import mark_transition, pause_writes, publishing, service_lifetime
from scripts.ops.initialize_workspace import initialize_schema
from scripts.ops.service_processes import (
    APPS,
    FRONTEND,
    NAME,
    STOP_SECONDS,
    Services,
    check_endpoints,
    process_environment,
)
from scripts.ops.workspace_maintenance import backup_sqlite, live_database, require_idle

FRONTEND_PORT = 9019
BACKEND_PORT = 9020
API_WORKERS = 1
RELEASE_SCRIPTS = (
    "scripts/__init__.py",
    "scripts/ops/__init__.py",
    "scripts/dev/env.sh",
    "scripts/ops/serve_workspace.py",
    "scripts/ops/cli_runtime.py",
    "scripts/ops/Caddyfile",
)
# Vite publishes everything under public/ verbatim. Only these inputs belong in a build.
FRONTEND_INPUTS = (
    "index.html", "package.json", "package-lock.json", "tsconfig.json", "vite.config.ts",
    "public/world-reference.topo.json", "public/map-source.txt", "public/noto-serif-sc-LICENSE.txt",
)
FOUNDATIONS = (
    (research_data, "research-data/research_data", ("preprocessing/public_sources.json",)),
    (research_literature, "research-literature/research_literature", (
        "commands/catalog_schema.sql", "commands/parsing-policy.json",
    )),
    (research_methods, "research-methods/src/research_methods", ("method_references.json",)),
)


def check_checkout(*outputs):
    """Use one checkout, with all private build outputs outside its source trees."""
    checkout = Path(__file__).resolve().parents[3]
    inputs = [PROJECT_ROOT / name for name in ("frontend", "scripts")]
    for module, directory, _ in ((grammosaic, "grammosaic/grammosaic", ()), *FOUNDATIONS):
        if Path(module.__file__).resolve().parent != checkout / directory:
            raise RuntimeError(f"{module.__name__} must be imported from this checkout")
        inputs.append(checkout / directory)
    for destination in outputs:
        if destination is not None:
            root = destination.resolve()
            if any(root.is_relative_to(path.resolve()) for path in inputs):
                raise ValueError("Release and recovery targets must be outside the source trees")


def copy_inputs(source, destination, names):
    for name in names:
        path = source / name
        if path.resolve() != path or not path.is_file():
            raise RuntimeError(f"Expected a regular release input without redirection: {name}")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def copy_code(source, destination, suffixes=(".py", ".R")):
    """Select source files. Manifests and other data are staged independently."""
    def excluded(directory, names):
        omitted = []
        for name in names:
            path = Path(directory) / name
            if path.is_symlink():
                raise RuntimeError(f"Unexpected symlink in release source: {name}")
            if name.startswith(".") or name == "__pycache__" or (
                not path.is_dir() and path.suffix not in suffixes
            ):
                omitted.append(name)
        return omitted

    if source.resolve() != source:
        raise RuntimeError(f"Unexpected symlink in release source: {source.name}")
    shutil.copytree(source, destination, ignore=excluded)


def retain_frontend_assets(release, directory):
    """Keep immutable browser URLs available across releases, including the first upgrade."""
    from grammosaic.app.http import FINGERPRINTED_ASSET

    assets = release / "frontend/dist/assets"
    if not assets.is_dir():
        return
    directory.mkdir(parents=True, exist_ok=True)
    for original in assets.iterdir():
        if (
            not FINGERPRINTED_ASSET.fullmatch(original.name)
            or not original.is_file()
            or original.is_symlink()
        ):
            continue
        target = directory / original.name
        try:
            # Both locations share a filesystem. A link publishes the complete file atomically.
            target.hardlink_to(original)
        except FileExistsError:
            if not target.samefile(original):
                with original.open("rb") as a, target.open("rb") as b:
                    digest = hashlib.file_digest(a, "sha256").digest()
                    if digest != hashlib.file_digest(b, "sha256").digest():
                        raise RuntimeError(
                            f"Conflicting content for immutable browser asset {target.name}"
                        ) from None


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
    parser.add_argument(
        "--if-idle", action="store_true", help="Defer handover while research work is active"
    )
    parser.add_argument(
        "--build-only", action="store_true",
        help="Save release software and a SQLite backup without switching or starting the service",
    )
    parser.add_argument(
        "--recovery-target", type=Path,
        help="Save a verified private workspace snapshot outside the installation while stopped",
    )
    parser.add_argument(
        "--verification-root",
        type=Path,
        help="Initialize a new isolated runtime for a verification build",
    )
    # The installation owns the service ports. CLI overrides are isolated builds only.
    try:
        frontend = int(os.environ.get("GRAMMOSAIC_FRONTEND_PORT", FRONTEND_PORT))
        backend = int(os.environ.get("GRAMMOSAIC_BACKEND_PORT", BACKEND_PORT))
    except ValueError:
        parser.error("Service ports must be integers")
    if frontend == backend or not all(1024 <= p <= 65535 for p in (frontend, backend)):
        parser.error("Set two distinct service ports between 1024 and 65535")
    parser.add_argument("--frontend-port", type=int, default=frontend)
    parser.add_argument("--backend-port", type=int, default=backend)
    args = parser.parse_args()
    config = ResourceConfig()
    check_checkout(args.verification_root or config.runtime_root, args.recovery_target)
    if args.recovery_target:
        if args.build_only:
            parser.error("A workspace snapshot requires a stopped handover, not --build-only")
        if (args.recovery_target.exists() or args.recovery_target.is_symlink()
                or args.recovery_target.resolve().is_relative_to(config.runtime_root.resolve())):
            parser.error("Choose a new private recovery directory outside the runtime")
    ports = {args.frontend_port, args.backend_port}
    service_ports = {frontend, backend}
    if args.verification_root:
        if (not args.build_only or args.if_idle or len(ports) != 2
                or ports & service_ports or not all(1024 <= port <= 65535 for port in ports)):
            parser.error(
                "Verification requires --build-only and two distinct non-service ports "
                "between 1024 and 65535"
            )
        root = args.verification_root.resolve()
        service_root = config.runtime_root.resolve()
        if root.exists() or (root.is_relative_to(service_root)
                             and not root.is_relative_to(service_root / "development")):
            parser.error(
                "Verification requires a new runtime outside the service state directories"
            )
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
    elif (args.frontend_port, args.backend_port) != (frontend, backend):
        parser.error("Alternate ports require --verification-root")
    releases = config.runtime_root / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    guard = nullcontext() if args.build_only else publishing(config.runtime_root)
    with guard, tempfile.TemporaryDirectory(dir=releases, prefix=".build-") as scratch:
        publish(config, args, Path(scratch), releases / name)


def installed_settings(config, previous):
    """Retain this installation's policies and assets unless explicitly reconfigured."""
    if not (previous / "deployment.json").is_file():
        return config
    old = json.loads((previous / "deployment.json").read_bytes())
    fields = (
        "environment", "extra_browser_origins", "session_lifetime_hours", "web_provider",
        "calculation_slots", "public_software", "database_url_override",
        "research_data_root", "literature_root", "variable_search_root", "models_root",
    )
    settings = type(config)(**{
        **config.model_dump(), "registration_invite_code": config.registration_invite_code,
        **{key: old[key] for key in fields if key in old and key not in config.model_fields_set},
    })
    if "runtime_root" in old:
        old_db = old.get("database_url_override")
        old_path = (
            sqlite_file(old_db).path if old_db
            else Path(old["runtime_root"]).resolve() / "state/accounts.sqlite3"
        )
        if sqlite_file(settings.database_url).path != old_path.resolve():
            raise RuntimeError("Publication cannot switch the active research database")
    return settings


def publish(config, args, scratch, destination):
    from grammosaic.assistant.tasks.runtime import RESEARCH_TASK_WORKERS
    from scripts.ops.cli_runtime import cli_runtime_info

    if not args.verification_root:
        config = installed_settings(config, config.runtime_root / "current-release")
    target_db = sqlite_file(config.database_url, writable=True)
    path = target_db.path
    if not path.is_file():
        raise RuntimeError("Expected existing SQLite account store; no initialization is performed")
    config = config.model_copy(
        update={"cli_scope": "test" if args.verification_root else "production"}
    )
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
    copy_code(PROJECT_ROOT / "grammosaic", release / "grammosaic")
    copy_inputs(PROJECT_ROOT, release, (
        *RELEASE_SCRIPTS, "pyproject.toml", "grammosaic/research/visual_style.json",
        "grammosaic/assistant/skills/packages/registry.json",
    ))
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
    packages = "grammosaic/assistant/skills/packages"
    skills = SkillRegistry(release / packages)
    for item in skills.manifest["skills"]:
        copy_inputs(
            PROJECT_ROOT / packages / item["id"], release / packages / item["id"], item["files"]
        )
    for skill in skills.catalogue():
        for part in skill["parts"]:
            skills.load(skill["id"], part)
    # Freeze the installed foundation code with this application release. Its
    # selected library stays external; later development must not alter this code.
    for foundation, _, resources in FOUNDATIONS:
        source = Path(foundation.__file__).resolve().parent
        target = release / foundation.__name__
        copy_code(source, target)
        copy_inputs(source, target, resources)
    # Resolve independent installations before changing to the release directory.
    settings = config.model_dump(mode="json")
    settings.update(
        runtime_root=str(config.runtime_root.resolve()),
        database_url_override=str(target_db.url) if config.database_url_override else None,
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
    copy_inputs(PROJECT_ROOT / "frontend", build, FRONTEND_INPUTS)
    copy_code(PROJECT_ROOT / "frontend/src", build / "src",
              (".ts", ".tsx", ".css", ".json", ".svg", ".webp"))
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
    # SVG images in saved reports cannot use the page's external font links.
    from grammosaic.app.report_fonts import FONT_FILE, FRONTEND_FONT, RELEASE_FONT

    for asset in (FONT_FILE, "LICENSE"):
        target = release / "frontend" / RELEASE_FONT / asset
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(build / FRONTEND_FONT / asset, target)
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
        'export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"\n'
        'export MKL_NUM_THREADS="${MKL_NUM_THREADS:-1}"\n'
        'export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"\n'
        "export PYTHONDONTWRITEBYTECODE=1\n"
        'export GRAMMOSAIC_DEPLOYMENT_FILE="$PWD/deployment.json"\n'
        "export GRAMMOSAIC_CODEX_MODE=continuous\n"
        f'export CODEX_HOME={shlex.quote(assistant_runtime["codex_home"])}\n'
        'if [[ "${1:-}" == "--check" ]]; then exec python -m scripts.ops.serve_workspace; fi\n'
        "exec python -m uvicorn scripts.ops.serve_workspace:create_published_app "
        f"--factory --host 127.0.0.1 --port {args.backend_port} --workers {API_WORKERS} "
        "--no-access-log\n"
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
    hashes = {}
    for file in sorted(release.rglob("*")):
        if file.is_symlink():
            raise RuntimeError(f"Unexpected symlink in release: {file.relative_to(release)}")
        if file.is_file():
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
    activate(release, destination, config, args, hashes, assistant_runtime)


def check_launch(release, config, args, assistant_runtime, previous_apps):
    """Check either a new release or a recovery target without modifying registrations."""
    previous_backend = next(
        (app.get("env", {}) for app in previous_apps if app.get("name") == NAME), {}
    )
    frontend_env = frontend_environment(config.runtime_root, args.frontend_port, args.backend_port)
    clean = process_environment()
    current = config.runtime_root / "current-release"
    gpu = clean.get("CUDA_VISIBLE_DEVICES", previous_backend.get("CUDA_VISIBLE_DEVICES", "-1"))
    clean["CUDA_VISIBLE_DEVICES"] = gpu
    caddy = shutil.which("caddy")
    if not caddy:
        for app in previous_apps:
            if app.get("name") == FRONTEND:
                caddy = shutil.which(app["script"])
                break
    if not caddy:
        raise RuntimeError("Caddy 2 is required to serve the published frontend")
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
                        "CUDA_VISIBLE_DEVICES": gpu,
                    },
                    "autorestart": True,
                    "kill_timeout": STOP_SECONDS * 1000,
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
    # Inspect the candidate launcher with the same clean environment PM2 receives.
    try:
        check = subprocess.run(
            ["/bin/bash", str(release / "launch.sh"), "--check"],
            cwd=release, env=clean, capture_output=True, text=True, timeout=75, check=True,
        )
        checks = json.loads(check.stdout)
    except (subprocess.SubprocessError, json.JSONDecodeError) as exc:
        # A failed installation script can include sensitive settings in its output.
        reason = "超时" if isinstance(exc, subprocess.TimeoutExpired) else "失败"
        raise RuntimeError(
            f"候选版本启动检查{reason}，服务尚未切换。请核对服务账户的 CLI 登录、"
            "运行环境和资料目录。可在隔离构建的版本目录内运行 bash launch.sh --check。"
        ) from None
    assistant_runtime.update(checks.pop("cli"))
    if checks["cuda_visible_devices"] != gpu:
        raise RuntimeError("Launcher changed the selected retrieval device")
    return clean, next_definition, checks


def activate(release, destination, config, args, hashes, assistant_runtime):
    scratch = release.parent
    target_db = sqlite_file(config.database_url, writable=True)
    path = target_db.path
    definition = config.runtime_root / "internal-service.json"
    previous_definition = definition.read_bytes() if definition.exists() else None
    previous_apps = json.loads(previous_definition)["apps"] if previous_definition else []
    clean, next_definition, checks = check_launch(
        release, config, args, assistant_runtime, previous_apps
    )
    current = config.runtime_root / "current-release"
    previous = current.resolve() if current.is_symlink() else None
    retained = config.runtime_root / "web-assets"
    last = {}
    if previous and (previous / "manifest.json").exists():
        last = json.loads((previous / "manifest.json").read_bytes()).get("service") or {}
        if last.get("cli_proxy_configured") and not checks["cli_proxy_configured"]:
            raise RuntimeError("The service's configured CLI proxy is missing")
    if previous:
        retain_frontend_assets(previous, retained)
    retain_frontend_assets(release, retained)
    services = Services(config.runtime_root, clean)
    existing = services.states()
    services.saved()
    if existing and (not previous or not set(existing) <= {app["name"] for app in previous_apps}):
        raise RuntimeError("Missing original PM2 release or configuration")

    uploads = config.runtime_root / "uploads"
    # Avoid closing the write path while an existing research job needs its user.
    online = existing.get(NAME) == "online"
    if online and last.get("write_barrier") is not True:
        raise RuntimeError("Cannot verify the running API's write barrier")
    if args.if_idle or online:
        require_idle(path, uploads)
    prepared = scratch / destination.name
    temporary = scratch / definition.name
    temporary.write_text(next_definition)
    with (
        pause_writes(config.runtime_root, timeout=0 if args.if_idle else 15),
        live_database(path) as watcher,
    ):
        # A late background commit or external writer invalidates this recovery point.
        original = watcher.execute("PRAGMA data_version").fetchone()

        def unchanged():
            if watcher.execute("PRAGMA data_version").fetchone() != original:
                raise SystemExit("Release deferred: database changed during handover")

        if args.if_idle or online:
            require_idle(path, uploads)
        save_release(release, prepared, path, hashes, assistant_runtime, service=checks)
        unchanged()
        if services.states() != existing:
            raise SystemExit("Release deferred: service state changed during backup")
        with replacing(services, existing, previous, previous_definition, scratch, args):
            unchanged()
            prepared.rename(destination)
            point_to(current, destination)
            temporary.replace(definition)
            with service_lifetime(config.runtime_root, database=path, offline=True):
                initialize_schema(str(target_db.url), runtime_root=config.runtime_root)
                if args.recovery_target:
                    from scripts.ops.restore_workspace import snapshot_stopped

                    snapshot_stopped(
                        config.runtime_root, args.recovery_target, database=path,
                        release=destination.name, foundation=checks["foundation"],
                    )
            for name in existing:
                services.run("delete", name)
            for name in APPS:
                services.start(name)
            check_endpoints(destination, args.frontend_port, args.backend_port)
            services.persist(dict.fromkeys(APPS, "online"))
    print(
        f"Published frontend {args.frontend_port} and local API {args.backend_port}, "
        f"release {destination.name}, SQLite recovery verified"
    )


def point_to(current, target):
    staged = current.with_name("next-release")
    staged.unlink(missing_ok=True)
    try:
        staged.symlink_to(target.resolve(), target_is_directory=True)
        staged.replace(current)
    finally:
        staged.unlink(missing_ok=True)


@contextmanager
def replacing(services, existing, previous, previous_definition, scratch, args):
    current = services.root / "current-release"
    definition = services.definition
    stopped = False
    mark_transition(services.root, pending=True)
    try:
        services.stop(existing)
        if services.states() != dict.fromkeys(existing, "stopped"):
            raise RuntimeError("Original processes did not stop")
        stopped = True
        yield
    except BaseException:
        if stopped:
            services.remove()
            if previous is None:
                current.unlink(missing_ok=True)
            elif not current.is_symlink() or current.resolve() != previous:
                point_to(current, previous)
            if previous_definition is None:
                definition.unlink(missing_ok=True)
            elif not definition.exists() or definition.read_bytes() != previous_definition:
                temporary = scratch / definition.name
                temporary.write_bytes(previous_definition)
                temporary.replace(definition)
        services.restore(existing, scratch)
        active = {name for name, state in existing.items() if state == "online"}
        services.persist(existing)
        if active:
            apps = json.loads(previous_definition)["apps"]
            env = next((a.get("env", {}) for a in apps if a["name"] == FRONTEND), {})
            check_endpoints(
                previous,
                int(env.get("GRAMMOSAIC_FRONTEND_PORT", args.frontend_port)),
                int(env.get("GRAMMOSAIC_BACKEND_PORT", args.backend_port)),
                active=active,
            )
        mark_transition(services.root, pending=False)
        raise
    else:
        mark_transition(services.root, pending=False)


def save_release(release, destination, path, hashes, assistant_runtime, *, service=None):
    backup = release / "accounts-before.sqlite3"
    backup_sqlite(path.resolve(), backup)
    with backup.open("rb") as stream:
        hashes[backup.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    (release / "manifest.json").write_text(
        json.dumps({
            "release": destination.name,
            "assistant_runtime": assistant_runtime,
            "service": service,
            "files": hashes,
        }, indent=2)
    )
    release.rename(destination)


if __name__ == "__main__":
    main()
