"""Portable, opt-in edition. Never traverse the run directory or export a chat."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from grammosaic.errors import InvalidInputError
from grammosaic.research.knowledge import assets, personal, tables
from grammosaic.research.knowledge.models import ExportEdition

_SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|"
    rb"(?:sk-(?:proj-)?|gh[pousr]_)[A-Za-z0-9_-]{24,}|(?:^|\s)Bearer [A-Za-z0-9_.~-]{24,}",
    re.I,
)


def _guard(name, data, private_paths):
    # All files originate in a finite selection, never a filesystem walk.
    relative = PurePosixPath(name)
    if (
        relative.is_absolute()
        or str(relative) != name
        or ".." in relative.parts
        or re.search(r"[:\\\x00-\x1f]", name)
    ):
        raise InvalidInputError("所选文件名不能安全地用于导出。")
    if _SECRET.search(data) or any(prefix in data for prefix in private_paths):
        raise InvalidInputError(
            "所选内容含本机路径或疑似凭据。请去除敏感内容后另存新版本，或取消相应文件。"
        )


def _reproduction(table):
    if not table:
        return None
    recipe = table.get("recipe")
    if not recipe:
        return dict(status="table_only", note="可按键核查或重算表中统计量。未附生成原表的脚本。")
    missing = []
    if not recipe["scripts_available"]:
        missing.append("program")
    if recipe["parameters_required"] and not recipe["parameters_available"]:
        missing.append("parameters.json")
    missing.extend("input/" + f["name"] for f in recipe["inputs"] if not f["available"])
    return dict(
        status="incomplete" if missing else "check_setup" if recipe["notes"] else "inputs_included",
        missing=missing,
        entry="program/" + recipe["entry"],
        output="outputs/" + recipe["output"],
        setup=recipe["notes"],
        note="所列条件来自本次执行。携带材料不表示已在另一环境复算。",
    )


def _instructions(data):
    lines = [
        "Grammosaic 研究资料",
        f"《{data['title']}》 第 {data['revision']} 版",
        "edition.json 记录本版的出处、适用范围及所选内容。SHA256SUMS 用于核对包内文件。",
        "数据权限按来源分别记录。未注明的授权须自行核实。",
    ]
    if data.get("table"):
        lines.extend(
            [
                "",
                "table.csv 使用 UTF-8 编码，按字段名称读取，保留前导零和未知值。",
                "记录键、列定义、条件、例外与无法判断的值见 table。行索引从零开始，不计表头。",
                "空串只在该列的 labels 中有名称且未列入 unknown 时作为类别。纯空白字符为未定。",
                "同一行可能使用多条来源记录。links.json 如有列出，位置对应于原输入的顺序。",
            ]
        )
    if rec := data.get("reproduction"):
        lines.append(rec["note"])
        if "entry" in rec:
            if rec["missing"]:
                lines.append(
                    "本包缺少 " + "、".join(rec["missing"]) + "。补齐并核对版本后才能尝试复算。"
                )
            lines.extend(
                [
                    "核对代码和来源后，在独立环境中使用相同语言和依赖。勿直接运行不明脚本。",
                    "将 program 下的文件按原相对位置放入工作目录。将 input 下的文件放入 files "
                    "目录。",
                    "准备可写的 outputs 目录。将 parameters.json 的 inputs 写入 input.json，"
                    "无内联输入时写入 {}。",
                    "如脚本读取 files.json，按 table.recipe.inputs 的顺序准备文件描述，"
                    "不含原账户标识。",
                    f"从 {rec['entry']} 对应的脚本开始，检查 {rec['output']}。",
                    "先按原输出摘要核对完整产物，再按 table.fields 的列顺序投影，逐键比较 "
                    "table.csv。",
                    *rec["setup"],
                ]
            )
    return ("\n".join(lines) + "\n").encode()


def bundle(service, owner, study, selection: ExportEdition):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        row = tables.accessible(session, owner, study, selection.id)
        if row.payload.get("retention") == "locations" and selection.include != "locations":
            raise InvalidInputError("此版只保留了出处，可仅导出位置和书目信息。")
        kind, title, data = personal._project(session, row, selection.include)
        table, files = assets.selected_files(session, row, selection, service)
        data.update(
            kind=kind,
            title=title,
            revision=row.revision,
            created_at=row.created_at,
            edition=assets.digest(row.id.encode()),
            schema="grammosaic-knowledge/1",
        )
    if table:
        data["table"] = table
        data["reproduction"] = _reproduction(table)
    data["attribution"] = selection.attribution
    data["terms"] = selection.terms
    data["sources_without_rights"] = [
        i for i, source in enumerate(data["sources"]) if not source.get("rights")
    ]
    data["files"] = {
        name: dict(bytes=len(content), sha256=assets.digest(content))
        for name, content in files.items()
    }
    files["edition.json"] = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode()
    files["README.txt"] = _instructions(data)
    return archive(service, files)


def _check_tree(files, directories, private_paths):
    """Include implied parents when checking for clashes on case-insensitive systems."""
    paths = {}
    for name in [*directories, *files]:
        _guard(name, name.encode(), private_paths)
        path = PurePosixPath(name)
        if not path.parts or (name in files and name in directories):
            raise InvalidInputError("导出文件与目录路径冲突。")
        for part in (path, *path.parents[:-1]):
            key = str(part).casefold()
            entry = (part, part != path or name in directories)
            if (
                paths.setdefault(key, entry) != entry
                or PureWindowsPath(part.name).is_reserved()
                or part.name.endswith((" ", "."))
                or re.search(r'[<>"|?*]', part.name)
            ):
                raise InvalidInputError("导出目录中有重名或不安全的路径。")


def private_prefixes(service):
    return [
        str(p).encode() + b"/"
        for p in (Path.home(), service.config.runtime_root, Path.cwd())
        if len(str(p)) > 1
    ]


def archive(service, files, *, directories=()):
    """Seal a finite, explicitly selected set of files without local paths or credentials."""
    files["SHA256SUMS"] = "".join(
        f"{assets.digest(files[name])}  {name}\n" for name in sorted(files)
    ).encode()
    private_paths = private_prefixes(service)
    buf = io.BytesIO()
    with ZipFile(buf, mode="w") as output:
        if directories:
            _check_tree(files, directories, private_paths)
            for name in sorted(directories):
                output.writestr(ZipInfo(name + "/"), b"")
        for name, payload in sorted(files.items()):
            _guard(name, payload, private_paths)
            output.writestr(ZipInfo(name), payload, compress_type=ZIP_DEFLATED)
    return buf.getvalue()
