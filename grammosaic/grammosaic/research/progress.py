"""Optional, data-free progress from inside a Python sandbox. No network, DB or model."""

import hashlib
import json
import os
import stat
import tempfile
import time
from contextlib import suppress
from pathlib import Path

_path = Path("/work/.calculation-progress.json")
_stage = None
_since = 0
_sent = 0
_elapsed = {}


def _snapshot(path, kind, limit):
    """Commit one complete file at a time. Never pass a script-supplied path to the host."""
    source = Path(path)
    name = source.name.encode()
    if len(name) > 255 or not name or not source.name.isprintable() or b"\\" in name:
        raise ValueError("Use a simple, printable filename.")
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Publish a regular file.")
        data = os.read(fd, min(limit + 1, info.st_size))
        if len(data) != info.st_size or os.fstat(fd).st_ctime_ns != info.st_ctime_ns:
            raise ValueError("File too large or changed while being read.")
    finally:
        os.close(fd)
    if not 0 < len(data) <= limit:
        raise ValueError(f"Supply a non-empty {kind} of at most {limit} bytes.")
    if kind == "preview" and "\0" in data.decode("utf-8"):
        raise ValueError("Supply a UTF-8 text preview.")
    target = _path.with_name(f".calculation-{kind}")
    with tempfile.NamedTemporaryFile(dir=target.parent, delete_on_close=False) as out:
        if kind == "checkpoint":
            out.write(os.environ["WORKBENCH_CHECKPOINT_ID"].encode() + b"\n")
        out.write(name + b"\n" + hashlib.sha256(data).hexdigest().encode() + b"\n")
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
        os.replace(out.name, target)


def preview(path):
    """Share the latest complete UTF-8 excerpt (up to 4096 bytes) while this job runs."""
    _snapshot(path, "preview", 4096)


def checkpoint(path):
    """Save one restart file (up to 16 MiB), distinct from final outputs and progress."""
    _snapshot(path, "checkpoint", 16 * 1024**2)


def _next_case():
    """Close the previous stage. Its count must never describe a different case."""
    global _stage, _sent
    if _stage:
        _elapsed[_stage] = _elapsed.get(_stage, 0) + round(1000 * (time.monotonic() - _since))
    _stage, _sent = None, 0
    with suppress(OSError):
        _path.unlink(missing_ok=True)


def report(stage, completed=None, total=None):
    """Report actual work. Omit both counts when the denominator is unknown."""
    global _stage, _since, _sent
    now = time.monotonic()
    if stage != _stage:
        if _stage:
            _elapsed[_stage] = _elapsed.get(_stage, 0) + round(1000 * (now - _since))
        _stage, _since = stage, now
    elif (total is None or completed != total) and now - _sent < 1:
        return
    elapsed = _elapsed.copy()
    elapsed[stage] = elapsed.get(stage, 0) + round(1000 * (now - _since))
    data = dict(stage=stage, completed=completed, total=total, elapsed_ms=elapsed)
    try:
        temporary = _path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(json.dumps(data))
        temporary.replace(_path)
        _sent = now
    except OSError:
        pass  # Telemetry must not determine the scientific outcome.


def sampling(*, chains, tune, draws):
    """PyMC callback reporting completed NUTS steps, warm-up included, across all chains."""
    positions = {}
    total = int(chains * (tune + draws))

    def callback(trace, draw):
        positions[draw.chain] = int(draw.draw_idx) + 1
        report("sample", sum(positions.values()), total)

    return callback
