"""Exercise launch guards without starting a service or modifying research stores."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("flag,code", [("--help", 0), ("--dry-run", 2)])
def test_data_installer_checks_flags_before_opening_stores(monkeypatch, flag, code):
    from scripts.ops import install_data_assets

    monkeypatch.setattr(install_data_assets, "ResourceConfig", lambda: pytest.fail("opened stores"))
    with pytest.raises(SystemExit) as stopped:
        install_data_assets.main([flag])
    assert stopped.value.code == code


def test_setup_installs_all_foundations_from_project_root(tmp_path):
    project = tmp_path / "checkout"
    scripts = project / "scripts/dev"
    scripts.mkdir(parents=True)
    setup = scripts / "setup.sh"
    setup.write_text((ROOT / "scripts/dev/setup.sh").read_text())
    (scripts / "env.sh").write_text(":\n")
    binaries = tmp_path / "bin"
    binaries.mkdir()
    uv = binaries / "uv"
    uv.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@"\n')
    uv.chmod(0o755)
    result = subprocess.run(
        ["bash", str(setup)],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{binaries}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=True,
    )
    lines = result.stdout.splitlines()
    assert lines[0] == str(project)
    assert lines[1:4] == ["pip", "install", "--python"]
    assert lines[5:13] == [
        "-e",
        "../research-data",
        "-e",
        "../research-literature",
        "-e",
        "../research-methods",
        "-e",
        ".[dev]",
    ]


def launch(tmp_path, settings):
    # Copy the real launcher; replace only environment activation and uvicorn execution.
    script = (ROOT / "scripts/dev/run_api.sh").read_text()
    script = script.replace('source "$script_dir/env.sh"', ":")
    script = script.replace('cd "$script_dir/../.."', f'cd "{ROOT}"')
    script = script.replace("exec python -m uvicorn", 'printf "LAUNCH %s\\n"')
    launcher = tmp_path / "launch.sh"
    launcher.write_text(script)
    env = {key: value for key, value in os.environ.items() if not key.startswith("GRAMMOSAIC_")}
    env.update(settings)
    return subprocess.run(["bash", str(launcher)], env=env, capture_output=True, text=True)


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"GRAMMOSAIC_RUNTIME_ROOT": str(ROOT / "runtime")},
        {
            "GRAMMOSAIC_RUNTIME_ROOT": str(ROOT / "runtime/development/test-entry"),
            "GRAMMOSAIC_DATABASE_URL_OVERRIDE": f"sqlite+pysqlite:///{ROOT}/runtime/state/accounts.sqlite3",
        },
        {
            "GRAMMOSAIC_RUNTIME_ROOT": str(ROOT / "runtime/development/test-entry"),
            "GRAMMOSAIC_DATABASE_URL_OVERRIDE": "sqlite:///file:runtime/state/other.db?mode=rw&uri=true",
        },
    ],
)
def test_api_rejects_unisolated_store(monkeypatch, settings):
    from scripts.ops import serve_workspace

    monkeypatch.delenv("GRAMMOSAIC_RUNTIME_ROOT", raising=False)
    monkeypatch.delenv("GRAMMOSAIC_DATABASE_URL_OVERRIDE", raising=False)
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(serve_workspace, "_workbench", lambda *a, **kw: pytest.fail("opened store"))
    with pytest.raises(ValueError, match="Development API"):
        serve_workspace.create_development_app()


@pytest.mark.parametrize("port", [None, "19019"])
def test_api_assembles_isolated_launch(tmp_path, port):
    settings = {"GRAMMOSAIC_RUNTIME_ROOT": str(ROOT / "runtime/development/test-entry")}
    if port:
        settings["GRAMMOSAIC_API_PORT"] = port
    result = launch(tmp_path, settings)
    assert result.returncode == 0, result.stderr
    assert "scripts.ops.serve_workspace:create_development_app" in result.stdout
    assert f"LAUNCH {port or '9022'}\n" in result.stdout


def test_environment_rejects_unrelated_python_and_failed_activation(tmp_path):
    conda_root = tmp_path / "conda"
    profile = conda_root / "etc/profile.d"
    profile.mkdir(parents=True)
    (profile / "conda.sh").write_text("conda() { return 1; }\n")
    env = dict(
        os.environ,
        GRAMMOSAIC_CONDA_ROOT=str(conda_root),
        GRAMMOSAIC_SECRETS_FILE=str(tmp_path / "absent"),
    )
    # Exercise the activation guard independently of machine-local install settings.
    (tmp_path / "env.sh").write_bytes((ROOT / "scripts/dev/env.sh").read_bytes())
    result = subprocess.run(
        ["bash", "-c", 'source ./env.sh; result=$?; exit "$result"'],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "activation failed" in result.stderr


def test_environment_reuses_maintained_python():
    result = subprocess.run(
        [
            "bash",
            "-c",
            "source scripts/dev/env.sh && conda() { return 99; }; source scripts/dev/env.sh",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_development_respects_explicit_secrets_before_loading_machine_default(tmp_path):
    (tmp_path / "env.sh").write_bytes((ROOT / "scripts/dev/env.sh").read_bytes())
    (tmp_path / "env.local.sh").write_text("export GRAMMOSAIC_SECRETS_FILE=$PWD/machine.env\n")
    (tmp_path / "machine.env").write_text("MACHINE_ONLY=yes\n")
    selected = tmp_path / "isolated.env"
    selected.write_text("LOCAL_ONLY=yes\n")
    command = (
        'source ./env.sh && source ./env.sh && '
        '[[ "$GRAMMOSAIC_SECRETS_FILE" == "$PWD/isolated.env" '
        '&& "$LOCAL_ONLY" == yes && -z "${MACHINE_ONLY:-}" ]]'
    )
    subprocess.run(
        ["bash", "-c", command], cwd=tmp_path,
        env={**os.environ, "GRAMMOSAIC_SECRETS_FILE": str(selected)}, check=True,
    )


@pytest.mark.parametrize("line", [
    "from grammosaic.assistant.tasks import usage",
    "from grammosaic import assistant as controller",
    "from .. import assistant",
    "import grammosaic.assistant.tools",
])
def test_research_module_never_requires_assistant_orchestration(tmp_path, monkeypatch, line):
    from scripts.check import structure

    monkeypatch.setattr(structure, "check_docs", lambda root: [])
    module = tmp_path / "grammosaic/research/work.py"
    module.parent.mkdir(parents=True)
    module.write_text("def lookup():\n    " + line + "\n")
    with pytest.raises(SystemExit, match="research records depend on assistant orchestration"):
        structure.check(tmp_path)


def test_development_api_starts_without_a_frontend_build_or_prewarm(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from scripts.ops import serve_workspace

    monkeypatch.setattr(serve_workspace, "cli_runtime_info", lambda **_: {
        "model": "test", "reasoning_effort": "high", "cli_version": "test", "service_user": "test",
    })
    monkeypatch.setattr(serve_workspace, "PROJECT_ROOT", tmp_path)
    root = tmp_path / "runtime/development/isolated-runtime"
    monkeypatch.setenv("GRAMMOSAIC_RUNTIME_ROOT", str(root))
    monkeypatch.setenv("GRAMMOSAIC_DATABASE_URL_OVERRIDE", f"sqlite+pysqlite:///{root.as_uri()}/study.db?uri=true")
    monkeypatch.setenv("GRAMMOSAIC_DEPLOYMENT_FILE", str(tmp_path / "absent-release.json"))
    captured = {}

    def create_app(**kwargs):
        captured.update(kwargs)
        app = FastAPI()

        @app.get("/api/check")
        def check():
            return {"ready": True}

        return app

    monkeypatch.setattr(serve_workspace, "create_app", create_app)
    with TestClient(serve_workspace.create_development_app()) as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/check").json() == {"ready": True}
    assert captured["prewarm_retrieval"] is False
    assert captured["config"].runtime_root == root


def test_release_checks_selected_library_before_switch(tmp_path):
    import json
    from types import SimpleNamespace

    from scripts.ops.serve_workspace import check_retrieval_indexes

    library = tmp_path / "library"
    config = SimpleNamespace(literature_root=library, runtime_root=tmp_path)
    release = library / "releases" / "test" / "manifest.json"
    release.parent.mkdir(parents=True)
    release.write_text("{}")
    (library / "current.json").write_text(
        json.dumps(
            {
                "release": "releases/test/manifest.json",
                "sha256": "f" * 64,
            }
        )
    )
    with pytest.raises(ValueError, match="descriptor changed"):
        check_retrieval_indexes(config)
