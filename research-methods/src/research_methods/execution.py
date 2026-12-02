"""Portable frozen artifacts and guarded numerical subprocess execution."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path


def key(*parts):
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _terminate(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def _r_environment() -> dict[str, str]:
    environment = dict(os.environ)
    environment.setdefault("OPENBLAS_NUM_THREADS", "1")
    environment.setdefault("OMP_NUM_THREADS", "1")
    environment_root = Path(sys.executable).resolve().parent.parent
    proj_data = environment_root / "share" / "proj"
    gdal_data = environment_root / "share" / "gdal"
    if proj_data.is_dir():
        environment.setdefault("PROJ_DATA", str(proj_data))
    if gdal_data.is_dir():
        environment.setdefault("GDAL_DATA", str(gdal_data))
    return environment


def process_identity(pid):
    try:
        value = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return {
            "pid": pid,
            "start": value[19],
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        }
    except OSError:
        return None


def terminate_owned(value):
    with suppress(ProcessLookupError):
        if (
            value
            and process_identity(value["pid"]) == value
            and os.getpgid(value["pid"]) == value["pid"]
        ):
            os.killpg(value["pid"], signal.SIGKILL)


# Keep the gate closed until the host has durably registered the group leader.
# The guardian also kills its entire group on host death, including INLA children.
# This is stdlib-only and lives in this already checksum-bound execution file.
_CHILD_GUARDIAN = r"""
import ctypes, os, signal, subprocess, sys
gate, parent = int(sys.argv[1]), int(sys.argv[2])
def terminate_group(*args):
    os.killpg(os.getpgrp(), signal.SIGKILL)
signal.signal(signal.SIGUSR1, terminate_group)
signal.signal(signal.SIGTERM, terminate_group)
libc = ctypes.CDLL(None, use_errno=True)
if libc.prctl(1, signal.SIGUSR1, 0, 0, 0) != 0:
    raise OSError(ctypes.get_errno(), 'parent-death guard unavailable')
if os.getppid() != parent:
    terminate_group()
if os.read(gate, 1) != b'1':
    sys.exit(1)
os.close(gate)
child = subprocess.Popen(sys.argv[3:], stdin=subprocess.DEVNULL)
code = child.wait()
sys.exit(code if code >= 0 else 128-code)
"""


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, value):
    path = Path(path)
    staged = path.with_suffix(path.suffix + ".tmp")
    staged.write_text(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"
    )
    staged.replace(path)


def new_directory(path):
    """Create an input or result directory without overwriting an existing run."""
    path = Path(path)
    if path.exists():
        raise FileExistsError("Frozen inputs/runs are not overwritten")
    path.mkdir(parents=True)
    return path


def seal(directory, version):
    """Bind the direct artifact files to a version and content identity."""
    files = {
        p.name: digest(p)
        for p in sorted(directory.iterdir())
        if p.is_file() and p.name not in ("manifest.json", "state.json")
    }
    manifest = dict(version=version, id=key(version, files), files=files)
    save(directory / "manifest.json", manifest)
    return manifest


def verify(directory, version, expected_id=None):
    """Validate the manifest identity and the bytes of every listed file."""
    manifest = json.loads((directory / "manifest.json").read_text())
    if (
        manifest["version"] != version
        or manifest["id"] != key(manifest["version"], manifest["files"])
        or (expected_id is not None and manifest["id"] != expected_id)
    ):
        raise ValueError("Frozen artifact version/identity changed")
    for name, expected in manifest["files"].items():
        if Path(name).name != name or digest(directory / name) != expected:
            raise ValueError(f"Frozen artifact bytes changed: {name}")
    return manifest


def verify_consumed_files(directory, version, expected_id, consumed):
    """Check the exact seal and hash the original files used by this read."""
    manifest = json.loads((directory / "manifest.json").read_text())
    files = manifest["files"]
    if (
        manifest["version"] != version
        or manifest["id"] != expected_id
        or manifest["id"] != key(version, files)
    ):
        raise ValueError("Frozen artifact version/identity changed")
    if not consumed <= files.keys():
        raise ValueError("Frozen artifact is missing required files")
    for name, expected in files.items():
        path = directory / name
        if Path(name).name != name or not path.is_file():
            raise ValueError(f"Frozen artifact file missing or invalid: {name}")
        if name in consumed and digest(path) != expected:
            raise ValueError(f"Frozen artifact bytes changed: {name}")
    return manifest


def run_r(
    action,
    input_dir,
    output_dir,
    *,
    runner,
    stop_requested=lambda: False,
    state=None,
    on_process_started=None,
):
    environment = _r_environment()
    environment.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="8", MKL_NUM_THREADS="8")
    rscript = Path(sys.executable).resolve().with_name("Rscript")
    with (output_dir / f"{action}.log").open("wb") as log:
        gate_read, gate_write = os.pipe()
        try:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _CHILD_GUARDIAN,
                    str(gate_read),
                    str(os.getpid()),
                    str(rscript),
                    "--vanilla",
                    str(runner),
                    action,
                    str(input_dir.resolve()),
                    str(output_dir.resolve()),
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=environment,
                start_new_session=True,
                pass_fds=(gate_read,),
            )
        except BaseException:
            os.close(gate_write)
            raise
        finally:
            os.close(gate_read)
        try:
            if state is not None:
                state.update(status="running", pid=process.pid)
                save(output_dir / "state.json", state)
            if on_process_started is not None and on_process_started(process.pid) is False:
                raise InterruptedError("Relationship process registration rejected")
            if stop_requested():
                raise InterruptedError("Relationship execution stopped before child release")
            os.write(gate_write, b"1")
            os.close(gate_write)
            gate_write = None
            while process.poll() is None:
                if stop_requested():
                    _terminate(process)
                    raise InterruptedError("Relationship execution stopped")
                time.sleep(0.2)
            # A stop arriving as the child exits must not publish a successful run.
            if stop_requested():
                raise InterruptedError("Relationship execution stopped at process exit")
        except BaseException:
            if process.poll() is None:
                _terminate(process)
            raise
        finally:
            if gate_write is not None:
                os.close(gate_write)
    if process.returncode:
        raise RuntimeError(
            f"R {action} failed ({process.returncode}): "
            + (output_dir / f"{action}.log").read_text()[-3500:]
        )
