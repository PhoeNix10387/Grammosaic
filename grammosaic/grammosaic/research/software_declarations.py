"""Static hints from the selected project files. Nothing here executes or installs code."""

import io
import json
import re
import sys
import tokenize
import tomllib
from bisect import bisect_left
from pathlib import PurePosixPath

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

# Bound the work on untrusted source. Report incomplete scans instead of treating
# a skipped file as evidence that the program has no dependencies.
_MAX_CHARS = 2**20
_MAX_ROWS = 2048
_UNSUPPORTED = {"environment.yml", "environment.yaml", "poetry.lock", "uv.lock", "pipfile.lock"}
_R_NAME = r"[a-zA-Z](?:[a-zA-Z0-9.]{0,126}[a-zA-Z0-9])?"
_R_VERSION = r"[0-9]+(?:[.-][0-9]+)*"


def _format(path):
    name = PurePosixPath(path).name.lower()
    if name in {"pyproject.toml", "description", "renv.lock", ".python-version"}:
        return name
    if name in _UNSUPPORTED:
        return "unsupported"
    if re.fullmatch(r"requirements(?:[-_.][\w.-]+)?\.(txt|in)", name):
        return "requirements"
    return PurePosixPath(name).suffix if name.endswith((".py", ".r")) else ""


def is_source(path: str) -> bool:
    return bool(_format(path))


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


