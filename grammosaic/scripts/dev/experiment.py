"""Run a local experiment or recheck its evidence in a fresh working directory."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path

APP = Path(__file__).resolve().parents[2]


def _check_entries(directory, names):
    for name in names:
        entry = Path(directory) / name
        if entry.is_symlink() or name == "scratch" or not (entry.is_dir() or entry.is_file()):
            raise SystemExit(f"复核副本只接受独立文件和目录，请检查 {entry}")
    return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "check"))
    parser.add_argument("task", type=Path)
    parser.add_argument("name")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    task = args.task.resolve()
    if task.parent != APP / "runtime/development" or not task.is_dir():
        parser.error("请指定本项目的开发任务目录")
    if not args.command or not args.name or args.name.startswith(".") or "/" in args.name:
        parser.error("请指定单层实验名和执行命令")

    os.umask(0o077)
    evidence = task / "experiments" / args.name
    scratch = task / "scratch/experiments" / args.name
    for path in (evidence, scratch):
        if path.is_symlink() or path.resolve() != path:
            parser.error(f"实验目录不能使用链接 {path}")
    if args.action == "run":
        if evidence.exists():
            parser.error(f"已有实验 {evidence}，请另取名称")
        evidence.mkdir(parents=True)
    elif not evidence.is_dir():
        parser.error(f"没有可复核的依据 {evidence}")
    scratch.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"{args.action}-", dir=scratch))
    if args.action == "check":
        evidence = shutil.copytree(evidence, work / "evidence", ignore=_check_entries)

    home = work / "runtime/cli-state/test"
    home.mkdir(parents=True)
    os.environ.pop("GRAMMOSAIC_DATABASE_URL_OVERRIDE", None)
    os.environ.update(
        GRAMMOSAIC_EVIDENCE_DIR=str(evidence),
        GRAMMOSAIC_RUNTIME_ROOT=str(work / "runtime"),
        GRAMMOSAIC_ENVIRONMENT="test",
        GRAMMOSAIC_CLI_SCOPE="test",
        GRAMMOSAIC_SECRETS_FILE=os.devnull,
        CODEX_HOME=str(home),
        PWD=str(work),
        TMPDIR=str(work),
        PYTEST_DEBUG_TEMPROOT=str(work),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join(filter(None, (str(APP), os.environ.get("PYTHONPATH")))),
    )
    os.chdir(work)
    os.execvp(args.command[0], args.command)


if __name__ == "__main__":
    main()
