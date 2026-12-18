"""Admit one runnable job per study to a bounded, process-local executor."""

import threading
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor


class StudyQueue:
    """Each study gets one turn, then rejoins the tail behind other ready studies.

    Jobs are already recorded by their owner. This queue only orders live work,
    never restores or retries it. An empty queue still owns its turn until the
    running job and its completion callbacks return.
    """

    def __init__(self, workers: int, name: str):
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
        self._lock = threading.Lock()
        self._studies = {}
        self.closed = False

    def busy(self):
        with self._lock:
            return bool(self._studies)

    def submit(self, study, fn, /, *args):
        future = Future()
        with self._lock:
            if self.closed:
                raise RuntimeError("Cannot schedule work during shutdown")
            if study not in self._studies:
                self.pool.submit(self._turn, study)
                self._studies[study] = OrderedDict()
            self._studies[study][future] = (fn, args)
            future.add_done_callback(lambda f: self._discard(study, f) if f.cancelled() else None)
        return future

    def _discard(self, study, future):
        with self._lock:
            if study in self._studies:
                self._studies[study].pop(future, None)

    def _turn(self, study):
        with self._lock:
            if self.closed:
                return
            queue = self._studies[study]
            while queue:
                future, (fn, args) = queue.popitem(last=False)
                if future.set_running_or_notify_cancel():
                    break
            else:
                del self._studies[study]
                return
        try:
            future.set_result(fn(*args))
        except BaseException as exc:
            future.set_exception(exc)
        finally:
            with self._lock:
                if not self.closed:
                    if queue:
                        self.pool.submit(self._turn, study)
                    else:
                        del self._studies[study]

    def shutdown(self, *, wait=True):
        with self._lock:
            self.closed = True
            pending = self._studies
            self._studies = {}
        # Future callbacks can submit more work or acquire an owner's lock.
        for jobs in pending.values():
            for future in jobs:
                future.cancel()
        self.pool.shutdown(wait=wait, cancel_futures=True)
