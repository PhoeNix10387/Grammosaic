"""One admitted execution can have several observers but only one launcher."""

import fcntl
import hashlib
import json
import logging
import os
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, suppress
from pathlib import Path

from sqlalchemy.exc import OperationalError

from grammosaic.errors import ConflictError
from grammosaic.research import calculation_worker
from grammosaic.research.execution_timing import ExecutionTiming
from grammosaic.research.knowledge import borrowing


class Detached(Exception):
    """The service is exiting. Leave the admitted process and its mounts intact."""


class Lost(Exception):
    """No living worker or independently verifiable exit record."""


def identity(owner, run, task_context):
    values = [
        owner, run.research_id, run.id, run.operation_id, task_context, run.started_at,
        run.environment.get("runtime_sha256"), run.environment.get("invocation_sha256"),
    ]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def alive(root):
    """Probe an inherited file description, never infer liveness from a reusable PID."""
    try:
        with (root / "process.lock").open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False


def cancel(root):
    """Only this execution's supervisor consumes its stop marker."""
    if not root.parent.is_symlink() and not root.is_symlink() and root.is_dir():
        with suppress(FileNotFoundError, FileExistsError):
            (root / "cancel").touch(exist_ok=False)


def _read(root, filename, attempt):
    try:
        path = root / filename
        if path.is_symlink() or not path.is_file():
            return None
        item = json.loads(path.read_bytes())
        if isinstance(item, dict) and item.get("attempt") == attempt:
            return item
    except (OSError, ValueError, RecursionError):
        pass
    return None


def started(root, attempt):
    return _read(root, "worker.json", attempt) is not None


def inspect(root, attempt):
    if root.is_symlink() or root.parent.is_symlink():
        return None
    if alive(root):
        # The lock is taken before spawning. A worker writing its first
        # observation may still be reading the submission pipe.
        return "reconnected"
    if _read(root, "exit.json", attempt):
        return "completed_offline"
    return None


def _locked(stack, path, *, study=False):
    """Pin study data through a restart. The two descriptors never enter bwrap."""
    if study:
        fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, fd)
    else:
        fd = stack.enter_context(path.open("xb")).fileno()
    fcntl.flock(fd, (fcntl.LOCK_SH if study else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    return fd


class Observation:
    def __init__(self, service, owner, run, task_context, active, order_seed=None):
        from grammosaic.research.code import _root

        self.root = _root(service, run.research_id, run.id)
        self.run = run
        self.attempt = identity(owner, run, task_context)
        self.active = active
        self.order_seed = order_seed
        self.detaching = getattr(service.numerical_executor, "detaching", None)

    def verify(self, stop):
        """A temporarily unavailable task record is not a withdrawal or an exit."""
        delay = 0.1
        while True:
            if self.detaching and self.detaching.is_set():
                raise Detached
            if stop is not None and stop.is_set():
                raise ConflictError("计算已撤回。")
            try:
                self.active()
                return
            except OperationalError:
                if delay == 0.1:
                    logging.getLogger(__name__).warning(
                        "Retrying calculation status read for %s", self.run.id
                    )
                time.sleep(delay)
                delay = min(1, delay * 2)

    def launch(self, args, stdout, stderr, deadline, stop, overlays):
        self.verify(stop)
        with (
            ExitStack() as stack,
            borrowing.overlays(args or ["--chdir"], overlays) as (bound, handles),
        ):
            study = _locked(stack, self.root.parent, study=True)
            token = _locked(stack, self.root / "process.lock")
            request = {
                "attempt": self.attempt, "root": str(self.root), "args": bound,
                "handles": handles, "deadline": deadline if self.run.timeout_seconds else None,
                "timing": self.run.timing.model_dump(),
                "members": self.run.project_members if self.run.project else None,
            }
            if self.run.assessment:
                from grammosaic.research.code_environment import interpreters

                request.update(
                    order_seed=self.order_seed, assessment=self.run.model_dump(mode="json"),
                    module_root=str(Path(__file__).resolve().parents[2]),
                    bins=[str(Path(p).parent) for p in interpreters().values()],
                )
            message = json.dumps(request, allow_nan=False).encode()
            flags = "-I" if self.run.assessment else "-IS"
            process = subprocess.Popen(
                [sys.executable, flags, calculation_worker.__file__],
                env={}, cwd="/", stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                pass_fds=(*handles, study, token), start_new_session=True,
            )
            with process.stdin:
                process.stdin.write(message)
        return self.wait(stop, process)

    def wait(self, stop, process=None):
        check_at = time.monotonic() + 3
        try:
            while process.poll() is None if process else alive(self.root):
                if self.detaching and self.detaching.is_set():
                    raise Detached
                if stop is not None and stop.is_set():
                    raise ConflictError("计算已撤回。")
                if time.monotonic() >= check_at:
                    self.verify(stop)
                    check_at = time.monotonic() + 3
                if process:
                    with suppress(subprocess.TimeoutExpired):
                        process.wait(timeout=0.12)
                else:
                    time.sleep(0.12)
        except Detached:
            if process:
                threading.Thread(target=process.wait, daemon=True).start()
            raise
        except BaseException:
            cancel(self.root)
            if process:
                process.wait()
            else:
                while alive(self.root):
                    time.sleep(0.05)
            if record := _read(self.root, "exit.json", self.attempt):
                self.run.timing = ExecutionTiming.model_validate(record["timing"])
            raise
        return self.receive()

    def receive(self):
        receipt = _read(self.root, "exit.json", self.attempt)
        try:
            if (
                not receipt or receipt["status"] not in {
                    "succeeded", "failed", "timed_out", "stopped",
                }
                or (receipt["status"] == "succeeded" and receipt["exit_code"] != 0)
                or (receipt["outputs"] != calculation_worker.output_identity(self.root))
            ):
                raise Lost
            run = self.run
            run.timing = ExecutionTiming.model_validate(receipt["timing"])
            run.status, run.exit_code = receipt["status"], receipt["exit_code"]
            run.error, run.finished_at = receipt["error"], receipt["at"]
            if run.project and run.status == "failed" and not run.error:
                run.error = (
                    f"项目命令退出码为 {run.exit_code}，工作目录为 {run.project.cwd}。"
                    "请查看标准错误和输出，核对入口、文件路径和所需软件。"
                )
        except (ValueError, TypeError, OSError, KeyError) as error:
            raise Lost from error
        return run.exit_code
