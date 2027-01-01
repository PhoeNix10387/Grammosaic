"""Walk only computations named by the edition and their frozen artifact mounts."""

from collections import deque
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter

from grammosaic.errors import ConflictError, GrammosaicError
from grammosaic.research import archives, code_handover
from grammosaic.research.knowledge import assets


@dataclass
class Step:
    title: str
    language: str
    expected: dict[str, str] = field(default_factory=dict)
    invocation: str | None = None
    runtime: str | None = None
    sealed: code_handover.FrozenRun | None = None
    # A dependency links the exact bytes originally mounted, never a look-alike file.
    sources: dict[str, tuple[str, str, bool]] = field(default_factory=dict)
    gaps: list[str] = field(default_factory=list)
    restricted: set[str] = field(default_factory=set)
    name: str = ""

    def verify(self, sealed):
        data = sealed.manifest
        if (
            (self.invocation and data["invocation_sha256"] != self.invocation)
            or (self.runtime and data["runtime_sha256"] != self.runtime)
        ):
            raise ConflictError("运行记录与交付版不一致。")
        self.language = data["runtime"]["language"]
        self.restricted.update(sealed.restricted)
        self.sealed = sealed

    def check_outputs(self):
        if not self.sealed:
            return
        available = {a["name"]: a["sha256"] for a in self.sealed.manifest["outputs"]}
        if any(available.get(name) != sha for name, sha in self.expected.items()):
            self.gaps.append("有引用品不属于原程序直接写出的产物，或已无法核对版本。")
        self.expected = {
            name: sha for name, sha in self.expected.items() if available.get(name) == sha
        }
        if not self.expected:
            self.gaps.append("本步骤没有可逐字节比较的直接产物。")


def _parents(step, steps, queue):
    for file in step.sealed.mounts:
        source = file["provenance"]
        if file["kind"] != "artifact" or not source.get("artifact"):
            continue
        parent = source["run_id"]
        artifact = source["artifact"]
        name, digest = artifact["name"], artifact["sha256"]
        projection = bool(source.get("selection"))
        if not projection and digest != file["sha256"]:
            raise ConflictError("上游产物与挂载文件的摘要不同。")
        if parent not in steps:
            steps[parent] = Step("上游计算", "")
            queue.append(parent)
        earlier = steps[parent].expected
        if earlier.setdefault(name, digest) != digest:
            raise ConflictError("同一上游产物出现了不同版本。")
        step.sources[file["name"]] = (parent, name, projection)


def resolve(service, owner, report):
    """The order is computational, independent of citation order or execution timestamps."""
    science = report.materials.science
    if not science:
        return []
    steps = {
        x.run_id: Step(
            x.title, x.language, dict(x.artifacts),
            x.environment.get("invocation_sha256"), x.environment.get("runtime_sha256"),
        )
        for x in science.calculations
    }
    # A view saved in the workbench is preserved by the reading copy. A rerun
    # of its source program must reproduce the data, not emit an authored view.
    for figure in report.materials.code_artifacts:
        if not (step := steps.get(figure.get("run_id"))):
            continue
        for item in figure.get("execution", {}).get("artifacts", ()):
            if (
                item["name"] == figure["name"] and item.get("origin") == "authored_view"
                and item["sha256"] == step.expected.get(item["name"])
            ):
                del step.expected[item["name"]]
    queue = deque(steps)
    capacity = archives.MAX_EXPANDED
    access = code_handover.Access(service, owner, report.research_id)
    while queue:
        identity = queue.popleft()
        step = steps[identity]
        try:
            if capacity <= 0 or len(steps) > archives.MAX_ENTRIES:
                step.gaps.append("依赖总量超限，请在原研究中分步核对。")
                continue
            sealed = code_handover.collect(
                service, owner, report.research_id, identity, capacity=capacity, access=access
            )
            step.verify(sealed)
            capacity -= sum(map(len, sealed.files.values()))
            _parents(step, steps, queue)
        except (GrammosaicError, ValueError, OSError, KeyError, TypeError):
            step.sealed = None
            step.sources.clear()
            step.gaps.append("原执行记录或冻结文件无法完整核实，请在原研究中核对。")

    graph = {key: [parent for parent, _, _ in s.sources.values()] for key, s in steps.items()}
    try:
        ordered = list(TopologicalSorter(graph).static_order())
    except CycleError:
        # A real execution graph cannot contain a future dependency.
        raise ConflictError("发现互相依赖的运行记录，无法确认复算顺序。") from None
    for index, key in enumerate(ordered, 1):
        step = steps[key]
        step.name = f"step-{index:02}"
        step.check_outputs()
        for mount, (parent, output, subset) in list(step.sources.items()):
            source = steps[parent]
            if source.restricted or not source.sealed:
                data = (step.sealed.files if step.sealed else {}).get("work/files/" + mount)
                if data is not None:
                    step.restricted.add(assets.digest(data))
            if not source.sealed or output not in source.expected:
                step.gaps.append("一项挂载的上游原件不能核对，请另行取得。")
                del step.sources[mount]
            else:
                step.sources[mount] = (source.name, output, subset)
    return [steps[key] for key in ordered]
