"""Assemble from an empty set. No opaque execution records enter a transferable project."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from grammosaic.errors import InvalidInputError
from grammosaic.research.knowledge import assets, export

_SENSITIVE = re.compile(
    rb"(?:^|[^a-z0-9])(?:passw(?:or)?d|api[_-]?key|secret|(?:access[_-]?|refresh[_-]?|auth[_-]?)?"
    rb"token|authorization|cookie|private[_-]?key)[\"']?\s*(?:[:=]|\s+--?)"
    rb"|(?:bearer|basic)\s+[A-Za-z0-9.+/=_-]{6,}|://[^\s/]{1,100}:[^\s/]{1,200}@"
    rb"|[A-Za-z]:\\|/(?:home|mnt|tmp|private|var|root|users|opt|srv|etc|run|data)/"
    rb"|(?:^|[\s\"'=])[A-Za-z]:/[^/]|(?:^|\W)localhost\b|\.(?:local|internal|lan)\b"
    rb"|\[::1\]"
    rb"|/api/researches/|-----BEGIN .*?PRIVATE KEY|--(?:password|api[-_]key|token|secret)\b",
    re.I,
)
_ADDRESS = re.compile(
    rb"\b(?:10|127)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|"
    rb"\b(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254)\.\d{1,3}\.\d{1,3}\b"
)
_JSON_ESCAPES = {b"\\\\": b"\\", b'\\"': b'"', b"\\n": b"\n", b"\\r": b"\r", b"\\t": b"\t"}


def _inspection_bytes(path, data):
    # Inspect the contents of our JSON descriptors. A Python line ending in "l:"
    # followed by an escaped newline looks like a drive. Real backslashes are doubled.
    if path in {"command.json", "environment.json", "work/input.json", "work/cases.json"}:
        return re.sub(rb'\\[\\nrt"]', lambda m: _JSON_ESCAPES[m[0]], data)
    return data


def _address(path, data, inspection):
    if not _ADDRESS.search(inspection):
        return False
    if path != "environment.json":
        return True
    # CUDA and other libraries use four-component version numbers.
    runtime = json.loads(data)
    for inventory in (runtime, *runtime.get("interpreters", {}).values()):
        packages = inventory.get("packages", {})
        for name, version in packages.items():
            if isinstance(version, str) and re.fullmatch(r"\d+(?:\.\d+){3}", version):
                packages[name] = ""
    return bool(_ADDRESS.search(_inspection_bytes(path, assets.to_bytes(runtime))))


@dataclass
class Candidate:
    step: str
    path: str
    role: str
    data: bytes | None
    sha256: str = ""
    size: int = 0
    reason: str = ""
    key: str = ""
    preview: str = ""

    def inspect(self, blocked, prefixes):
        if self.data is None:
            return
        self.size = len(self.data)
        self.sha256 = assets.digest(self.data)
        if self.sha256 in blocked:
            self.reason = "同一文件涉及受限来源，请另行取得授权。"
            return
        try:
            export._check_tree({self.path}, set(), prefixes)
            export._guard(self.path, self.data, prefixes)
            inspection = _inspection_bytes(self.path, self.data)
            if inspection is not self.data:
                export._guard(self.path, inspection, prefixes)
            if (
                b"\0" in inspection or _SENSITIVE.search(inspection)
                or _address(self.path, self.data, inspection)
                or _SENSITIVE.search(self.path.encode())
                or any(p in self.path.encode() for p in prefixes)
            ):
                raise InvalidInputError
            text = self.data.decode("utf-8")
        except UnicodeDecodeError:
            self.reason = "非 UTF-8 文本，当前不能逐项核对内容。请单独提供。"
        except InvalidInputError:
            self.reason = "包含不可核对的内容、内部地址、标识或疑似凭据。"
        else:
            self.preview = text[:480] + ("…（仅显示开头）" if len(text) > 480 else "")


def candidates(step):
    sealed = step.sealed
    if not sealed:
        return
    details = sealed.manifest
    command = details["command"]
    invoked = details["invocation"]
    # The explicit command includes directory names and the names of outputs to check.
    # No automatic license, machine paths, log, original project ID or research history.
    control = dict(
        **command, directories=sorted(sealed.directories),
        outputs=[a for a in details["outputs"] if a["name"] in step.expected],
        randomness=details["stated_randomness"],
    )
    yield Candidate(step.name, "command.json", "运行说明和产物校验信息", _json(control))
    yield Candidate(step.name, "environment.json", "软件环境", _json(details["runtime"]))
    for path, data in sorted(sealed.files.items()):
        if path == "work/files.json":
            continue  # rebuilt from authorized mounts only
        if path == "work/script" and invoked["entry"]:
            entry = command.get("entry") or command["argv"][-1]
            if sealed.files.get(entry.lstrip("/")) == data:
                continue  # reconstitute this exact alias only if the entry was selected
        if path == "work/input.json" and not json.loads(data):
            continue
        if path.startswith("work/project/"):
            role = "项目文件"
        elif path == "work/script" and "project" in invoked:
            role = "命令文本副本"
        elif path == "work/script" or path.startswith("work/scripts/"):
            role = "程序"
        elif path.startswith("work/files/"):
            role = "挂载输入"
        else:
            role = "输入参数"
        yield Candidate(step.name, path, role, data)
    mounts = {"work/files/" + m["name"]: m for m in sealed.mounts}
    for item in details["missing"]:
        path = item["path"]
        m = mounts.get(path, {})
        yield Candidate(
            step.name, path + (" 中的受限值" if "key" in item else ""),
            "运行条件" if path == "worker" else "受限输入", None,
            m.get("sha256", ""), m.get("size", 0), item["reason"],
        )


def _json(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode()


def inventory(steps, prefixes):
    restricted = set().union(*(s.restricted for s in steps))
    for step in steps:
        for i, item in enumerate(candidates(step), 1):
            item.key = f"{step.name}-{i:03}"
            item.inspect(restricted, prefixes)
            yield item


def _delivered(step, items, selected, earlier, files, dirs):
    prefix = step.name + "/"
    manifest = dict(step=step.name, outputs=[], missing=list(step.gaps), sources=[])
    dirs.update({prefix + "work/files", prefix + "work/outputs"})
    selected_files = set()
    for item in items:
        if item.step != step.name:
            continue
        if item.key not in selected:
            # Even a filename can contain the identity of a consultant.
            manifest["missing"].append(
                f"{item.key} {item.role}，{item.reason or '本次未提供。'}"
            )
            continue
        files[prefix + item.path] = item.data
        selected_files.add(item.path)
        if item.path == "command.json":
            command = json.loads(item.data)
            dirs.update(prefix + path for path in command["directories"])
            manifest["outputs"] = command["outputs"]
    if not step.sealed:
        return manifest
    details = step.sealed.manifest
    if details["invocation"]["entry"]:
        command = details["command"]
        entry = (command.get("entry") or command["argv"][-1]).lstrip("/")
        if entry in selected_files and step.sealed.files[entry] == step.sealed.files["work/script"]:
            files[prefix + "work/script"] = step.sealed.files[entry]

    included = [
        m for m in json.loads(step.sealed.files["work/files.json"])
        if "work/files/" + m["name"] in selected_files
    ]
    files[prefix + "work/files.json"] = assets.to_bytes(included)
    if not step.sealed.manifest["invocation"]["values"]:
        files[prefix + "work/input.json"] = b"{}"
    for mount, (origin, output, subset) in step.sources.items():
        # Name both ends only if both were authorized.
        if any(a["name"] == output for a in earlier[origin]["outputs"]):
            item = next(m for m in step.sealed.mounts if m["name"] == mount)
            link = dict(step=origin, output=output, subset=subset)
            if "work/files/" + mount in selected_files:
                link.update(mount=mount, sha256=item["sha256"])
            manifest["sources"].append(link)
    return manifest


def project(service, plan, steps, items, selected):
    files, directories, entries = {}, set(), {}
    for step in steps:
        entries[step.name] = _delivered(step, items, selected, entries, files, directories)
    files["manifest.json"] = _json(dict(
        schema="grammosaic-project/1", edition_sha256=plan.edition_sha256,
        runs=list(entries.values()), limitations=plan.limitations,
    ))
    files["README.txt"] = _INSTRUCTIONS.encode()
    files["verify.py"] = Path(__file__).with_name("verify_handover.py").read_bytes()
    return export.archive(service, files, directories=directories)


_INSTRUCTIONS = """Grammosaic 复算项目　逐步复核材料

