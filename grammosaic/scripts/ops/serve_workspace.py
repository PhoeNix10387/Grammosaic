"""Serve a frozen frontend build and the research API on one internal HTTP origin."""

import json
import os
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from grammosaic.app.http import create_app
from grammosaic.config import PROJECT_ROOT, ResourceConfig


def mount_workbench(app, dist, retained=None):
    assets = dist / "assets"
    if assets.is_dir():
        files = StaticFiles(directory=assets)
        if retained and retained.is_dir():
            files.all_directories.append(str(retained))
        app.mount("/assets", files, name="build-assets")
    app.mount("/", StaticFiles(directory=dist, html=True), name="workbench")


def create_published_app():
    settings_path = Path(
        os.environ.get("GRAMMOSAIC_DEPLOYMENT_FILE", PROJECT_ROOT / "deployment.json")
    )
    settings = json.loads(settings_path.read_text())
    client_factory = None
    if os.environ.get("GRAMMOSAIC_CODEX_SOL") == "1":
        from scripts.ops.codex_surrogate import CodexSol

        client_factory = CodexSol
    app = create_app(
        config=ResourceConfig(**settings),
        assistant_client_factory=client_factory,
        prewarm_retrieval=True,
    )

    mount_workbench(app, PROJECT_ROOT / "frontend/dist", Path(settings["runtime_root"]) / "web-assets")
    return app


def create_development_app():
    """Serve the current local frontend build without retrieval prewarming."""
    frontend = PROJECT_ROOT / "frontend/dist"
    if not (frontend / "index.html").is_file():
        raise RuntimeError(
            "Frontend build is missing. Run `npm --prefix frontend run build` "
            "before starting the development workbench."
        )
    app = create_app(config=ResourceConfig(), prewarm_retrieval=False)
    mount_workbench(app, frontend)
    return app
