"""Host observations for one calculation. No user text or executable state is recorded."""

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
