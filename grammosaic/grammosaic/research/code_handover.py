"""Private, on-demand copy of one sealed invocation. Never scan the writable work tree."""

import json
from dataclasses import dataclass
from types import SimpleNamespace

from grammosaic.errors import ConflictError, GrammosaicError, InvalidInputError
from grammosaic.research import archives, code, code_environment, project_execution, projects
from grammosaic.research.code_workspace import script_path
from grammosaic.research.knowledge import assets, sources
from grammosaic.research.knowledge.export import archive


def _restriction(info):
    if info.get("borrowed"):
        return "临时借阅，请重新取得同一版本。"
    if info.get("image_dependencies"):
        return "图文原件或相关数据，请重新取得并授权。"


def _origins(info):
    ids = {info.get("run_id"), (info.get("via_result") or {}).get("run_id")}
    ids.update(info.get("source_runs") or ())
    ids.update(
        target["id"] for target in info.get("locations") or ()
        if target.get("kind") in {"code", "input"}
    )
    return ids - {None}


class Access:
    """Follow borrowed inputs through interrupted runs and selections, without reading bytes."""

    def __init__(self, service, owner, research_id):
        self.ctx = service, owner, research_id
        self.parents = {}

    def _read(self, identity):
        if identity not in self.parents:
            fields = {
                "run_id": "run_id", "via_result": "via_result", "source_runs": "source_runs",
                "borrowed": "borrowed", "image_dependencies": "image_dependencies",
            }
            try:
                data = code.read_run_fields(
                    *self.ctx, identity, array_fields={
                        "resolved_files": {
                            **{k: "provenance." + v for k, v in fields.items()}, "kind": "kind",
                        },
                        "source_refs": {**fields, "locations": "locations", "tool": "tool"},
                    },
                )
            except GrammosaicError:
                return None
            parents = set()
            for info in (*data["resolved_files"], *data["source_refs"]):
                if self._unavailable(info):
                    self.parents[identity] = None
                    break
                parents.update(_origins(info))
            else:
                self.parents[identity] = parents
        return self.parents[identity]

    @staticmethod
    def _unavailable(info):
        # A transparent reader is not an origin. Its citation may name only
        # one of several inputs, even when that particular run is accessible.
        tool = info.get("tool") or ""
        return (
            _restriction(info)
            or (info.get("kind") == "chart_members" and not info.get("source_runs"))
            or tool == "evidence.result"
            or (tool.startswith("code.") and not _origins(info))
        )

    def restriction(self, info):
        message = "上游有受限或无法核实的输入，请另行取得。"
        if self._unavailable(info):
            return _restriction(info) or message
        seen, pending = set(), _origins(info)
        while pending:
            identity = pending.pop()
            seen.add(identity)
            parents = self._read(identity)
            if parents is None:
                return message
            pending.update(parents - seen)


def _project(service, owner, research_id, invocation, directories, add, check_size):
    command = project_execution.ProjectCommand.model_validate(invocation["project"])
    run = SimpleNamespace(research_id=research_id, project=command)
    members, originals = project_execution._selected(service, owner, run)
    if invocation["project_members"] != {k: v["sha256"] for k, v in members.items()}:
        raise ConflictError("项目成员与运行时不一致。")
    directories.add("work/project")
    for name, item in members.items():
        path = "work/project/" + name
        if item["kind"] == "directory":
            directories.add(path)
            continue
        check_size(item["size"])
        data = projects._bytes(service, research_id, item)
        if not project_execution._permitted(data, name, originals.get(item["file_id"])):
            raise ConflictError("项目含无法核实用途的文件，无法打包。")
        add(path, data)
    cwd = "/work/project" + ("" if command.cwd == "." else "/" + command.cwd)
    return dict(cwd=cwd, argv=command.argv)


@dataclass
class FrozenRun:
    manifest: dict
    files: dict[str, bytes]
    directories: set[str]
    mounts: list[dict]
    restricted: set[str]


