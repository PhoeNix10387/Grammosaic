"""Per-call timings and optional device leases. No search terms or documents."""

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from time import monotonic

_current = ContextVar("retrieval_measurement", default=None)


@contextmanager
def measure(timing, device=nullcontext):
    token = _current.set((timing, device))
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def stage(name, *, device=False):
    current = _current.get()
    if current is None:
        yield
        return
    timing, lease = current
    key = name + "_ms"
    with lease() if device else nullcontext():
        started = monotonic()
        try:
            yield
        finally:
            timing[key] = timing.get(key, 0) + round((monotonic() - started) * 1000)
