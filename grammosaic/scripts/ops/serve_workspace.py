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

import httpx

from grammosaic.app.http import create_app
from grammosaic.assistant.tools.handlers.public_proxy import parse_project_proxy
from grammosaic.config import PROJECT_ROOT, ResourceConfig
from grammosaic.platform.codex_cli import CodexClient, ContinuousCodexClient
from grammosaic.platform.database import sqlite_file
from scripts.ops.cli_runtime import cli_runtime_info


def _cli_factory(*, development=False):
    mode = os.environ.get("GRAMMOSAIC_CODEX_MODE", "continuous")
    if mode == "continuous":
        return ContinuousCodexClient
    if development and mode == "blind":
        return CodexClient
    raise ValueError(
        "GRAMMOSAIC_CODEX_MODE must be continuous, or blind for a development experiment"
    )


def _workbench(config, *, development, release_id=None):
    factory = _cli_factory(development=development)
    info = cli_runtime_info(codex_home=config.codex_home, check_login=True)
    logging.getLogger("uvicorn.error").info(
        "Grammosaic assistant %s (%s, %s), CLI %s, service user %s",
        info["model"], info["reasoning_effort"], "continuous" if factory.persistent else "blind",
        info["cli_version"], info["service_user"],
    )
    return create_app(
        config=config, assistant_client_factory=factory, prewarm_retrieval=not development,
        prewarm_calculations=True, release_id=release_id,
    )


def deployment(settings_path: Path | None = None):
    settings_path = settings_path or Path(
        os.environ.get("GRAMMOSAIC_DEPLOYMENT_FILE", PROJECT_ROOT / "deployment.json")
    )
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
        proxy = parse_project_proxy(value).url
        port = proxy.port or {"http": 80, "https": 443}[proxy.scheme]
        with socket.create_connection((proxy.raw_host.decode("ascii"), port), timeout=3):
            return True
    except httpx.ProxyError:
        raise RuntimeError("Invalid project proxy configuration") from None
    except (OSError, ValueError, OverflowError):
        raise RuntimeError("CLI proxy first hop is unavailable") from None


def check_retrieval_indexes(config):
    """Check the selected releases without loading weights or creating a keyword cache."""
    from research_literature.releases import selected
    from research_literature.search.index import LiteratureSearchIndex

    from grammosaic.assistant.tasks.retrieval import Retrieval
    from grammosaic.assistant.variables.index import VariableIndex

    retrieval = Retrieval(config)
    variable = retrieval.root / "current.json"
    library = config.literature_root / "current.json"
    indexes = {"variable_index": None, "library_index": None}
    if variable.is_file():
        pointer = variable.read_bytes()
        if not retrieval.lexical_only:
            retrieval.check()
            if retrieval.pointer != pointer:
                raise ValueError("Variable release changed during preflight")
            VariableIndex(retrieval.manifest_path.parent)
        indexes["variable_index"] = sha256(pointer).hexdigest()
    if library.is_file():
        pointer = library.read_bytes()
        folder, release = selected(config.literature_root, pointer)
        if not release.get("empty"):
            with LiteratureSearchIndex(folder, selected_search=release["search"]) as index:
                index.probe()
                if not retrieval.lexical_only and (folder / "vectors.npy").is_file():
                    _ = index.vectors
        if library.read_bytes() != pointer:
            raise ValueError("Literature release changed during preflight")
        indexes["library_index"] = sha256(pointer).hexdigest()
    retrieval.keyword_index()
    return indexes


def preflight():
    """Inspect the exact launch environment without opening a research store or sending a turn."""
    from grammosaic.data.sources.foundation import FoundationData

    config, _ = deployment()
    cli = cli_runtime_info(codex_home=config.codex_home, check_login=True)
    proxy_configured = check_proxy()

    return {
        "cli": cli,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "uvicorn": version("uvicorn"),
        "foundation": FoundationData(config.research_data_root).id,
        **check_retrieval_indexes(config),
        "cli_proxy_configured": proxy_configured,
        "write_barrier": True,
        "registration_enabled": bool(
            config.registration_invite_code and config.registration_invite_code.get_secret_value()
        ),
        "secure_cookie": config.environment == "production",
        "session_lifetime_hours": config.session_lifetime_hours,
        "browser_origins": sorted(config.extra_browser_origins),
        "web_provider": config.web_provider,
        "public_software": config.public_software,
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
