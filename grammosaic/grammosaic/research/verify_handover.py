"""在静止的本地副本中运行 python -I -S verify.py [--results 新运行目录]。"""

import sys

if __name__ == "__main__" and not (sys.flags.isolated and sys.flags.no_site):
    raise SystemExit("请使用 python -I -S verify.py，避免从包内导入模块。")

# ruff: noqa: E402
import argparse
import hashlib
import json
import re
import stat
from pathlib import Path

try:
    from ntpath import isreserved
except ImportError:  # Python 3.10–3.12
    from pathlib import PureWindowsPath

    def isreserved(part):
        return PureWindowsPath(part).is_reserved()


def _directory(path):
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError
    if stat.S_ISDIR(info.st_mode):
        return True
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError
    return False


def _digest(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _safe(name):
    return (
        isinstance(name, str)
        and not re.search(r'[:\\\x00-\x1f<>"|?*]', name)
        and all(
            part and not part.endswith((" ", ".")) and not isreserved(part)
            for part in name.split("/")
        )
    )


def _package(root):
    # 先从磁盘列出文件，只按实际找到的路径读取，不拼接 SHA256SUMS 中的路径。
    if not _directory(root):
        raise ValueError
    files = {}
    pending = [root]
    while pending:
        for path in pending.pop().iterdir():
            if _directory(path):
                pending.append(path)
            else:
                files[path.relative_to(root).as_posix()] = path
    expected = {}
    with files.pop("SHA256SUMS").open(encoding="utf-8") as sums:
        for line in sums:
            digest, name = line.removesuffix("\n").split("  ", 1)
            if not _safe(name) or name in expected or name not in files:
                raise ValueError
            expected[name] = digest
    if expected.keys() != files.keys() or not {"verify.py", "manifest.json"} <= files.keys():
        raise ValueError
    for name, path in files.items():
        if _digest(path)[0] != expected[name]:
            raise ValueError
    return json.loads(files["manifest.json"].read_text(encoding="utf-8"))["runs"]


def _validate(runs):
    if not isinstance(runs, list):
        raise ValueError
    steps = set()
    for run in runs:
        step, outputs = run["step"], run["outputs"]
        if not re.fullmatch(r"step-[0-9]{2,}", step) or step in steps:
            raise ValueError
        steps.add(step)
        if not isinstance(outputs, list) or not isinstance(run.get("missing", []), list):
            raise ValueError
        names = set()
        for item in outputs:
            name, size = item["name"], item["size"]
            if (
                not _safe(name)
                or name in names
                or not re.fullmatch("[0-9a-f]{64}", item["sha256"])
                or type(size) is not int
                or size < 0
            ):
                raise ValueError
            names.add(name)


def _matches(path, step, item):
    name = item["name"]
    parts = [step, "work"]
    if not name.startswith("project/"):
        parts.append("outputs")
    parts.extend(name.split("/"))
    # 检查每一层，再进入下一层，拒绝指向目录内外的链接。
    for part in parts[:-1]:
        path /= part
        if not _directory(path):
            raise ValueError
    path /= parts[-1]
    if _directory(path):
        raise ValueError
    return _digest(path) == (item["sha256"], item["size"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, help="原包之外的新运行目录")
    results = parser.parse_args().results
    root = Path(__file__).parent
    print("只核对文件字节。未运行研究程序，不能据此确认独立复算、方法或结论。")
    try:
        runs = _package(root)
        _validate(runs)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        print("交付包核对失败。请检查清单、文件增删、链接及 SHA-256。")
        return 1
    print("交付包文件与 SHA256SUMS 一致。")
    for run in runs:
        if missing := run.get("missing"):
            print(f"{run['step']} 交付时缺少 {len(missing)} 项依赖，详见 manifest.json。")
    if results is None:
        print("未提供 --results，未比较新产物。")
        return 0
    if not runs:
        print("没有计算步骤，无可比较的产物。")
        return 1
    try:
        if not _directory(results) or root.resolve().is_relative_to(results.resolve()):
            raise ValueError
        if results.resolve().is_relative_to(root.resolve()):
            raise ValueError
    except (OSError, ValueError):
        print("请提供与原包分开的新运行目录，不能使用链接。")
        return 1
    failed = False
    for run in runs:
        step = run["step"]
        if not run["outputs"]:
            print(f"{step} 未记录可比较的产物。")
            failed = True
        for number, item in enumerate(run["outputs"], 1):
            try:
                matches = _matches(results, step, item)
                status = "字节一致" if matches else "字节不一致"
            except FileNotFoundError:
                matches, status = False, "缺失"
            except (OSError, ValueError):
                matches, status = False, "无法读取或含链接"
            print(f"{step} 产物 {number} {status}。")
            failed |= not matches
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
