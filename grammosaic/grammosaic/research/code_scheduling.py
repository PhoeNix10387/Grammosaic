"""Fair, resource-aware admission for isolated research calculations."""

import os
import threading
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import event


def _pressure(resource):
    try:
        line = Path("/proc/pressure", resource).read_text().splitlines()[0]
        return float(line.split()[1].split("=")[1])
    except (OSError, IndexError, ValueError):
        return 0


def _headroom(slots):
    """Admission only. Never evict an in-flight model on a busy machine."""
    cpus = len(os.sched_getaffinity(0))
    available = None
    try:
        limit, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if limit != "max":
            cpus = min(cpus, max(1, int(limit) // int(period)))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                available = int(line.split()[1]) * 1024
                break
        cap = int(Path("/sys/fs/cgroup/memory.max").read_text())
        free = cap - int(Path("/sys/fs/cgroup/memory.current").read_text())
        available = free if available is None else min(free, available)
    except (OSError, IndexError, ValueError):
        pass
    # Leave memory for the workbench and other users. Re-check after each
    # dispatch. PSI is actual contention, not CPU work or Linux I/O load.
    capacity = min(slots, cpus)
    if available is not None:
        capacity = min(capacity, max(1, available // (2 * 1024**3)))
    if _pressure("memory") >= 5 or _pressure("cpu") >= 50:
        return 1
    return capacity


@dataclass
class _Job:
    identity: str
    study: str
    interactive: bool
    waited_for_inputs: bool
    fn: object
    args: tuple
    upstream: set
    timing: object
    result: Future = field(default_factory=Future)
    stop: threading.Event = field(default_factory=threading.Event)


class CalculationScheduler:
    """Shared pool. Studies with fewer active jobs get the next available place."""

    def __init__(self, slots):
        self.slots = slots
        self.closed = False
        self.detaching = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=slots, thread_name_prefix="calculation")
        self._lock = threading.Lock()
        self._waiting = {}
        self._active = {}
        self._recheck = None
        self._last_served = {}
        self._turn = 0

    def submit_run(self, run, fn, *args):
        upstream = set(getattr(run, "dependency_ids", ()))
        job = _Job(
            run.id,
            run.research_id,
            not run.background and run.assessment is None,
            # Mounting an already available table does not make a new fit a
            # continuation. Remember actual waits after registration clears them.
            bool(upstream),
            fn,
            args,
            upstream,
            getattr(run, "timing", None),
        )
        with self._lock:
            if self.closed:
                raise RuntimeError("Calculation scheduler is closed")
            if run.id in self._waiting or run.id in self._active:
                raise RuntimeError("Calculation already scheduled")
            self._waiting[run.id] = job
            self._dispatch()
        return job.result

    def observe_existing(self, run, fn, *args):
        """Account for an already occupied slot, without applying admission a second time."""
        with self._lock:
            if self.closed or run.id in self._active:
                return
            job = _Job(run.id, run.research_id, False, False, fn, args, set(), run.timing)
            job.result.set_running_or_notify_cancel()
            self._active[run.id] = job
            self._pool.submit(self._run, job)

    def registered(self, identity, *, unavailable=False):
        """Only a terminal DB commit releases dependents. No worker waits on a peer."""
        with self._lock:
            changed = False
            for job in self._waiting.values():
                if identity in job.upstream:
                    job.upstream.discard(identity)
                    if unavailable:
                        job.upstream.clear()
                    if not job.upstream:
                        job.timing.dependencies_ready_at = datetime.now(UTC).isoformat()
                        changed = True
            if changed:
                self._dispatch()

    def scheduled(self, identity):
        with self._lock:
            return identity in self._waiting or identity in self._active

    def waiting_for(self, identity):
        with self._lock:
            job = self._waiting.get(identity)
            return sorted(job.upstream) if job else []

    def hand_off(self, identity):
        """Keep the running job and its stop signal, but release its interactive priority."""
        with self._lock:
            if job := self._active.get(identity) or self._waiting.get(identity):
                job.interactive = False

    def _dispatch(self):
        if self.closed or self.detaching.is_set() or not self._waiting:
            return
        capacity = _headroom(self.slots)
        while self._waiting and len(self._active) < capacity:
            # Keep one place for a foreground check. With one place, no
            # reservation: ensure even long jobs can make forward progress.
            reserve = (
                capacity > 1
                and sum(not j.interactive for j in self._active.values()) >= capacity - 1
            )
            counts = Counter(job.study for job in self._active.values())
            job = min(
                (
                    j
                    for j in self._waiting.values()
                    if not j.upstream and (not reserve or j.interactive)
                ),
                key=lambda j: (
                    counts[j.study],
                    self._last_served.get(j.study, 0),
                    not j.interactive,
                    not j.waited_for_inputs,
                ),
                default=None,
            )
            if job is None:
                break
            del self._waiting[job.identity]
            if not job.result.set_running_or_notify_cancel():
                continue
            self._active[job.identity] = job
            self._turn += 1
            self._last_served[job.study] = self._turn
            self._pool.submit(self._run, job)
        if self._waiting and capacity < self.slots and self._recheck is None:
            self._recheck = threading.Timer(2, self._check_capacity)
            self._recheck.daemon = True
            self._recheck.start()

    def _check_capacity(self):
        with self._lock:
            self._recheck = None
            self._dispatch()

    def _run(self, job):
        try:
            job.result.set_result(job.fn(*job.args))
        except BaseException as exc:
            job.result.set_exception(exc)
        finally:
            with self._lock:
                del self._active[job.identity]
                if not any(
                    j.study == job.study
                    for jobs in (self._active, self._waiting)
                    for j in jobs.values()
                ):
                    self._last_served.pop(job.study, None)
                self._dispatch()

    def stop_signal(self, identity):
        with self._lock:
            job = self._active.get(identity)
            return job.stop if job else None

    def cancel_pending(self, identity):
        with self._lock:
            waiting = self._waiting.pop(identity, None)
            if job := self._active.get(identity):
                job.stop.set()
        if waiting:
            waiting.result.cancel()
        self.registered(identity, unavailable=True)

    def shutdown(self):
        with self._lock:
            self.closed = True
            pending, self._waiting = self._waiting, {}
            if self._recheck:
                self._recheck.cancel()
            for job in self._active.values():
                job.stop.set()
        for job in pending.values():
            job.result.cancel()
        self._pool.shutdown(wait=True)


def cancel_after_commit(session, service, row):
    """A rolled-back stop must not discard an authorized calculation."""
    # Keep a sealed exit until the worker or recovery can verify and remove
    # the unpublished files. The committed stop itself prevents publication.
    if row.payload["status"] in {"queued", "running"}:
        identity = row.id
        study = row.research_id if row.payload["status"] == "running" else None
        transaction = session.get_transaction()

        def committed(current):
            # A session can be reused for a different commit after rollback.
            if current.get_transaction() is transaction:
                service.numerical_executor.cancel_pending(identity)
                if study is not None:
                    from grammosaic.research import code, code_jobs

                    code_jobs.cancel(code._root(service, study, identity))

        event.listen(session, "after_commit", committed, once=True)
