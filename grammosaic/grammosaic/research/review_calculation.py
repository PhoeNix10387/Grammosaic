"""Run one independent check on caller-authorized bytes, without creating study objects."""

import hashlib
import json
import selectors
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import CancelledError, wait
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from grammosaic.errors import InvalidInputError
from grammosaic.research import archives, code, code_environment
from grammosaic.research.knowledge.borrowing import overlays

TIMEOUT_SECONDS = 30
LOG_BYTES = 8192
_POLL = 0.1


def _check_inputs(inputs):
    entries = {}
    if len(inputs) > archives.MAX_FILES or any(
        not isinstance(path, str) or not isinstance(value, bytes) for path, value in inputs.items()
    ):
        raise InvalidInputError("请提供数量在项目限制内的复算文件。")
    if sum(map(len, inputs.values())) > archives.MAX_EXPANDED:
        raise InvalidInputError("复算文件超过项目大小限制。")
    for path in inputs:
        if path != archives.project_path(path):
            raise InvalidInputError("复算路径未规范化。")
        entries[path] = False
        while parent := path.rpartition("/")[0]:
            entries.setdefault(parent, True)
            path = parent
    archives.validate_project_paths(entries)


def _sandbox(language):
    # Keep the maintained interpreter, package mounts, namespaces and resource limits.
    # Replace just the normal study mounts with disposable memory filesystems.
    argv, executable = code._sandbox(Path("/review"), language, TIMEOUT_SECONDS)
    try:
        start, end = argv.index("--bind"), argv.index("--chdir")
    except ValueError as exc:
        raise InvalidInputError("无法确认复算沙箱的工作目录。") from exc
    if argv[0] != "/usr/bin/bwrap" or argv[start + 1:start + 3] != ["/review/work", "/work"]:
        raise InvalidInputError("无法确认复算沙箱的工作目录。")
    argv[start:end] = [
        "--size", str(code_environment.TMPFS_LIMIT_BYTES), "--tmpfs", "/work",
        "--dir", "/work/outputs", "--tmpfs", "/work/files",
    ]
    return argv, executable


def _run(argv, handles, stopped, result):
    """Drain both pipes even after the retained prefix fills. Reap on every exit."""
    logs = {"stdout": bytearray(), "stderr": bytearray()}
    start = time.monotonic()
    deadline = start + TIMEOUT_SECONDS
    with (
        selectors.DefaultSelector() as streams,
        subprocess.Popen(
            argv, cwd="/", env={}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, pass_fds=handles, start_new_session=True,
        ) as process,
    ):
        try:
            for name in logs:
                streams.register(getattr(process, name), selectors.EVENT_READ, name)
            check_at = start
            while streams.get_map() or process.poll() is None:
                now = time.monotonic()
                if now >= check_at:
                    if stopped():
                        result["status"] = "cancelled"
                        break
                    check_at = now + _POLL
                if now >= deadline:
                    result["status"] = "timed_out"
                    break
                for key, _ in streams.select(min(_POLL, deadline - now)):
                    data = key.fileobj.read1(65536)
                    if not data:
                        streams.unregister(key.fileobj)
                        continue
                    log = logs[key.data]
                    log.extend(data[:LOG_BYTES + 1 - len(log)])
            else:
                result["status"] = "succeeded" if process.returncode == 0 else "failed"
        finally:
            code._kill(process)
        result["returncode"] = process.returncode
    result["process_ms"] = round((time.monotonic() - start) * 1000)
    for name, data in logs.items():
        result[name] = data[:LOG_BYTES].decode(errors="replace")
        result[name + "_truncated"] = len(data) > LOG_BYTES


def _environment(language, executable):
    # Match code_environment.record for an ordinary script without persisting a manifest.
    runtime = code_environment._manifest(language, executable)
    runtime["limits"] = {
        "file_limit_bytes": code_environment.FILE_LIMIT_BYTES,
        "temporary_storage_bytes": code_environment.TMPFS_LIMIT_BYTES,
        "artifact_limit_bytes": code_environment.ARTIFACT_LIMIT_BYTES,
    }
    if language == "r":
        runtime["r_components"] = code_environment.R_COMPONENTS
    return {
        "sandbox": "bubblewrap", "network": False, "version": runtime["version"],
        "runtime_sha256": hashlib.sha256(code_environment._json(runtime)).hexdigest(),
    }


def run_review_calculation(
    service, owner, research_id, *, inputs: dict[str, bytes], language: Literal["python", "r"],
    script: str, cancelled: Callable[[], bool], before_run: Callable[[], None] | None = None,
) -> dict:
    """Revalidate evidence once at launch. Poll only for cancellation and authority."""
    started = time.monotonic()
    if language not in ("python", "r") or not isinstance(script, str) or not (
        script.strip() and len(script) <= 100_000
    ):
        raise InvalidInputError("请提供有效的 Python 或 R 复算程序。")
    inputs = dict(inputs)
    _check_inputs(inputs)
    try:
        source = script.encode()
    except UnicodeError as exc:
        raise InvalidInputError("复算程序含无效字符。") from exc
    manifest = [
        {
            "path": "/work/files/" + name,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        for name, data in sorted(inputs.items())
    ]
    result = {
        "status": "cancelled", "returncode": None, "process_ms": 0,
        "stdout": "", "stderr": "", "stdout_truncated": False, "stderr_truncated": False,
        "script_sha256": hashlib.sha256(source).hexdigest(), "inputs": manifest,
        "environment": {"language": language, "timeout_seconds": TIMEOUT_SECONDS},
    }
    scheduler = service.numerical_executor
    job = SimpleNamespace(
        id=uuid4().hex, research_id=research_id, background=False, assessment=None
    )

    def execute():
        stop = scheduler.stop_signal(job.id)

        def stopped():
            return stop.is_set() or scheduler.detaching.is_set() or cancelled()

        if stopped():
            return
        with service.database.session() as session:
            service.require_owner(session, owner, research_id)
        argv, executable = _sandbox(language)
        result["environment"].update(_environment(language, executable))
        files = {
            "/work/script": source, "/work/input.json": b"{}",
            "/work/files.json": json.dumps(manifest).encode(),
            **{"/work/files/" + path: data for path, data in inputs.items()},
        }
        with overlays(argv, files) as (bound, handles):
            split = bound.index("--chdir")
            bound[split:split] = ["--remount-ro", "/work/files"]
            if before_run is not None:
                before_run()
            if not stopped():
                _run(bound, handles, stopped, result)

    if not cancelled():
        future = scheduler.submit_run(job, execute)
        try:
            while not future.running() and not future.done():
                if cancelled():
                    scheduler.cancel_pending(job.id)
                    break
                time.sleep(_POLL)
        except BaseException:
            # An authorization check may raise as the job leaves the queue.
            scheduler.cancel_pending(job.id)
            if future.running():
                wait([future])
            raise
        try:
            future.result()
        except CancelledError:
            if not future.cancelled():
                raise
        except (OSError, subprocess.SubprocessError):
            result.update(status="failed", stderr="复算环境暂时不可用。")
    if result["status"] == "cancelled" or cancelled():
        result.update(status="cancelled", stdout="", stderr="")
    result["duration_ms"] = round((time.monotonic() - started) * 1000)
    return result