def collect(service, owner, research_id, run_id, *, capacity=None, access=None):
    """Read only sealed bytes. The private and transferable packages have distinct policies."""
    capacity = archives.MAX_EXPANDED if capacity is None else min(capacity, archives.MAX_EXPANDED)
    ctx = service, owner, research_id, run_id
    access = access or Access(*ctx[:3])
    row = code.read_run_fields(
        *ctx, "status", "started_at", "timing", "recovery_state", "environment", "source_refs",
        array_fields={
            "artifacts": {k: k for k in ("origin", "name", "media_type", "size", "sha256")}
        },
    )
    if (
        row["status"] in {"queued", "running"}
        or not code_environment.process_observed(row)
        or not (row["environment"] or {}).get("runtime_sha256")
    ):
        raise InvalidInputError("请选择已结束且有执行环境记录的运行。")
    root = code._root(service, research_id, run_id)
    record = code_environment.describe(*ctx)
    invocation = record["invocation"]
    if sources.fingerprint(row["source_refs"]) != invocation["references_sha256"]:
        raise ConflictError("输入来源与运行时不一致。")

    files = {}
    directories = {"work/outputs", "work/files"}
    missing = []
    size = 0

    def check_size(length):
        if size + length > capacity:
            raise InvalidInputError("复算包内容超过大小上限，请分项取回。")

    def add(name, data):
        nonlocal size
        check_size(len(data))
        size += len(data)
        files[name] = data

    def frozen(name, expected):
        path = code._safe_file(root, name)
        check_size(path.stat().st_size)
        with path.open("rb") as stream:
            data = stream.read(capacity - size + 1)
        if assets.digest(data) != expected:
            raise ConflictError("冻结文件与运行时不一致。")
        return data

    add("work/script", frozen("script", invocation["entry_sha256"]))
    if "project" in invocation:
        command = _project(service, owner, research_id, invocation, directories, add, check_size)
    else:
        entry = "/work/script"
        if invocation["entry"]:
            code_environment.verify_script_paths(invocation)
            for name, expected in invocation["scripts"].items():
                path = "scripts/" + script_path(name)
                add("work/" + path, frozen(path, expected))
            entry = "/work/scripts/" + script_path(invocation["entry"])
        python = record["runtime"]["language"] == "python"
        # Match the isolated interpreter and argv seen by runpy in code._sandbox,
        # without transferring the host's internal package paths.
        bootstrap = (
            "import sys,runpy; path=sys.argv.pop(); "
            + ("sys.path.insert(0,'/work/scripts'); " if invocation["entry"] else "")
            + "runpy.run_path(path,run_name='__main__')"
        )
        argv = (
            ["python", "-I", "-u", "-c", bootstrap, entry]
            if python else ["Rscript", "--vanilla", entry]
        )
        command = dict(cwd="/work", argv=argv)
    if invocation.get("cases") or invocation["assessment"]:
        command.pop("argv")
        command["entry"] = entry
        reason = (
            "遮盖评估依赖原研究的隔离规则和行顺序，请在原研究中复算。"
            if invocation["assessment"] else "需使用同版 Grammosaic 的分组运行程序。"
        )
        missing.append(dict(path="worker", reason=reason))
    if invocation.get("cases"):
        directories.add("work/case-status")
        add("work/cases.json", frozen("cases.json", code_environment.case_fingerprint(invocation)))

    values = frozen("input.json", invocation["input_json_sha256"])
    blocked = {r["name"]: reason for r in row["source_refs"] if (reason := access.restriction(r))}
    if blocked:
        inputs = json.loads(values)
        for key, reason in blocked.items():
            inputs.pop(key, None)
            missing.append(dict(path="work/input.json", key=key, reason=reason))
        values = assets.to_bytes(inputs)
    add("work/input.json", values)

    mounts = json.loads(frozen("files.json", invocation["file_manifest_sha256"]))
    if {f["name"]: f["sha256"] for f in mounts} != invocation["files"]:
        raise ConflictError("文件清单与运行时不一致。")
    descriptions = []
    restricted = set()
    for item in mounts:
        path = "files/" + item["name"]
        if reason := access.restriction({**item["provenance"], "kind": item["kind"]}):
            missing.append(dict(path="work/" + path, reason=reason))
            restricted.add(item["sha256"])
        else:
            add("work/" + path, frozen(path, item["sha256"]))
        # Omit provenance, private identifiers, previews and generated reader examples.
        descriptions.append(
            {k: item[k] for k in ("name", "path", "kind", "format", "rows", "size", "sha256")}
        )
    add("work/files.json", assets.to_bytes(descriptions))
    outputs = [
        {k: item[k] for k in ("name", "media_type", "size", "sha256")}
        for item in row["artifacts"]
        if item.get("origin", "execution") == "execution"
    ]
    manifest = dict(
        schema="grammosaic-run/1",
        run_id=run_id,
        status=row["status"],
        started_at=row["started_at"],
        timeout_seconds=record["timeout_seconds"],
        runtime_sha256=record["environment"]["runtime_sha256"],
        invocation_sha256=record["environment"]["invocation_sha256"],
        runtime=record["runtime"],
        invocation=invocation,
        command=command,
        stated_randomness=(record["science_choices"] or {}).get("randomness"),
        workspace_snapshot=record["workspace_snapshot"],
        missing=missing,
        outputs=outputs,
    )
    restricted.update(invocation["values"][k] for k in blocked if k in invocation["values"])
    return FrozenRun(manifest, files, directories, mounts, restricted)


def bundle(service, owner, research_id, run_id) -> bytes:
    try:
        sealed = collect(service, owner, research_id, run_id)
        sealed.files["manifest.json"] = json.dumps(
            sealed.manifest, ensure_ascii=False, indent=2, allow_nan=False
        ).encode()
        sealed.files["README.txt"] = _README.encode()
        if sum(map(len, sealed.files.values())) > archives.MAX_EXPANDED:
            raise InvalidInputError("复算包内容超过大小上限，请分项取回。")
        return archive(service, sealed.files, directories=sealed.directories)
    except (OSError, ValueError) as exc:
        raise ConflictError("无法核实本次运行的冻结记录。") from exc


_README = """Grammosaic 单次运行私人复算包
仅供本人复核。内容可能含敏感数据或第三方代码，请先核对权限和 SHA256SUMS，审查代码。
manifest.json 记录原运行状态、输入版本、环境及输出摘要。按 missing 逐项补齐缺口，
对照 invocation.files 和 values 核对版本。files.json 仅保留基本字段，依赖原来源、
预览等字段的脚本需在原研究中复算。包内没有原日志、原输出、解释器或依赖安装包。
按 runtime 和项目软件要求准备独立、断网的环境。将解压后的 work 副本挂载为 /work，
允许写入工作目录和项目副本，保持脚本、挂载输入和清单只读。按 command.cwd 切换目录，再逐项传入
command.argv，勿拼成 shell 字符串。普通脚本给出等效入口，原平台的隔离设置需另行配置。
如调用专业组件，需准备同版 Python 模块，按 runtime.r_components 将 R 环境变量指向相应包内文件。
写入检查点时为本次执行独立设置随机的 64 位十六进制 WORKBENCH_CHECKPOINT_ID。
若只有 entry，按 missing 中的要求使用工作台复算。对比 outputs 中列出的文件名、大小和 SHA-256，
项目内改写的文件按 project/ 路径核对。随机性和系统差异可能影响结果，需另核科学结论。
"""
