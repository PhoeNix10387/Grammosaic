"""Wait for one sandbox independently of the API process.

Invoked with -I -S and an empty environment. Only the parent can pass a
launch description via stdin. The sandbox never sees the control directory,
the two lifetime locks or the exit receipt. Nothing here starts a second job.
"""

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace


@contextmanager
def measured_command(args, timing):
    """Place the resource observer *after* bwrap forks its namespace.

    The outer wait4 often sees only a few ms of wrapper activity. GNU time
    waits for the actual interpreter and its reaped children. Counters are
    advisory (and absent if unavailable), never a basis for accounting,
    authorization, admission or scientific decisions.
    """
    if not args or args[0] != "/usr/bin/bwrap" or not os.access("/usr/bin/time", os.X_OK):
        yield args
        return
    try:
        # Mount only this empty per-invocation file, never a host directory.
        record = tempfile.NamedTemporaryFile()  # noqa: SIM115 - handle open failure before yielding
    except OSError:
        yield args
        return
    with record:
        split = args.index("--")
        dest = "/tmp/.interpreter-usage"
        command = [
            *args[:split],
            "--bind",
            record.name,
            dest,
            "--",
            "/usr/bin/time",
            "-q",
            "-o",
            dest,
            "-f",
            "%U %S %M %I %O",
            *args[split + 1 :],
        ]
        yield command
        try:
            fields = record.read(256).split()
            user, kernel, rss, reads, writes = fields
            values = round((float(user) + float(kernel)) * 1000), int(rss), int(reads), int(writes)
            if not all(0 <= value < 2**52 for value in values):
                return
        except (OSError, OverflowError, ValueError):
            return
        timing.measured_processes += 1
        cpu, rss, reads, writes = values
        timing.cpu_ms = (timing.cpu_ms or 0) + cpu
        timing.peak_rss_kib = max(timing.peak_rss_kib or 0, rss)
        timing.blocks_in = (timing.blocks_in or 0) + reads
        timing.blocks_out = (timing.blocks_out or 0) + writes


def _write(path, data):
    with path.with_suffix(".tmp").open("w") as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    stream_path = Path(stream.name)
    stream_path.replace(path)


def _files(directory):
    if not directory.is_symlink() and directory.is_dir():
        for path in directory.rglob("*"):
            if not path.is_symlink() and path.is_file():
                yield path


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def output_identity(root):
    """Cover all files that can contribute to publication, including case outcomes."""
    digest = hashlib.sha256()
    for name in ("stdout.txt", "stderr.txt", "work/.calculation-progress.json"):
        path = root / name
        if not path.is_symlink() and path.is_file():
            digest.update(json.dumps([name, _hash(path)]).encode())
    for area in ("outputs", "case-status"):
        for path in sorted(_files(root / "work" / area)):
            digest.update(json.dumps([str(path.relative_to(root)), _hash(path)]).encode())
    return digest.hexdigest()


def _collect_project(work, members):
    """Only modified files, linked into the supervisor's own reserved subtree after exit."""
    directory = work / "project"
    outputs = work / "outputs"
    target = outputs / "project"
    created = False
    for path in _files(directory):
        if path.parent.name == "__pycache__" and path.suffix == ".pyc":
            continue
        name = path.relative_to(directory).as_posix()
        if members.get(name) and _hash(path) == members[name]:
            continue
        if not created:
            if (
                outputs.is_symlink() or not outputs.is_dir()
                or target.is_symlink() or target.exists()
            ):
                raise ValueError("请保留 /work/outputs/project 供系统收集项目内的改动。")
            target.mkdir()
            created = True
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.link(path, destination)


class _Cancelled(Exception):
    pass


def _invoke(root, args, handles, deadline, timing):
    if (root / "cancel").exists():
        raise _Cancelled
    if time.monotonic() >= deadline:
        raise TimeoutError
    if not args or args[0] != "/usr/bin/bwrap":
        raise ValueError("Missing calculation sandbox")
    with measured_command(args, timing) as argv:
        child = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, env={}, pass_fds=handles, start_new_session=True,
        )
        start = time.monotonic()
        timing.processes += 1
        try:
            _write(root / "sandbox.json", {"pid": child.pid, "number": timing.processes})
            while True:
                if (root / "cancel").exists():
                    raise _Cancelled
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    with suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
                    raise TimeoutError(child.wait())
                try:
                    return child.wait(timeout=min(0.15, remaining))
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if child.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
                child.wait()
            timing.process_ms += round((time.monotonic() - start) * 1000)


def _assessment(root, request, invoke):
    # The host must coordinate *all* folds. Individual fits see only the
    # anonymous train/test mounts prepared by assessment._anonymized.
    sys.path.insert(0, request["module_root"])
    os.environ["PATH"] = os.pathsep.join([*request["bins"], "/usr/bin", "/bin"])
    from grammosaic.research.assessment import evaluate
    from grammosaic.research.code import CodeRun

    frame = None
    if request["handles"]:
        with os.fdopen(request["handles"][0], "rb") as stream:
            frame = stream.read()
    evaluate(
        root, CodeRun.model_validate(request["assessment"]), invoke,
        order_seed=request["order_seed"], frame=frame,
    )
    return 0


def main():
    request = json.load(sys.stdin)
    root = Path(request["root"])
    timing = SimpleNamespace(**request["timing"])
    deadline = request["deadline"] or float("inf")
    attempt = request["attempt"]
    _write(root / "worker.json", {"attempt": attempt, "pid": os.getpid()})
    status, exit_code, error = "failed", None, None
    try:
        if "assessment" in request:
            exit_code = _assessment(
                root, request, lambda args: _invoke(root, args, (), deadline, timing)
            )
        else:
            args = request["args"]
            split = args.index("--")
            args[split:split] = ["--setenv", "WORKBENCH_CHECKPOINT_ID", attempt]
            exit_code = _invoke(root, args, request["handles"], deadline, timing)
            if request.get("members") is not None:
                _collect_project(root / "work", request["members"])
        if exit_code == 0:
            status = "succeeded"
    except _Cancelled:
        status, error = "stopped", "计算已停止。"
    except TimeoutError as exc:
        exit_code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
        status, error = "timed_out", "计算超过了指定的运行时限。"
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    _write(root / "exit.json", {
        "attempt": attempt, "status": status, "exit_code": exit_code, "error": error,
        "at": datetime.now(UTC).isoformat(), "timing": vars(timing),
        "outputs": output_identity(root),
    })


if __name__ == "__main__":
    main()
