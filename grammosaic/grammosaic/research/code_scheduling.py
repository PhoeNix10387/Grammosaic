"""One admission policy for interactive and background sandbox executions."""

import threading

from sqlalchemy import event

from grammosaic.platform.study_queue import StudyQueue

SYNC_TIMEOUT_SECONDS = 120


class CalculationScheduler:
    """Share one queue on small hosts, or reserve a place for each duration class."""

    def __init__(self, slots):
        self.short = StudyQueue(1, "short-calculation")
        self.long = StudyQueue(1, "long-calculation") if slots == 2 else self.short
        self._lock = threading.Lock()
        self._pending = {}

    def submit_run(self, run, fn, *args):
        # Only a time allowance and the declared multi-fold protocol are known
        # before launch. Never infer cost from a title, model family or language.
        extended = run.timeout_seconds > SYNC_TIMEOUT_SECONDS or run.assessment is not None
        lane = self.long if extended else self.short
        identity = run.id
        with self._lock:
            future = lane.submit(run.research_id, fn, *args)
            self._pending[identity] = future

        def finished(_):
            with self._lock:
                self._pending.pop(identity, None)

        future.add_done_callback(finished)
        return future

    def cancel_pending(self, identity):
        with self._lock:
            future = self._pending.get(identity)
        if future is not None:
            future.cancel()

    def shutdown(self):
        queues = {self.short, self.long}
        for queue in queues:
            queue.shutdown(wait=False)
        for queue in queues:
            queue.pool.shutdown(wait=True)


def cancel_after_commit(session, service, row):
    """A rolled-back stop must not discard an authorized calculation."""
    if row.payload["status"] == "running":
        from grammosaic.research.code_completion import consume

        consume(session, row.id)
    if row.payload["status"] == "queued":
        identity = row.id
        transaction = session.get_transaction()

        def committed(current):
            # A session can be reused for a different commit after rollback.
            if current.get_transaction() is transaction:
                service.numerical_executor.cancel_pending(identity)

        event.listen(session, "after_commit", committed, once=True)
