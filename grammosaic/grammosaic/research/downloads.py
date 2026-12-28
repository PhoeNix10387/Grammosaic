"""Request-scoped files for range responses from already verified bytes."""

import os
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path


@contextmanager
def download_snapshot(data: bytes):
    # FileResponse may reopen the path separately for each HTTP range. Serve
    # exactly what passed the hash check, even if the original is replaced.
    with ExitStack() as stack:
        if hasattr(os, "memfd_create") and Path("/proc/self/fd").is_dir():
            fd = os.memfd_create("grammosaic-download")
            stream = stack.enter_context(os.fdopen(fd, "wb"))
            path = f"/proc/self/fd/{fd}"
        else:
            stream = stack.enter_context(tempfile.NamedTemporaryFile(delete_on_close=False))
            path = stream.name
        stream.write(data)
        stream.flush()
        del data
        yield path