class _Scan:
    def __init__(self):
        self.requirements = {}
        self.issues = []
        self.python_items = 0

    def issue(self, message, line=None):
        self.issues.append({"path": self.path, "line": line, "message": message})
        if len(self.issues) >= _MAX_ROWS:
            raise OverflowError

    def add(self, language, name, constraint="", line=None, kind="declaration"):
        if len(name) > 128 or len(constraint) > 256:
            self.issue("包名或版本约束过长，请核对原件。", line)
            return
        identity = (self.path, kind, language, name, constraint)
        self.requirements.setdefault(
            identity,
            {
                "path": self.path,
                "line": line,
                "kind": kind,
                "language": language,
                "name": name,
                "constraint": constraint,
            },
        )
        if len(self.requirements) >= _MAX_ROWS:
            raise OverflowError

    def python_requirement(self, value, line=None, overrides=()):
        # Bound parsing work even when repeated identical entries deduplicate.
        self.python_items += 1
        if self.python_items > _MAX_ROWS * 4:
            raise OverflowError
        try:
            if not isinstance(value, str) or len(value) > 1024:
                raise ValueError
            requirement = Requirement(value)
            if (
                requirement.url
                or requirement.marker
                or "===" in str(requirement.specifier)
                or canonicalize_name(requirement.name) in overrides
            ):
                raise ValueError
        except (ValueError, RecursionError):
            self.issue("来源、条件或约束需要单独核对，未当作普通 Python 依赖。", line)
            return
        if requirement.extras:
            self.issue("只列出基础包，需另查额外功能所需的软件。", line)
        self.add("python", requirement.name, str(requirement.specifier), line)

    def pyproject(self, text):
        obj = tomllib.loads(text)
        project = obj.get("project")
        if not isinstance(project, dict):
            self.issue("未找到标准 project 声明，请核对实际使用的软件。")
            return
        if version := project.get("requires-python"):
            if not isinstance(version, str) or len(version) > 256 or "===" in version:
                raise ValueError
            self.add("python", "python", str(SpecifierSet(version)), kind="runtime")
        if "dependencies" in (project.get("dynamic") or []):
            self.issue("依赖由程序动态生成，需另行核对。")
        deps = project.get("dependencies", [])
        if not isinstance(deps, list):
            raise ValueError
        tools = obj.get("tool", {})
        uv = tools.get("uv", {}) if isinstance(tools, dict) else {}
        sources = uv.get("sources", {}) if isinstance(uv, dict) else {}
        if not isinstance(sources, dict):
            raise ValueError
        overrides = {canonicalize_name(name) for name in sources}
        for item in deps:
            self.python_requirement(item, overrides=overrides)

    def renv(self, text):
        lock = json.loads(text, object_pairs_hook=_unique_object)
        if not isinstance(lock, dict) or not isinstance(lock.get("Packages"), dict):
            raise ValueError
        if "R" in lock:
            version = lock["R"]["Version"]
            if not isinstance(version, str) or not re.fullmatch(_R_VERSION, version):
                raise ValueError
            self.add("r", "R", "==" + version, kind="runtime")
        for name, info in lock["Packages"].items():
            if (
                not isinstance(info, dict)
                or not re.fullmatch(_R_NAME, name)
                or info.get("Package", name) != name
                or not isinstance(info.get("Version"), str)
                or not re.fullmatch(_R_VERSION, info["Version"])
            ):
                self.issue("renv 包条目不完整或名称与版本无效，请核对锁文件。")
            elif (
                info.get("Source", "Repository") not in ("Repository", "CRAN")
                or info.get("Repository", "CRAN") != "CRAN"
                or any(key.startswith("Remote") or key == "Path" for key in info)
            ):
                self.issue(f"{name} 需要核实原始来源，不能按同名 CRAN 包处理。")
            else:
                self.add("r", name, "==" + info["Version"])

    def description(self, text):
        if re.search(r"(?mi)^(Remotes|Additional_repositories):", text):
            self.issue("DESCRIPTION 指定了其他软件源，需先核对每一项的出处。")
            return
        # DCF continuation lines start with a space or a tab.
        field = re.compile(r"^(Depends|Imports|LinkingTo):([^\n]*(?:\n[ \t][^\n]*)*)", re.M)
        breaks = [m.start() for m in re.finditer("\n", text)]
        for match in field.finditer(text):
            offset = match.start(2)
            for item in match[2].split(","):
                line = bisect_left(breaks, offset + len(item) - len(item.lstrip())) + 1
                offset += len(item) + 1
                entry = re.fullmatch(
                    rf"({_R_NAME})(?:\s*\(\s*(>=|<=|==|<|>)\s*({_R_VERSION})\s*\))?",
                    item.strip(),
                )
                if not entry:
                    self.issue("无法确定此处的 R 包名或版本要求。", line)
                else:
                    self.add(
                        "r",
                        entry[1],
                        (entry[2] or "") + (entry[3] or ""),
                        line,
                        "runtime" if entry[1] == "R" else "declaration",
                    )

    def read(self, text, sources):
        match _format(self.path):
            case "requirements":
                for i, raw in enumerate(text.splitlines(), 1):
                    item = re.split(r"(?<=\s)#", raw.strip(), maxsplit=1)[0].strip()
                    if item and not item.startswith("#"):
                        self.python_requirement(item, i)
            case ".python-version":
                value = text.strip()
                if not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", value, re.ASCII):
                    raise ValueError
                pin = value if value.count(".") == 2 else value + ".*"
                self.add("python", "python", "==" + pin, 1, "runtime")
            case "pyproject.toml":
                self.pyproject(text)
            case "renv.lock":
                self.renv(text)
            case "description":
                self.description(text)
            case ".py":
                folder = PurePosixPath(self.path).parent
                for name, line in _python_imports(text):
                    if name in sys.stdlib_module_names:
                        continue
                    if any(
                        str(folder / path) in sources
                        for path in (name + ".py", name + "/__init__.py")
                    ):
                        continue
                    self.add("python", name, line=line, kind="import")
            case ".r":
                for name, line in _r_imports(text):
                    if name is None:
                        self.issue("此处涉及软件安装或动态加载，请单独核实包名及来源。", line)
                    else:
                        self.add("r", name, line=line, kind="import")
            case "unsupported":
                self.issue("此环境文件需另行核对，未按普通包清单读取。")


