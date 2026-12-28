"""Exercise the documented local API command without a CLI account."""

import re
import shlex
import subprocess
import sys
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

import pytest

from grammosaic.config import PROJECT_ROOT


@pytest.mark.parametrize("data_root", [None, "", "public data"])
def test_local_api_reaches_development_login_check(tmp_path, data_root):
    cli = tmp_path / "codex"
    cli.write_text(
        '#!/bin/sh\n'
        'if [ "$1" = "--version" ]; then echo test; exit 0; fi\n'
        'if [ "$*" = "login status" ]; then : > "$CODEX_HOME/login-attempt"; fi\n'
        'exit 1\n'
    )
    cli.chmod(0o700)
    guide = (PROJECT_ROOT / "docs/operations/install.md").read_text().splitlines()
    launch = next(line for line in guide if line.startswith(".venv/bin/python -m uvicorn "))
    arguments = shlex.split(launch)[1:]
    assert "--no-access-log" in arguments
    arguments[arguments.index("--port") + 1] = "0"
    development = PROJECT_ROOT / "runtime/development"
    development.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=development) as checkout:
        # Read simple exports without running the guide's shell or real login commands.
        env = {"HOME": str(tmp_path), "PATH": str(tmp_path), "PWD": checkout}
        if data_root is not None:
            env["GRAMMOSAIC_RESEARCH_DATA_ROOT"] = str(tmp_path / data_root) if data_root else ""
        for line in guide:
            if line.startswith("export "):
                _, assignment = shlex.split(line)
                name, value = assignment.split("=", 1)
                default = re.fullmatch(r"\$\{(\w+):-(.+)\}", value)
                if default:
                    var, fallback = default.groups()
                    env[name] = env.get(var) or Template(fallback).substitute(env)
                else:
                    env[name] = Template(value).substitute(env)
        expected = tmp_path / (data_root or "grammosaic-assets/public")
        assert env["RESEARCH_DATA_ROOT"] == env["GRAMMOSAIC_RESEARCH_DATA_ROOT"] == str(expected)
        runtime = Path(env["GRAMMOSAIC_RUNTIME_ROOT"])
        assert runtime.is_relative_to(checkout)
        assert env["GRAMMOSAIC_DATABASE_URL_OVERRIDE"].endswith(f"{runtime}/state/accounts.sqlite3")
        assert any(line.startswith('CODEX_HOME="$GRAMMOSAIC_RUNTIME_ROOT/cli-state/development" ')
                   and line.endswith("codex login status") for line in guide)
        result = subprocess.run(
            [sys.executable, *arguments], cwd=PROJECT_ROOT, env=env,
            capture_output=True, text=True, timeout=90,
        )
        assert result.returncode != 0
        assert "Codex CLI 检查失败" in result.stderr, result.stderr
        assert (runtime / "cli-state/development/login-attempt").is_file()
