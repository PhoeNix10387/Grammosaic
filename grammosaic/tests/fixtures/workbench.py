"""Isolated workbench preview with saved assistance; never use the shared account store."""

import os
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from grammosaic.app.http import create_app as application
from grammosaic.config import PROJECT_ROOT, ResourceConfig
from tests.fixtures.assistant.app import SavedClient


def create_app():
    value = os.environ.get("GRAMMOSAIC_FIXTURE_ROOT")
    if not value:
        raise RuntimeError("Set GRAMMOSAIC_FIXTURE_ROOT to an isolated preview runtime")
    root = Path(value).resolve()
    if root == (PROJECT_ROOT / "runtime").resolve() or (
        root / "state/accounts.sqlite3"
    ).resolve() == Path(ResourceConfig().database_url.removeprefix("sqlite+pysqlite:///")):
        raise RuntimeError("A preview cannot use the maintained research store")
    app = application(
        ResourceConfig(runtime_root=root, database_url_override=None),
        allowed_origins=[f"http://127.0.0.1:{port}" for port in (8917, 8918, 5187)],
        assistant_client_factory=SavedClient,
    )
    build = Path(os.environ.get("GRAMMOSAIC_BROWSER_FRONTEND", str(PROJECT_ROOT / "frontend/dist")))
    app.mount("/", StaticFiles(directory=build, html=True), name="workbench")
    return app
