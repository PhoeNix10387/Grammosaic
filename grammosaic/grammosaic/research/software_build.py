"""Build packages offline, without a project, input mount or access to a study's outputs."""

import os
import re
import subprocess
import time
from email.parser import BytesHeaderParser
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from grammosaic.research.code_environment import FILE_LIMIT_BYTES, interpreters
from grammosaic.research.project_software import exact_release, version_satisfies
from grammosaic.research.software_sources import PreparationError


def _builder(root, language, *, check=False):
    from grammosaic.research.code import _runtime_mounts

    exe = interpreters()[language]
    return [
        *_runtime_mounts({language: exe}),
        "--ro-bind", str(root / "distributions"), "/packages",
        "--ro-bind" if check else "--bind", str(root / "library" / language), "/library",
        "--chdir", "/tmp", "--setenv", "HOME", "/tmp",
        "--setenv", "LANG", "C.UTF-8", "--setenv", "TZ", "UTC",
        "--setenv", "PATH", str(Path(exe).parent) + ":/usr/bin:/bin",
        "--setenv", "OPENBLAS_NUM_THREADS", "1",
        "--setenv", "R_LIBS_USER", "/library",
        "--", "/usr/bin/prlimit", f"--fsize={FILE_LIMIT_BYTES}", "--nofile=1024", "--",
    ]


def _run(root, language, command, label, active, *, check=False):
    from grammosaic.research.code import _kill

    active()
    args = [*_builder(root, language, check=check), *command]
    stage = "verify" if check else "build"
    started = time.monotonic()
    with (root / "build.log").open("ab+") as stream:
        start = stream.tell()
        process = subprocess.Popen(
            args, cwd="/", env={}, stdin=subprocess.DEVNULL, stdout=stream,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
        try:
            while True:
                try:
                    status = process.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    active()
                    if time.monotonic() - started > 600:
                        raise PreparationError(stage, f"{label} 在独立环境超时。") from None
        finally:
            _kill(process)
        if status:
            stream.seek(max(start, stream.seek(0, os.SEEK_END) - 1200))
            excerpt = stream.read(1200).decode(errors="replace").strip()
            what = "加载检查" if check else "离线安装"
            raise PreparationError(stage, f"{label} {what}失败。日志末尾\n{excerpt}")


def _check_tree(library):
    size = 0
    for path in library.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise PreparationError("verify", "软件目录包含链接或特殊文件，未引入项目。")
        if path.is_file():
            size += path.stat().st_size
            if size > 2 * 1024**3:
                raise PreparationError("verify", "软件目录展开后过大。")


def _metadata(path):
    if not path.is_file() or path.stat().st_size > 8 * 1024**2:
        raise PreparationError("verify", "无法核实安装后的软件元数据。")
    with path.open("rb") as stream:
        return BytesHeaderParser().parse(stream)


def _verify(library, fetched, packages):
    """Read text metadata only. Never import an acquired library in the host interpreter."""
    _check_tree(library)
    distributions = {}
    for path in (library / "python").glob("*.dist-info/METADATA"):
        meta = _metadata(path)
        distributions[canonicalize_name(meta.get("Name", ""))] = meta
    for source in fetched:
        name, language = source.name, source.language
        if language == "python":
            meta = distributions.get(name)
            if meta is None:
                raise PreparationError("verify", f"{name} 未找到安装记录。")
        else:
            meta = _metadata(library / "r" / name / "DESCRIPTION")
            if meta.get("Package") != name:
                raise PreparationError("verify", f"{name} 安装后包名不符。")
        actual = meta.get("Version")
        if not exact_release(source, actual):
            raise PreparationError("verify", f"{name} 安装后版本不符。")
        packages[language][name] = actual
    for name, meta in distributions.items():
        for text in meta.get_all("Requires-Dist", []):
            req = Requirement(text)
            if req.marker and not req.marker.evaluate({"extra": ""}):
                continue
            actual = packages["python"].get(canonicalize_name(req.name))
            if req.url or not version_satisfies("python", actual, str(req.specifier)):
                raise PreparationError(
                    "verify", f"{name} 还依赖 {req.name}{req.specifier}。"
                    "请核对依赖来源和版本，同次提供需要的软件。"
                )


def build(root, fetched, packages, active):
    library = root / "library"
    for language in {item.language for item in fetched}:
        (library / language).mkdir(parents=True)
    wheels = [p for p in fetched if p.language == "python"]
    if wheels:
        _run(root, "python", [
            interpreters()["python"], "-I", "-m", "pip", "--isolated",
            "--disable-pip-version-check", "install", "--no-index", "--no-deps",
            "--no-cache-dir", "--no-compile", "--only-binary=:all:", "--target", "/library",
            *["/packages/" + Path(w.url).name for w in wheels],
        ], ", ".join(w.name for w in wheels), active)
    for package in fetched:
        if package.language == "r":
            _run(root, "r", [
                "R", "CMD", "INSTALL", "--no-multiarch", "--no-html", "--library=/library",
                "/packages/" + Path(package.url).name,
            ], package.name, active)
    try:
        _verify(library, fetched, packages)
    except (ValueError, OSError, TypeError) as exc:
        raise PreparationError("verify", "安装记录不完整，无法确认软件或其依赖。") from exc
    # An R dependency may change later in the same build. Load against the
    # final library in a fresh process with no access to project inputs.
    if r_names := [p.name for p in fetched if p.language == "r"]:
        _run(root, "r", [
            interpreters()["r"], "--vanilla", "-e",
            'for (p in commandArgs(TRUE)) {'
            'ns <- loadNamespace(p); '
            'stopifnot(getNamespaceInfo(ns, "path") == file.path("/library", p))}',
            *r_names,
        ], ", ".join(r_names), active, check=True)


def check_python_entry(argv):
    """Do not silently use the base version when the entry disables the overlay."""
    if re.fullmatch(r"python[0-9.]*", Path(argv[0]).name):
        for argument in argv[1:]:
            if not argument.startswith("-") or argument in {"--", "-c", "-m"}:
                break
            if re.fullmatch("-[a-zA-Z]*[IE][a-zA-Z]*", argument):
                raise PreparationError(
                    "verify", "Python 的 -I 或 -E 会忽略项目软件目录，请先核对启动选项。"
                )


def mount(args, root):
    """Only installed files, read-only. Do not expose downloads, build logs or host paths."""
    args = args.copy()
    directory = root / "library"
    additions = ["--ro-bind", str(directory), "/software"]
    if (directory / "python").is_dir():
        index = args.index("PYTHONPATH") + 1
        args[index] = "/software/python:" + args[index]
        index = args.index("PATH") + 1
        args[index] += ":/software/python/bin"
    if (directory / "r").is_dir():
        additions += ["--setenv", "R_LIBS_USER", "/software/r"]
    index = args.index("--")
    return args[:index] + additions + args[index:]
