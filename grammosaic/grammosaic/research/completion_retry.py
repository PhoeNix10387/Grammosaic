"""Small event-driven retry queue for registration and notification, never execution."""

import logging
import threading
import time

from grammosaic.errors import NotFoundError, diagnostic

log = logging.getLogger(__name__)


class CompletionRetry:
    """A single workbench reconciler. Durable receipts remain authoritative on restart."""

    def __init__(self, *, delay=0.5):
        self._condition = threading.Condition()
        self._pending = {}
        self._closed = False
        self._delay = delay
        self._thread = threading.Thread(target=self._work, name="result-registration", daemon=True)
        self._thread.start()

    def defer(self, key, fn, *args, attempt=0):
        with self._condition:
            if not self._closed:
                due = time.monotonic() + min(self._delay * 2 ** min(attempt, 10), 30)
                self._pending.setdefault(key, (due, fn, args, attempt))
                self._condition.notify()

    def _work(self):
        while True:
            with self._condition:
                while not self._closed and not self._pending:
                    self._condition.wait()
                if self._closed:
                    return
                key = min(self._pending, key=lambda k: self._pending[k][0])
                due, fn, args, attempt = self._pending[key]
                remaining = due - time.monotonic()
                if remaining > 0:
                    self._condition.wait(remaining)
                    continue
                del self._pending[key]
            try:
                fn(*args)
            except NotFoundError:
                continue  # Deleted research or a withdrawn task.
            except Exception as error:
                log.warning("Result recovery deferred (%s)", diagnostic(error))
                self.defer(key, fn, *args, attempt=attempt + 1)

    def close(self):
        with self._condition:
            self._closed = True
            self._pending.clear()
            self._condition.notify()
        self._thread.join()
