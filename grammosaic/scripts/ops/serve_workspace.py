"""Serve a frozen frontend build and the research API on one internal HTTP origin."""

import json
import os
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from grammosaic.app.http import create_app
from grammosaic.config import PROJECT_ROOT, ResourceConfig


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

    app.mount(
        "/", StaticFiles(directory=PROJECT_ROOT / "frontend/dist", html=True), name="workbench"
    )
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
    app.mount("/", StaticFiles(directory=frontend, html=True), name="workbench")
    return app
