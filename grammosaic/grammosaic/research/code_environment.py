"""Content-addressed records of the numerical runtime and each invocation."""

import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

import research_methods
from research_data import citations

from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.code_workspace import script_path
from grammosaic.research.project_software import ProjectSoftwareRecord

# Numerical libraries write their own temporary files before an analysis can
# split the resulting draws. Keep that process limit separate from the size
# of a file the host will accept as an artifact or load into a worker.
FILE_LIMIT_BYTES = 256 * 1024**2
TMPFS_LIMIT_BYTES = 1024**3
ARTIFACT_LIMIT_BYTES = 16 * 1024**2
SANDBOX_TIMEZONE = "UTC"

_PYTHON = """import importlib.metadata, json, platform
packages = {}
for dist in importlib.metadata.distributions():
    metadata = dist.metadata
    if metadata["Name"]:
        packages[metadata["Name"]] = metadata["Version"]
print(json.dumps(dict(
    version=platform.python_version(),
    packages=packages,
)))"""
_R = """cat(as.character(getRversion()),'\\n',sep='')
p <- utils::installed.packages(noCache=TRUE)
write.table(p[!duplicated(p[,'Package']),c('Package','Version'),drop=FALSE],
            col.names=FALSE,row.names=FALSE,quote=FALSE,sep='\\t')"""


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _json(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def _stamp(path):
    stat = path.stat()
    return str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _runtime_stamp(language, executable):
    """Package upgrades can replace metadata without touching site-packages itself."""
    prefix = Path(executable).parent.parent
    tracked = [Path(executable), prefix / "pyvenv.cfg", prefix / "conda-meta/history"]
    if language == "r":
        tracked.append(prefix / "lib/R/bin/exec/R")
        for directory in ("lib/R/library", "lib/R/site-library"):
            root = prefix / directory
            tracked.extend([root, *sorted(root.glob("*/DESCRIPTION"))])
    else:
        for root in sorted((prefix / "lib").glob("python*/site-packages")):
            tracked.append(root)
            for name in sorted(os.listdir(root)):
                if name.endswith(".dist-info"):
                    tracked.append(root / name / "METADATA")
                elif name.endswith(".egg-info"):
                    tracked.append(root / name / "PKG-INFO")
                elif name.endswith(".pth"):
                    tracked.append(root / name)
    stamps = []
    for path in tracked:
        with suppress(FileNotFoundError, NotADirectoryError):
            stamps.append(_stamp(path))
    return tuple(stamps)


_inventory_locks = {"python": threading.Lock(), "r": threading.Lock()}


@lru_cache(maxsize=512)
def _method_digest(path, stamp):
    return _digest(path.read_bytes())


@lru_cache(maxsize=8)
def _packages(language, executable, stamp):
    """Query the fixed interpreter, isolated from profiles, study files and credentials."""
    args = (
        [executable, "-I", "-c", _PYTHON]
        if language == "python"
        else [
            executable,
            "--vanilla",
            "-e",
            _R,
        ]
    )
    result = subprocess.run(
        args,
        text=True,
        capture_output=True,
        check=True,
        timeout=120,
        env={
            "PATH": str(Path(executable).parent) + ":/usr/bin:/bin",
            "HOME": "/nonexistent",
            "LANG": "C.UTF-8",
            "OPENBLAS_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
        },
        cwd="/",
    ).stdout
    if language == "python":
        inventory = json.loads(result)
    else:
        version, *entries = result.splitlines()
        inventory = {
            "version": version,
            "packages": dict(row.split("\t") for row in entries if row),
        }
    inventory["executable_sha256"] = _digest(Path(executable).read_bytes())
    return inventory


def interpreters():
    # Preserve pyvenv.cfg discovery via an interpreter symlink.
    path = Path(sys.executable)
    result = {"python": str(path.parent.resolve() / path.name)}
    if r := shutil.which("Rscript"):
        result["r"] = str(Path(r).resolve())
    return result


def project_inventories():
    return {k: _inventory(k, v) for k, v in interpreters().items()}


def _inventory(language, executable):
    # lru_cache alone allows concurrent misses to start several interpreters.
    with _inventory_locks[language]:
        stamp = _runtime_stamp(language, executable)
        return _packages(language, executable, stamp)


# Store portable locations. Only the launcher expands these to local package paths.
R_COMPONENTS = {
    "RESEARCH_METHODS_R": "research_methods/dependence/components.R",
    "RESEARCH_REGRESSION_R": "research_methods/models/bayesian_regression/regression_input.R",
    "RESEARCH_PRIOR_R": "research_methods/models/bayesian_regression/prior.R",
    "RESEARCH_RESULTS_R": "research_methods/results.R",
    "RESEARCH_REFERENCES": "research_methods/method_references.json",
    "RESEARCH_VALIDATION_R": "research_methods/validation.R",
    "WORKBENCH_PREDICTION_R": "grammosaic/research/prediction_worker.R",
    "WORKBENCH_PROGRESS_R": "grammosaic/research/progress.R",
    "WORKBENCH_REGRESSION_R": "grammosaic/research/regression_view.R",
}


# The isolated workspace needs only CLDF cell parsing. Bind no snapshot, reader
# or database directory from research-data.
CITATION_MODULE = Path(citations.__file__).resolve()


def _manifest(language, executable, *, inventory=None):
    if inventory is None:
        inventory = _inventory(language, executable)
    package = Path(research_methods.__file__).parent
    methods = {
        str(p.relative_to(package)): _method_digest(p, _stamp(p))
        for p in package.rglob("*")
        if p.suffix in {".py", ".R", ".json"} and p.is_file()
    }
    if language == "python":
        methods["research_data/citations.py"] = _method_digest(
            CITATION_MODULE, _stamp(CITATION_MODULE)
        )
    for filename in (["progress.R", "regression_view.R", "prediction_worker.R"]
                     if language == "r" else ["progress.py"]):
        wrapper = Path(__file__).with_name(filename)
        methods["workbench/" + filename] = _method_digest(wrapper, _stamp(wrapper))
    return {
        "language": language,
        "architecture": platform.machine(),
        "os": platform.system(),
        "threads": {
            "OPENBLAS_NUM_THREADS": 1, "OMP_NUM_THREADS": 1,
            "MKL_NUM_THREADS": 1, "NUMEXPR_NUM_THREADS": 1,
        },
        "locale": "C.UTF-8",
        "timezone": SANDBOX_TIMEZONE,
        "methods": methods,
        **inventory,
    }


def _font_stamp():
    root = Path(sys.prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    module = root / "site-packages/matplotlib"
    return tuple(
        _stamp(p) for p in (
            Path(sys.executable), module / "font_manager.py",
            module / "mpl-data/fonts/ttf", Path("/usr/share/fonts"),
        ) if p.exists()
    )


def warm_public_runtime(service, directory):
    """Build a public font index inside an empty sandbox. No user script can fill this cache."""
    from grammosaic.research.code import _sandbox

    log = logging.getLogger(__name__)
    for language, executable in (("python", sys.executable), ("r", shutil.which("Rscript"))):
        if not executable:
            continue
        try:
            path = Path(executable)
            entry = path.parent.resolve() / path.name if language == "python" else path.resolve()
            _manifest(language, str(entry))
        except Exception:
            log.warning("Could not prewarm %s inventory", language, exc_info=True)
    try:
        stamp = _font_stamp()
        root = Path(directory)
        (root / "files").mkdir()
        (root / "work").mkdir()
        for name in ("files.json", "input.json"):
            (root / name).write_text("{}")
        (root / "script").write_text(
            "from pathlib import Path\nimport matplotlib.font_manager\n"
            "for file in Path('/tmp/matplotlib').glob('fontlist-v*.json'):\n"
            "    Path(file.name).write_bytes(file.read_bytes())\n"
        )
        args, _ = _sandbox(root, "python")
        subprocess.run(args, capture_output=True, timeout=30, check=True, env={})
        font, = (root / "work").glob("fontlist-v*.json")
        if _font_stamp() == stamp and json.loads(font.read_bytes()).get("ttflist"):
            service.public_font_index = stamp, font
    except Exception:
        log.warning("Could not prewarm the public font index", exc_info=True)


def with_public_fonts(service, args):
    cached = getattr(service, "public_font_index", None)
    if cached is None or cached[0] != _font_stamp() or not cached[1].is_file():
        return args
    font = cached[1]
    index = args.index("--")
    mount = ["--ro-bind", str(font), f"/tmp/matplotlib/{font.name}"]
    return args[:index] + mount + args[index:]


def _store(directory, manifest):
    data = _json(manifest)
    identity = _digest(data)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (identity + ".json")
    if not path.exists() or _digest(path.read_bytes()) != identity:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
            handle.write(data)
        os.replace(handle.name, path)
    return identity


def _script_paths(scripts):
    # Old records only identified the logical name. A nested source could have
    # occupied a different path, even with exactly the same content and revision.
    return {name: "/work/scripts/" + script_path(name) for name in scripts if "/" in name}


def verify_script_paths(invocation):
    entry = invocation.get("entry")
    if entry is None:
        return
    scripts = invocation["scripts"]
    if (
        scripts.get(entry) != invocation["entry_sha256"]
        or invocation.get("script_paths", {}) != _script_paths(scripts)
    ):
        raise ConflictError(
            "无法按原路径核实入口或辅助脚本。请核对当时的源码和目录后，另行发起计算。"
        )


def freeze_invocation(root, run, scripts, serialized):
    """Seal the actual inputs before queue admission, independent of worker availability."""
    invoked = {
        "entry": run.workspace_snapshot.entry if run.workspace_snapshot else None,
        "scripts": {name: _digest(text.encode()) for name, text in scripts.items()}
        or {"<argv>" if run.project else "<inline>": _digest(run.code.encode())},
        "entry_sha256": _digest(run.code.encode()),
        "helpers": {
            name: _digest(text.encode())
            for name, text in scripts.items()
            if name != run.workspace_snapshot.entry
        },
        "files": {item.name: item.sha256 for item in run.resolved_files},
        "file_manifest_sha256": _digest((root / "files.json").read_bytes()),
        "input_json_sha256": _digest(serialized.encode()),
        "values": {name: _digest(_json(value)) for name, value in run.inputs.items()},
        "references_sha256": _digest(_json(run.source_refs)),
        "assessment": run.assessment.model_dump(mode="json") if run.assessment else None,
        "cases": {item.key: _digest(_json(item.model_dump())) for item in run.cases},
        "case_order": [item.key for item in run.cases],
    }
    if paths := _script_paths(scripts):
        invoked["script_paths"] = paths
    if run.cases:
        invoked["cases_json_sha256"] = _digest((root / "cases.json").read_bytes())
    if run.project:
        invoked["project"] = run.project.model_dump(mode="json")
        invoked["project_members"] = run.project_members
    # input.json contains only bindings for private references. The worker
    # checks each actual value against its original digest before mounting.
    for ref in run.source_refs:
        if borrowed := ref.get("borrowed"):
            invoked["input_json_mode"] = "bindings"
            invoked["values"][ref["name"]] = borrowed["sha256"]
    (root / "invocation.json").write_bytes(_json(invoked))
    return {"invocation_sha256": _digest(_json(invoked))}


def record(root, run, executable, *, prepared=None):
    manifest = (
        _manifest(run.language, executable, inventory=prepared[0][run.language])
        if prepared else _manifest(run.language, executable)
    )
    extra = {}
    if prepared:
        inventories, report, findings = prepared
        # Keep the runtime identity independent of source paths and researcher's notes.
        manifest["interpreters"] = inventories
        manifest["distributions"] = [
            p.model_dump(exclude_none=True) for p in report.packages if p.source != "installed"
        ]
        manifest["preparation"] = (
            "failed" if report.failure else "pins_verified" if report.packages else "installed_only"
        )
        wrappers = ["progress.py"]
        if "r" in inventories:
            wrappers += ["progress.R", "prediction_worker.R", "regression_view.R"]
        for filename in wrappers:
            wrapper = Path(__file__).with_name(filename)
            manifest["methods"]["workbench/" + filename] = _method_digest(
                wrapper, _stamp(wrapper)
            )
        manifest["build"] = {
            "network": False, "study_mounts": False,
            "python": "pip --isolated --no-index --no-deps --no-compile --only-binary=:all:",
            "r": "R CMD INSTALL --no-multiarch --no-html",
        }
        data = _json({"record": report.model_dump(), **findings})
        (root / "software.json").write_bytes(data)
        extra = {"software": report.brief(), "software_sha256": _digest(data)}
    limits = {
        "file_limit_bytes": FILE_LIMIT_BYTES,
        "temporary_storage_bytes": TMPFS_LIMIT_BYTES,
        "artifact_limit_bytes": ARTIFACT_LIMIT_BYTES,
    }
    manifest["limits"] = limits
    if run.language == "r" or (prepared and "r" in prepared[0]):
        manifest["r_components"] = R_COMPONENTS
    name = "progress.R" if run.language == "r" else "progress.py"
    path = Path(__file__).with_name(name)
    manifest["methods"]["workbench/" + name] = _method_digest(path, _stamp(path))
    if run.cases:
        helper = "case_worker.R" if run.language == "r" else "case_worker.py"
        manifest["methods"]["workbench/" + helper] = _digest(
            Path(__file__).with_name(helper).read_bytes()
        )
    if run.assessment:
        helper = "prediction_worker.R" if run.language == "r" else "prediction_worker.py"
        for name in ("assessment.py", "assessment_views.py", helper):
            manifest["methods"]["workbench/" + name] = _digest(
                Path(__file__).with_name(name).read_bytes()
            )
    key = _store(root.parent.parent / "environments", manifest)
    return {
        # Runtime identity is sealed by the binary and package hashes. A local
        # installation path is neither part of that identity nor a script input.
        "executable": Path(executable).name,
        "sandbox": "bubblewrap",
        **limits,
        "network": False,
        **extra,
        f"{run.language}_version": manifest["version"],
        "runtime_sha256": key,
        "invocation_sha256": run.environment["invocation_sha256"],
    }


def _checked(path, expected):
    if not expected or path.is_symlink() or not path.is_file():
        raise NotFoundError("这次计算没有完整的执行记录")
    data = path.read_bytes()
    if _digest(data) != expected:
        raise ConflictError("执行记录与保存时不一致")
    return json.loads(data)


def describe(service, owner, research_id, run_id):
    from grammosaic.research.code import _root, read_run_fields

    fields = read_run_fields(
        service,
        owner,
        research_id,
        run_id,
        "environment",
        "workspace_snapshot",
        "science_choices",
        "inherit_inputs_from_run_id",
        "timeout_seconds",
    )
    root = _root(service, research_id, run_id)
    environment = fields["environment"] or {}
    key = environment.get("runtime_sha256")
    return {
        "run_id": run_id,
        **fields,
        **({"software": _checked(root / "software.json", environment["software_sha256"])}
           if environment.get("software_sha256") else {}),
        "runtime": _checked(root.parent.parent / "environments" / f"{key}.json", key),
        "invocation": _checked(root / "invocation.json", environment.get("invocation_sha256")),
    }


def _changes(left, right):
    result = {}
    for name in sorted(left.keys() | right.keys()):
        if left.get(name) != right.get(name) or (name in left) != (name in right):
            a, b = left.get(name), right.get(name)
            result[name] = (
                _changes(a, b)
                if isinstance(a, dict) and isinstance(b, dict)
                else {"previous": a, "current": b}
            )
    return result


class RebuildFacts(Model):
    """Execution scope is distinct from statements about particular estimates."""

    state: str
    started: bool
    program: str
    mounted_files: int
    project_files: int
    supplied_values: int
    declared_uses: int
    case_seeds: dict[str, int]
    assessment_seed: int | None
    stated_randomness: str | None
    outputs: dict[str, str]
    indexed_results: list[str]
    recovery_inputs: list[str]


def process_observed(fields):
    """Dispatch can precede a rejected checkout. A verified checkpoint survived a lost exit."""
    return (
        bool((fields["timing"] or {}).get("processes")) or fields["recovery_state"] == "checkpoint"
    )


def _facts(service, owner, research_id, record):
    from grammosaic.research.code import read_run_fields

    fields = read_run_fields(
        service, owner, research_id, record["run_id"],
        "status", "timing", "recovery_state",
        array_fields={
            "cases": {"key": "key", "seed": "seed"},
            "artifacts": {
                "name": "name", "origin": "origin", "sha256": "sha256", "science": "science.title"
            },
            "resolved_files": {"name": "name", "kind": "kind"},
        },
    )
    products = [
        a for a in fields["artifacts"] or () if a["origin"] == "execution"
    ]
    invocation = record["invocation"]
    choices = record["science_choices"] or {}
    return RebuildFacts(
        state=fields["status"], started=process_observed(fields),
        program="project" if invocation.get("project") else (
            "workspace" if invocation.get("entry") else "inline"
        ),
        mounted_files=len(invocation["files"]),
        project_files=sum(v is not None for v in invocation.get("project_members", {}).values()),
        supplied_values=len(invocation["values"]),
        declared_uses=len(choices.get("calculation_inputs") or ()),
        case_seeds={
            c["key"]: c["seed"] for c in fields["cases"] or () if c.get("seed") is not None
        },
        assessment_seed=(invocation["assessment"] or {}).get("seed"),
        stated_randomness=choices.get("randomness"),
        outputs={a["name"]: a["sha256"] for a in products},
        indexed_results=[a["name"] for a in products if a.get("science")],
        recovery_inputs=[
            f["name"] for f in fields["resolved_files"] or () if f["kind"] == "recovery_file"
        ],
    )


def reconstruction(service, owner, research_id, run_id):
    here = describe(service, owner, research_id, run_id)
    here["rebuild"] = _facts(service, owner, research_id, here).model_dump()
    return here


class ExecutionChanges(Model):
    entry_changed: bool | None = None
    runtime_changed: bool | None = None
    changed_inputs: list[str]
    changed_helpers: list[str]
    source_references_changed: bool | None = None
    same_outputs: list[str]
    changed_outputs: list[str]
    previous_only: list[str]
    current_only: list[str]


def _changes_between(before, after):
    """Compare registered identities. Never infer use from a command or a file extension."""
    if before is None:
        return ExecutionChanges(
            changed_helpers=[], changed_inputs=[], same_outputs=[], changed_outputs=[],
            previous_only=[], current_only=[],
        )
    a, b = before["invocation"], after["invocation"]
    changed = []
    for section in ("files", "values"):
        changed.extend(_changes(a[section], b[section]))
    if a["assessment"] != b["assessment"]:
        changed.append("assessment")
    if a.get("cases") != b.get("cases") or a.get("case_order") != b.get("case_order"):
        changed.append("cases")
    if a["values"] == b["values"] and a["input_json_sha256"] != b["input_json_sha256"]:
        changed.append("input.json")
    if a["files"] == b["files"] and a["file_manifest_sha256"] != b["file_manifest_sha256"]:
        changed.append("files.json")
    changed.extend(
        f"project/{name}"
        for name in _changes(a.get("project_members", {}), b.get("project_members", {}))
    )
    left, right = before["rebuild"]["outputs"], after["rebuild"]["outputs"]
    common = left.keys() & right.keys()
    moved = _changes(a.get("script_paths", {}), b.get("script_paths", {})).keys()
    return ExecutionChanges(
        entry_changed=(
            a["entry_sha256"] != b["entry_sha256"] or a["entry"] != b["entry"]
            or a["entry"] in moved
            or (a.get("project") or {}).get("cwd") != (b.get("project") or {}).get("cwd")
        ),
        source_references_changed=(
            a["references_sha256"] != b["references_sha256"] or any(
                (a.get("project") or {}).get(key) != (b.get("project") or {}).get(key)
                for key in ("project_id", "revision")
            )
        ),
        runtime_changed=before["runtime"] != after["runtime"],
        changed_inputs=changed,
        changed_helpers=sorted(
            _changes(a["helpers"], b["helpers"]).keys()
            | (moved & (a["helpers"].keys() | b["helpers"].keys()))
        ),
        same_outputs=sorted(k for k in common if left[k] == right[k]),
        changed_outputs=sorted(k for k in common if left[k] != right[k]),
        previous_only=sorted(left.keys() - right.keys()),
        current_only=sorted(right.keys() - left.keys()),
    )


class ExecutionRecord(ExecutionChanges):
    software: ProjectSoftwareRecord | None = None
    interpreter: str
    version: str
    packages: dict[str, str]
    runtime_sha256: str
    invocation_sha256: str
    previous_title: str | None = None
    rebuild: RebuildFacts


def execution_record(service, owner, research_id, run_id):
    from grammosaic.research.code import read_run_fields

    scope = service, owner, research_id
    here = reconstruction(*scope, run_id)
    runtime = here["runtime"]
    env = here["environment"]
    before, previous_title = None, None
    if previous_id := here["inherit_inputs_from_run_id"]:
        fields = read_run_fields(*scope, previous_id, "title", "environment")
        if (fields["environment"] or {}).get("runtime_sha256"):
            before = reconstruction(*scope, previous_id)
            previous_title = fields["title"]
    return ExecutionRecord(
        software=here.get("software", {}).get("record"),
        interpreter=runtime["language"],
        version=runtime["version"],
        packages=runtime["packages"],
        runtime_sha256=env["runtime_sha256"],
        invocation_sha256=env["invocation_sha256"],
        previous_title=previous_title, rebuild=here["rebuild"],
        **_changes_between(before, here).model_dump(),
    )


def compare(service, owner, research_id, run_id, previous_id):
    before, after = [reconstruction(service, owner, research_id, r) for r in (previous_id, run_id)]
    return {
        "run_id": run_id,
        "previous_run_id": previous_id,
        "previous_status": before["rebuild"]["state"],
        "current_status": after["rebuild"]["state"],
        "comparison": _changes_between(before, after).model_dump(),
        "runtime_changes": _changes(before["runtime"], after["runtime"]),
        "software_changes": _changes(before.get("software", {}), after.get("software", {})),
        "invocation_changes": _changes(before["invocation"], after["invocation"]),
        "revision_changes": _changes(
            (before["workspace_snapshot"] or {}).get("files", {}),
            (after["workspace_snapshot"] or {}).get("files", {}),
        ),
        "declaration_changes": _changes(
            before["science_choices"] or {}, after["science_choices"] or {}
        ),
        "time_limits": [before["timeout_seconds"], after["timeout_seconds"]],
        "scope": (
            "Names and byte digests at registration, excluding later views. "
            "Mounts cannot establish actual use. Compare members, weights, definitions "
            "and values in the relevant outputs separately."
        ),
    }


def repeat_basis(service, owner, research_id, run_id):
    """An interrupted queue item has verified inputs but no observed interpreter."""
    from grammosaic.research.code import _root, read_run_fields

    original = read_run_fields(service, owner, research_id, run_id, "environment", "interrupted_at")
    env = original["environment"]
    if original["interrupted_at"] == "queued" and not env.get("runtime_sha256"):
        path = _root(service, research_id, run_id) / "invocation.json"
        return {"invocation": _checked(path, env["invocation_sha256"]), "environment": env}
    return describe(service, owner, research_id, run_id)


def case_fingerprint(invocation):
    if not (digest := invocation.get("cases_json_sha256")):
        raise ConflictError("缺少分组输入清单的指纹，无法核对原样复算所需的文件。")
    return digest


def _empty_checkout(work, run):
    """Only mount targets may be present before staging a writable checkout."""
    folders = {"outputs", "files"}
    files = {"input.json", "script", "files.json"}
    if run.workspace_snapshot:
        folders.add("scripts")
    if run.cases:
        folders.add("case-status")
        files.add("cases.json")
    if work.is_symlink() or {p.name for p in work.iterdir()} != folders | files:
        raise ConflictError("工作目录中存在未登记的输入，或缺少挂载位置。")
    for p in work.iterdir():
        if p.is_symlink() or (
            (not p.is_dir() or any(p.iterdir())) if p.name in folders
            else (not p.is_file() or p.stat().st_size)
        ):
            raise ConflictError(f"启动前工作目录中的 {p.name} 已改变。")


def verify_mounts(root, run):
    """Recheck what the sandbox will see, including directory membership after queueing."""

    def check(path, expected):
        if path.is_symlink() or not path.is_file():
            raise ConflictError(f"Missing or invalid frozen input: {path.name}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ConflictError(f"Frozen input changed: {path.name}")

    def directory(name, entries):
        # Visit only expected directories, parents first. Extra files, empty
        # directories and links to even byte-identical trees invalidate a mount.
        children = {root / name: set()}
        for filename in entries:
            parent = root / name
            for part in filename.split("/"):
                if part in ("", ".", ".."):
                    raise ConflictError(f"Invalid frozen path: {filename}")
                children.setdefault(parent, set()).add(part)
                parent /= part
        for path, expected in children.items():
            if path.is_symlink() or {p.name for p in path.iterdir()} != expected:
                raise ConflictError(f"Frozen directory changed: {path.relative_to(root)}")
        for filename, expected in entries.items():
            check(root / name / filename, expected)

    try:
        if root.is_symlink():
            raise ConflictError("Invalid frozen execution directory")
        saved = _checked(root / "invocation.json", run.environment["invocation_sha256"])
        _empty_checkout(root / "work", run)
        check(root / "script", saved["entry_sha256"])
        check(root / "input.json", saved["input_json_sha256"])
        check(root / "files.json", saved["file_manifest_sha256"])
        if run.cases:
            check(root / "cases.json", case_fingerprint(saved))
        if snapshot := run.workspace_snapshot:
            verify_script_paths(saved)
            if saved["entry"] != snapshot.entry or saved["scripts"].keys() != snapshot.files.keys():
                raise ConflictError("Frozen script selection changed")
            directory("scripts", saved["scripts"])
        # Private files are empty placeholders. borrowing.payloads verifies the actual overlays.
        files = saved["files"].copy()
        for item in run.resolved_files:
            if item.provenance.get("borrowed"):
                files[item.name] = _digest(b"")
        directory("files", files)
        return saved
    except (OSError, NotFoundError) as exc:
        raise ConflictError("Frozen execution inputs unavailable") from exc


def check_repeat(service, owner, research_id, current, run):
    previous = repeat_basis(service, owner, research_id, run.repeat_run_id)
    saved = previous["invocation"]
    if run.case_keys:
        case_fingerprint(saved)
        saved["cases"] = {k: v for k, v in saved["cases"].items() if k in run.case_keys}
        saved["case_order"] = [k for k in saved["case_order"] if k in run.case_keys]
        # The subset has its own serialization. Compare the selected cases and their order.
        del saved["cases_json_sha256"], current["cases_json_sha256"]
    if saved != current:
        raise ConflictError(
            "Exact repeat blocked by a change in " + ", ".join(_changes(saved, current))
        )
    if original := previous["environment"].get("runtime_sha256"):
        run.environment["runtime_matches_original"] = original == run.environment["runtime_sha256"]
        if not run.environment["runtime_matches_original"]:
            raise ConflictError(
                "Exact repeat blocked by a runtime change. Run a new calculation with "
                "inherit_inputs_from_run_id to compare environments."
            )
