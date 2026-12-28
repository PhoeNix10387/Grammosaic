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

from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model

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


def _manifest(language, executable):
    # lru_cache alone allows concurrent misses to start several interpreters.
    with _inventory_locks[language]:
        stamp = _runtime_stamp(language, executable)
        inventory = _packages(language, executable, stamp)
    package = Path(research_methods.__file__).parent
    methods = {
        str(p.relative_to(package)): _method_digest(p, _stamp(p))
        for p in package.rglob("*")
        if p.suffix in {".py", ".R", ".json"} and p.is_file()
    }
    if language == "r":
        wrapper = Path(__file__).with_name("regression_view.R")
        if wrapper.exists():
            methods["workbench/" + wrapper.name] = _method_digest(wrapper, _stamp(wrapper))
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


def freeze_invocation(root, run, scripts, serialized):
    """Seal the actual inputs before queue admission, independent of worker availability."""
    invoked = {
        "entry": run.workspace_snapshot.entry if run.workspace_snapshot else None,
        "scripts": {name: _digest(text.encode()) for name, text in scripts.items()}
        or {"<inline>": _digest(run.code.encode())},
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
    # input.json contains only bindings for private references. The worker
    # checks each actual value against its original digest before mounting.
    for ref in run.source_refs:
        if borrowed := ref.get("borrowed"):
            invoked["input_json_mode"] = "bindings"
            invoked["values"][ref["name"]] = borrowed["sha256"]
    (root / "invocation.json").write_bytes(_json(invoked))
    return {"invocation_sha256": _digest(_json(invoked))}


def record(root, run, executable):
    manifest = _manifest(run.language, executable)
    limits = {
        "file_limit_bytes": FILE_LIMIT_BYTES,
        "temporary_storage_bytes": TMPFS_LIMIT_BYTES,
        "artifact_limit_bytes": ARTIFACT_LIMIT_BYTES,
    }
    manifest["limits"] = limits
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
        f"{run.language}_version": manifest["version"],
        "runtime_sha256": key,
        "invocation_sha256": run.environment["invocation_sha256"],
    }


def _checked(path, expected):
    if not expected or not path.is_file():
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


class ExecutionRecord(Model):
    interpreter: str
    version: str
    packages: dict[str, str]
    runtime_sha256: str
    invocation_sha256: str
    previous_title: str | None = None
    entry_changed: bool | None = None
    runtime_changed: bool | None = None
    changed_inputs: list[str]
    changed_helpers: list[str]
    source_references_changed: bool | None = None


def execution_record(service, owner, research_id, run_id):
    from grammosaic.research.code import read_run_fields

    here = describe(service, owner, research_id, run_id)
    runtime = here["runtime"]
    env = here["environment"]
    record = ExecutionRecord(
        interpreter=runtime["language"],
        version=runtime["version"],
        packages=runtime["packages"],
        runtime_sha256=env["runtime_sha256"],
        invocation_sha256=env["invocation_sha256"],
        changed_inputs=[],
        changed_helpers=[],
    )
    if previous_id := here["inherit_inputs_from_run_id"]:
        fields = read_run_fields(service, owner, research_id, previous_id, "title", "environment")
        if not (fields["environment"] or {}).get("runtime_sha256"):
            return record
        original = describe(service, owner, research_id, previous_id)
        a, b = original["invocation"], here["invocation"]
        record.previous_title = fields["title"]
        record.entry_changed = a["entry_sha256"] != b["entry_sha256"]
        record.runtime_changed = runtime != original["runtime"]
        record.source_references_changed = a["references_sha256"] != b["references_sha256"]
        record.changed_helpers = list(_changes(a["helpers"], b["helpers"]))
        for section in ("files", "values"):
            record.changed_inputs.extend(_changes(a[section], b[section]))
        if a["assessment"] != b["assessment"]:
            record.changed_inputs.append("assessment")
        if a["cases"] != b["cases"] or a["case_order"] != b["case_order"]:
            record.changed_inputs.append("cases")
        if not record.changed_inputs and a["input_json_sha256"] != b["input_json_sha256"]:
            record.changed_inputs.append("input.json")
        if not record.changed_inputs and a["file_manifest_sha256"] != b["file_manifest_sha256"]:
            record.changed_inputs.append("files.json")
    return record


def compare(service, owner, research_id, run_id, previous_id):
    before, after = [describe(service, owner, research_id, r) for r in (previous_id, run_id)]
    return {
        "run_id": run_id,
        "previous_run_id": previous_id,
        "runtime_changes": _changes(before["runtime"], after["runtime"]),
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
            "Frozen inputs, programs and runtime. "
            "No assertion of identical statistical use or results."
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


def check_repeat(service, owner, research_id, root, run):
    previous = repeat_basis(service, owner, research_id, run.repeat_run_id)
    saved = previous["invocation"]
    if run.case_keys:
        saved["cases"] = {k: v for k, v in saved["cases"].items() if k in run.case_keys}
        saved["case_order"] = [k for k in saved["case_order"] if k in run.case_keys]
    current = _checked(root / "invocation.json", run.environment["invocation_sha256"])
    if saved != current:
        raise ConflictError(
            "Exact repeat blocked by a change in " + ", ".join(_changes(saved, current))
        )
    if original := previous["environment"].get("runtime_sha256"):
        run.environment["runtime_matches_original"] = original == run.environment["runtime_sha256"]
