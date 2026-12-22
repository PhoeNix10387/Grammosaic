"""Host observations for one calculation. No user text or executable state is recorded."""

import os
import subprocess
import tempfile
import time
from contextlib import contextmanager

from pydantic import Field

from grammosaic.platform.contracts import Model


class ExecutionTiming(Model):
    """Durations nest inside the wall-clock intervals, notably for assessment folds."""

    dependencies_ready_at: str | None = None
    bind_ms: int | None = None
    dequeued_at: str | None = None
    environment_ms: int | None = None
    process_ms: int = 0
    processes: int = 0
    measured_processes: int = 0
    cpu_ms: int | None = None
    peak_rss_kib: int | None = None
    blocks_in: int | None = None
    blocks_out: int | None = None
    program_ms: dict[str, int] = Field(default_factory=dict)
    collect_ms: int | None = None
    seal_ms: int | None = None
    indexing_ms: int | None = None
    registered_at: str | None = None

    @contextmanager
    def measure(self, stage):
        start = time.monotonic()
        try:
            yield
        finally:
            setattr(self, stage, round((time.monotonic() - start) * 1000))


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


@contextmanager
def observe(process, timing, stop=None):
    """Measure host wall time independently of optional in-sandbox counters."""
    start = time.monotonic()
    timing.processes += 1

    def wait(timeout):
        if stop is None:
            return process.wait(timeout)
        deadline = time.monotonic() + timeout
        delay = 0.002
        while process.poll() is None:
            pause = min(delay, deadline - time.monotonic())
            if pause <= 0 or stop.wait(pause):
                raise subprocess.TimeoutExpired(process.args, timeout)
            delay = min(delay * 2, 0.08)
        return process.returncode

    try:
        yield wait
    finally:
        timing.process_ms += round((time.monotonic() - start) * 1000)
