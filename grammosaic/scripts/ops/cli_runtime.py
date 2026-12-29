"""Check the Codex environment used by a workbench or a validation run."""

import os
import pwd
import shutil
import subprocess

from grammosaic.platform.codex_cli import MODEL, REASONING_EFFORT, cli_environment


def cli_runtime_info(*, codex_home=None, check_login=False):
    executable = shutil.which("codex")
    if not executable:
        raise RuntimeError("找不到 Codex CLI。请检查运行工作台的系统账户的 PATH。")
    env = cli_environment(codex_home)
    home = env["CODEX_HOME"]
    try:
        version = subprocess.run(
            [executable, "--version"],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        ).stdout.strip()
        if check_login:
            subprocess.run(
                [executable, "login", "status"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
                check=True,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            f"Codex CLI 检查失败。请使用状态目录 {home} 检查 CLI 版本和登录状态。"
        ) from exc
    return {
        "model": MODEL,
        "reasoning_effort": REASONING_EFFORT,
        "executable": executable,
        "cli_version": version,
        "service_user": pwd.getpwuid(os.geteuid()).pw_name,
        "codex_home": str(home),
    }