本包按计算步骤整理所选文件。受限或未选的文件列为缺口，相关步骤可能无法复跑。
若助手答复另附独立复算包，请由有权查看原研究的人从该答复的下载链接另行取回。
manifest.json 中的 edition_sha256 指定所交付的报告版本。本包不含研究历史与报告正文。
本次选择只表示提供者确认可以向接手人提供这些文件。向其他人转发前仍须另行核实权限。
交付没有执行任何计算。请先检查传输来源及程序，勿直接在个人环境中运行收到的代码。

1. 原包保持只读。核读 verify.py 后用 python -I -S verify.py 检查传输完整性。
2. 按 manifest.json 的步骤分别检查 missing 和总说明。没有运行说明或缺少依赖的步骤，
   先向提供者索取或在原工作台复算。缺口不能当作零值。可先做不依赖它的其他步骤。
3. 依据各步 environment.json 在独立环境准备解释器、软件包和组件。所列是当时安装的版本，
   不代表全部用过。包内不附解释器、安装包和运行服务。核对线程、时区和随机设置。
4. 将 step-01 等目录复制到独立结果目录。每步使用断网、无凭据的独立沙箱，仅挂载本步
   的 work 副本到 /work。允许在 /work 下新建临时文件和目录，允许写入 outputs 和项目副本
   project。将副本中已有的 files、files.json、input.json、script、scripts 和 cases.json
   分别挂载为只读。缺失的输入不可用空文件代替。按 command.json
   的 cwd 切换目录，将 argv 分项传给进程，不要拼成 shell 命令。缺少 argv 时需原工作台。
   files.json 只有所选文件的基本描述。依赖原出处和预览字段、工作台专属组件时请回原研究。
   sources 指向先前步骤。若 subset 为真，本步骤读取了选区，请使用实际挂载的副本。
   先用所附输入独立核对单步。如改用上一步的新输出，核对挂载文件摘要并另记替换过程。
5. 记录实际环境、命令、退出状态和偏离项。停写后从原包目录运行
   python -I -S verify.py --results /独立结果目录
   核对 outputs 中每个文件。普通产物在 work/outputs 下，project/ 开头的产物在 work/project 下。
   字节相同本身不能证明已复算。字节有差异时须另查随机性、数值容差、原始记录和研究判断。
"""
