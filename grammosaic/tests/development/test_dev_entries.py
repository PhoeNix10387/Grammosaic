"""Exercise launch guards without starting a service or modifying research stores."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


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
    ],
)
def test_api_rejects_unisolated_store(tmp_path, settings):
    result = launch(tmp_path, settings)
    assert result.returncode != 0
    assert "LAUNCH" not in result.stdout


@pytest.mark.parametrize("port", [None, "19019"])
def test_api_assembles_isolated_launch(tmp_path, port):
    settings = {"GRAMMOSAIC_RUNTIME_ROOT": str(ROOT / "runtime/development/test-entry")}
    if port:
        settings["GRAMMOSAIC_API_PORT"] = port
    result = launch(tmp_path, settings)
    assert result.returncode == 0, result.stderr
    assert f"LAUNCH {port or '9019'}\n" in result.stdout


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


def test_development_workbench_serves_frontend_and_api_without_prewarm(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from scripts.ops import serve_workspace

    frontend = tmp_path / "frontend/dist"
    frontend.mkdir(parents=True)
    (frontend / "index.html").write_text("<main>Development workbench</main>")
    monkeypatch.setattr(serve_workspace, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("GRAMMOSAIC_RUNTIME_ROOT", str(tmp_path / "isolated-runtime"))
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
        assert client.get("/").text == "<main>Development workbench</main>"
        assert client.get("/api/check").json() == {"ready": True}
    assert captured["prewarm_retrieval"] is False
    assert captured["config"].runtime_root == tmp_path / "isolated-runtime"


def test_development_workbench_requires_frontend_build_before_creating_api(tmp_path, monkeypatch):
    from scripts.ops import serve_workspace

    monkeypatch.setattr(serve_workspace, "PROJECT_ROOT", tmp_path)

    def unexpected_create(**kwargs):
        pytest.fail("API must not be created before checking the frontend build")

    monkeypatch.setattr(serve_workspace, "create_app", unexpected_create)
    with pytest.raises(RuntimeError, match="npm --prefix frontend run build"):
        serve_workspace.create_development_app()
