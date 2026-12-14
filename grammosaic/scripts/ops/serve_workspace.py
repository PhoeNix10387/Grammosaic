"""Start either workbench with the same research assistant transport."""

import json
import logging
import os
from pathlib import Path

from grammosaic.app.http import create_app
from grammosaic.config import PROJECT_ROOT, ResourceConfig
from grammosaic.platform.codex_cli import CodexClient, ContinuousCodexClient
from grammosaic.platform.database import sqlite_file
from scripts.ops.codex_surrogate import cli_runtime_info


def _surrogate_factory(*, development=False):
    mode = os.environ.get("GRAMMOSAIC_CODEX_MODE", "continuous")
    if mode == "continuous":
        return ContinuousCodexClient
    if development and mode == "blind":
        return CodexClient
    raise ValueError("GRAMMOSAIC_CODEX_MODE must be continuous, or blind for a development experiment")


def _workbench(config, *, development):
    factory = _surrogate_factory(development=development)
    info = cli_runtime_info(codex_home=config.codex_home, check_login=True)
    logging.getLogger("uvicorn.error").info(
        "Grammosaic assistant %s (%s, %s), CLI %s, service user %s",
        info["model"], info["reasoning_effort"], "continuous" if factory.persistent else "blind",
        info["cli_version"], info["service_user"],
    )
    return create_app(config=config, assistant_client_factory=factory, prewarm_retrieval=not development)


def create_published_app():
    settings_path = Path(os.environ.get("GRAMMOSAIC_DEPLOYMENT_FILE", PROJECT_ROOT / "deployment.json"))
    settings = json.loads(settings_path.read_text())
    settings["cli_scope"] = "test" if settings.get("cli_scope") == "test" else "production"
    return _workbench(ResourceConfig(**settings), development=False)


def create_development_app():
    config = ResourceConfig(cli_scope="development")
    root = config.runtime_root.resolve()
    development = (PROJECT_ROOT / "runtime/development").resolve()
    if not os.environ.get("GRAMMOSAIC_RUNTIME_ROOT") or development not in root.parents:
        raise ValueError("Development API requires a task directory under runtime/development/.")
    if root not in sqlite_file(config.database_url, writable=True).path.parents:
        raise ValueError("Development API database must be inside its isolated runtime.")
    return _workbench(config, development=True)