def _python_imports(text):
    # Tokenize instead of compiling arbitrary expressions. A module name is a
    # lead for discovery, never an instruction to fetch a same-named package.
    state = None
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        typ, word = token.type, token.string
        if typ == tokenize.NEWLINE or word in (";", ":"):
            state = None
        elif typ == tokenize.NAME and word == "from":
            state = "from"
        elif typ == tokenize.NAME and word == "import":
            if isinstance(state, tuple):
                yield state
                state = None
            elif state == "relative":
                state = None
            else:
                state = "import"
        elif state == "from":
            state = (word, token.start[0]) if typ == tokenize.NAME else "relative"
        elif state == "import" and typ == tokenize.NAME:
            yield word, token.start[0]
            state = "alias"
        elif state == "alias" and word == ",":
            state = "import"


# Hide comments and strings containing example code. Preserve a quoted literal
# package name and match offsets for navigation back to the original source.
_R_LITERAL = re.compile(r"""\#[^\n]*|"(?:[^"\\]++|\\.)*"|'(?:[^'\\]++|\\.)*'|`[^`]*`|["'`]""", re.S)
_R_USE = re.compile(
    rf"""(?<![\w.$])(?:
        (?P<namespace>{_R_NAME}):: |
        (?P<call>library|require|requireNamespace|loadNamespace)\s*\(\s*(?:package\s*=\s*)?
           (?:(?P<quote>["']?)(?P<name>{_R_NAME})(?P=quote)\s*(?=[,)])|(?=[^)\s])) |
        (?P<batch>p_load|shelf)\s*\( |
        (?:install\.packages|(?<=::)install(?:_[a-z_]+)?)\s*\(
    )""",
    re.X,
)


def _r_batch(code, start, breaks):
    # pacman / librarian accept bare or quoted names. A call containing an
    # expression, a repository or a dynamic vector needs individual inspection.
    args = re.compile(r"[^()]*\)").match(code, start)
    if not args:
        yield None, bisect_left(breaks, start) + 1
        return
    for item in args[0][:-1].split(","):
        line = bisect_left(breaks, start + len(item) - len(item.lstrip())) + 1
        start += len(item) + 1
        name = re.fullmatch(rf"""(["']?)({_R_NAME})\1""", item.strip())
        yield name[2] if name else None, line


def _r_imports(text):
    def mask(match):
        s = match[0]
        if len(s) == 1 and s != "#":
            raise ValueError
        if s.startswith(("'", '"')) and re.fullmatch(_R_NAME, s[1:-1]):
            return s
        return (" " if s.startswith("#") else "?") + " " * (len(s) - 1)

    breaks = [m.start() for m in re.finditer("\n", text)]
    code = _R_LITERAL.sub(mask, text)
    for match in _R_USE.finditer(code):
        if match["batch"]:
            yield from _r_batch(code, match.end(), breaks)
            continue
        name = match["namespace"] or match["name"]
        if (
            match["call"]
            and not match["quote"]
            and (
                match["call"].endswith("Namespace")
                or re.match(r"[^)]*\bcharacter\.only\s*=", code[match.end() : match.end() + 1024])
            )
        ):
            name = None
        yield name, bisect_left(breaks, match.start()) + 1


def inspect_sources(sources: dict[str, str]) -> dict:
    """Return bounded, file-specific evidence. An import is not a distribution or usage."""
    scan = _Scan()
    total = 0
    for path in sorted(sources, key=lambda p: (_format(p) in {".py", ".r"}, p)):
        scan.path = path
        if not is_source(path):
            continue
        text = sources[path]
        try:
            if len(text) > _MAX_CHARS or total + len(text) > 8 * _MAX_CHARS:
                scan.issue("源文件或本次检查的总量过大，未检查此文件。")
                continue
            total += len(text)
            try:
                if "\x00" in text:
                    raise ValueError
                scan.read(text.removeprefix("\ufeff"), sources)
            except (
                KeyError,
                ValueError,
                TypeError,
                SyntaxError,
                RecursionError,
                tokenize.TokenError,
            ):
                scan.issue("文件格式不完整或过于复杂，需核对原件。")
        except OverflowError:
            scan.issues.append({"path": path, "line": None, "message": "内容过多，检查未完成。"})
            break
    return {"requirements": list(scan.requirements.values()), "issues": scan.issues}
