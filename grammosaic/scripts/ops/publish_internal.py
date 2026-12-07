"""Build an isolated 9019 release, back up SQLite and switch the internal PM2 service.

With --if-idle the handover is deferred while research work is active.
Credentials remain in the external secrets file loaded by the process launcher.
"""

import argparse
import hashlib
import json
import os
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
from grammosaic.config import PROJECT_ROOT, ResourceConfig

NAME = "grammosaic-internal"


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-sol", action="store_true", help="Use the local GPT-6.2 Sol substitute")
    parser.add_argument("--if-idle", action="store_true", help="Defer handover while research work is active")
    parser.add_argument("--build-only", action="store_true", help="Save a complete release and recovery backup without switching or starting the service")
    args = parser.parse_args()
    if args.codex_sol and not shutil.which("codex"):
        raise RuntimeError("Codex CLI is required for the requested substitute")
    config = ResourceConfig()
    releases = config.runtime_root / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    with tempfile.TemporaryDirectory(dir=releases, prefix=".build-") as scratch:
        publish(config, args, Path(scratch), releases / name)


def publish(config, args, scratch, destination):
    release = scratch / "software"
    release.mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(PROJECT_ROOT / "grammosaic", release / "grammosaic", ignore=ignore)
    for name in ("scripts/__init__.py", "scripts/ops/__init__.py", "scripts/dev/env.sh",
                 "scripts/ops/serve_workspace.py", "scripts/ops/codex_surrogate.py"):
        target = release / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROJECT_ROOT / name, target)
    local_env = PROJECT_ROOT / "scripts/dev/env.local.sh"
    if local_env.is_file():
        shutil.copy2(local_env, release / "scripts/dev")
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
        data_root=str(config.data_root.resolve()),
        models_root=str(config.models_root.resolve()),
        literature_root=str(config.literature_root.resolve()),
        research_data_root=str(config.research_data_root.resolve()),
        variable_search_root=(
            str(config.variable_search_root.resolve()) if config.variable_search_root else None
        ),
    )
    settings["extra_browser_origins"] = sorted(
        set(config.extra_browser_origins) | {"http://localhost:9019", "http://127.0.0.1:9019"}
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
        "source scripts/dev/env.sh\n"
        + ("export GRAMMOSAIC_CODEX_SOL=1\n" if args.codex_sol else "")
        + "exec python -m uvicorn scripts.ops.serve_workspace:create_published_app "
        "--factory --host 0.0.0.0 --port 9019 --workers 1\n"
    )
    # Hash immutable software while the current service is still available.
    files = [release / "deployment.json", release / "pyproject.toml", launcher]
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
    path = Path(config.database_url.removeprefix("sqlite+pysqlite:///"))
    if not config.database_url.startswith("sqlite+pysqlite:///") or not path.is_file():
        raise RuntimeError("Expected existing SQLite account store; no initialization is performed")
    if args.build_only:
        if args.if_idle:
            require_idle(path, config.runtime_root / "uploads")
        save_release(release, destination, path, hashes)
        print(f"Prepared release {destination.name} with verified SQLite recovery backup")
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
    definition = config.runtime_root / "internal-service.json"
    previous_definition = definition.read_bytes() if definition.exists() else None
    gpu = clean.get("CUDA_VISIBLE_DEVICES")
    if gpu is None and previous_definition:
        for app in json.loads(previous_definition).get("apps", []):
            if app.get("name") == NAME:
                gpu = app.get("env", {}).get("CUDA_VISIBLE_DEVICES")
                break
    next_definition = json.dumps(
        {
            "apps": [
                {
                    "name": NAME,
                    "script": str(current / "launch.sh"),
                    "interpreter": "/bin/bash",
                    "cwd": str(current),
                    "env": {"CUDA_VISIBLE_DEVICES": gpu} if gpu is not None else {},
                    "autorestart": True,
                    "kill_timeout": 15000,
                    "restart_delay": 2000,
                    "time": True,
                }
            ]
        }
    )
    exists = manage("describe", NAME, check=False).returncode == 0
    if args.if_idle:
        require_idle(path, config.runtime_root / "uploads")
    retained = config.runtime_root / "web-assets"
    if previous:
        retain_frontend_assets(previous, retained)
    retain_frontend_assets(release, retained)
    # SQLite online backup captures one consistent snapshot while the current
    # process continues serving tabs. The live database is shared through handover.
    prepared = scratch / destination.name
    save_release(release, prepared, path, hashes)
    if args.if_idle:
        require_idle(path, config.runtime_root / "uploads")
    prepared.rename(destination)
    switched = False
    definition_changed = False
    try:
        if exists:
            manage("stop", NAME)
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
        if exists:
            manage("delete", NAME)
        manage("start", str(definition), "--only", NAME)
        for _ in range(60):
            try:
                with urllib.request.urlopen("http://127.0.0.1:9019/", timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError("Published frontend did not become healthy")
        with urllib.request.urlopen("http://127.0.0.1:9019/openapi.json", timeout=60) as response:
            assert response.status == 200
    except Exception:
        manage("stop", NAME, check=False)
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
        if exists:
            if manage("describe", NAME, check=False).returncode == 0:
                manage("delete", NAME)
            manage("start", str(definition), "--only", NAME)
        raise
    print(f"Published on port 9019 · release {destination.name} · SQLite recovery verified")


def save_release(release, destination, path, hashes):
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
        json.dumps({"release": destination.name, "files": hashes}, indent=2)
    )
    release.rename(destination)


if __name__ == "__main__":
    main()
