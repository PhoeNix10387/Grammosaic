"""Run one project test command with disposable storage and an isolated CLI home."""

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from xml.etree import ElementTree

from grammosaic.platform.directories import remove_directory

APP = Path(__file__).resolve().parents[2]
PROJECTS = {
    "app": APP,
    "frontend": APP / "frontend",
    **{name: APP.parent / f"research-{name}" for name in ("data", "literature", "methods")},
}


def _run(project, args, root):
    home = root / "runtime/cli-state/test"
    home.mkdir(parents=True)
    env = dict(
        os.environ,
        TMPDIR=str(root),
        PYTEST_DEBUG_TEMPROOT=str(root),
        GRAMMOSAIC_ENVIRONMENT="test",
        GRAMMOSAIC_RUNTIME_ROOT=str(root / "runtime"),
        GRAMMOSAIC_DATABASE_URL_OVERRIDE="",
        GRAMMOSAIC_SECRETS_FILE=os.devnull,
        GRAMMOSAIC_CLI_SCOPE="test",
        CODEX_HOME=str(home),
    )
    report = root / "results.xml"
    if project == "frontend":
        cmd = [
            "npm",
            "test",
            "--",
            "--reporter=default",
            "--reporter=junit",
            f"--outputFile.junit={report}",
            *args,
        ]
    else:
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            # Nested checkouts must not inherit the parent path in JUnit case IDs.
            # An explicit --rootdir in args still takes precedence.
            "--rootdir=.",
            *args,
            f"--basetemp={root / 'cases'}",
            "-o",
            f"cache_dir={root / 'cache'}",
            f"--junitxml={report}",
        ]
    child = subprocess.Popen(cmd, cwd=PROJECTS[project], env=env, start_new_session=True)
    try:
        status = child.wait()
    except BaseException:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            child.wait(timeout=5)
        raise
    finally:
        # Even a successful runner can exit with workers still writing to TMPDIR.
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
    if status:
        _record_failure(project, status, report)
    return status if status >= 0 else 128 - status


def _record_failure(project, status, report):
    """Save only test identifiers. Assertions, captured output and input files stay out."""
    failed = []
    with suppress(FileNotFoundError, ElementTree.ParseError):
        for case in ElementTree.parse(report).iter("testcase"):
            if case.find("failure") is not None or case.find("error") is not None:
                # Vitest titles interpolate example data. Pytest appends case ids.
                name = None if project == "frontend" else case.get("name", "").partition("[")[0]
                failed.append([case.get("classname", "").partition("[")[0], name])
    folder = APP / "runtime/development/test-failures"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=folder, prefix=f"{project}-", suffix=".json", delete=False
    ) as out:
        json.dump({"project": project, "exit": status, "failed": failed}, out, ensure_ascii=False)
    print(f"测试未通过，复核清单见 {out.name}", file=sys.stderr)


def _stop(signum, _frame):
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=PROJECTS)
    parser.add_argument("args", nargs=argparse.REMAINDER, help="pytest or Vitest arguments")
    options = parser.parse_args()
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, _stop)
    root = Path(tempfile.mkdtemp(prefix="gm-tests-"))
    try:
        return _run(options.project, options.args, root)
    finally:
        remove_directory(root)


if __name__ == "__main__":
    sys.exit(main())
