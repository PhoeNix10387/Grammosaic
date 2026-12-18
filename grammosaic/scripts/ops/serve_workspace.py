"""Start either workbench with the same research assistant transport."""

import json
import logging
import os
import platform
import socket
import sqlite3
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

from grammosaic.app.http import create_app
from grammosaic.config import PROJECT_ROOT, ResourceConfig, variable_search_root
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


def _workbench(config, *, development, release_id=None):
    factory = _surrogate_factory(development=development)
    info = cli_runtime_info(codex_home=config.codex_home, check_login=True)
    logging.getLogger("uvicorn.error").info(
        "Grammosaic assistant %s (%s, %s), CLI %s, service user %s",
        info["model"], info["reasoning_effort"], "continuous" if factory.persistent else "blind",
        info["cli_version"], info["service_user"],
    )
    return create_app(
        config=config, assistant_client_factory=factory, prewarm_retrieval=not development,
        release_id=release_id,
    )


def deployment():
    settings_path = Path(os.environ.get("GRAMMOSAIC_DEPLOYMENT_FILE", PROJECT_ROOT / "deployment.json"))
    settings = json.loads(settings_path.read_text())
    settings["cli_scope"] = "test" if settings.get("cli_scope") == "test" else "production"
    return ResourceConfig(**settings), settings_path.resolve().parent


def create_published_app():
    config, release = deployment()
    return _workbench(config, development=False, release_id=release.name)


def check_proxy():
    """Test the configured first hop without sending requests, credentials or model input."""
    value = os.environ.get("GRAMMOSAIC_CODEX_PROXY_URL", "").strip()
    if not value:
        return False
    try:
        proxy = urlsplit(value)
        port = proxy.port or {"http": 80, "https": 443}.get(proxy.scheme)
        if not proxy.hostname or not port:
            raise ValueError
        with socket.create_connection((proxy.hostname, port), timeout=3):
            return True
    except (OSError, ValueError, OverflowError):
        raise RuntimeError("CLI proxy configuration or first hop is unavailable") from None


def preflight():
    """Inspect the exact launch environment without opening a research store or sending a turn."""
    from grammosaic.data.sources.foundation import FoundationData

    config, _ = deployment()
    cli = cli_runtime_info(codex_home=config.codex_home, check_login=True)
    proxy_configured = check_proxy()

    def pointer(root):
        current = root / "current.json"
        return sha256(current.read_bytes()).hexdigest() if current.is_file() else None

    return {
        "cli": cli,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "uvicorn": version("uvicorn"),
        "foundation": FoundationData(config.research_data_root).id,
        "variable_index": pointer(variable_search_root(config)),
        "library_index": pointer(config.literature_root),
        "cli_proxy_configured": proxy_configured,
        "write_barrier": True,
        "registration_enabled": bool(
            config.registration_invite_code and config.registration_invite_code.get_secret_value()
        ),
        "secure_cookie": config.environment == "production",
        "session_lifetime_hours": config.session_lifetime_hours,
        "browser_origins": sorted(config.extra_browser_origins),
        "web_provider": config.web_provider,
        "calculation_slots": config.calculation_slots,
        "numerical_threads": {
            name: os.environ.get(name) for name in
            ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS")
        },
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
    }


def create_development_app():
    config = ResourceConfig(cli_scope="development")
    root = config.runtime_root.resolve()
    development = (PROJECT_ROOT / "runtime/development").resolve()
    if not os.environ.get("GRAMMOSAIC_RUNTIME_ROOT") or development not in root.parents:
        raise ValueError("Development API requires a task directory under runtime/development/.")
    if root not in sqlite_file(config.database_url, writable=True).path.parents:
        raise ValueError("Development API database must be inside its isolated runtime.")
    return _workbench(config, development=True)


if __name__ == "__main__":
    print(json.dumps(preflight()))
