"""Optional, data-free progress from inside a Python sandbox. No network, DB or model."""

import json
import os
import time
from contextlib import suppress
from pathlib import Path

_path = Path("/work/.calculation-progress.json")
_stage = None
_since = 0
_sent = 0
_elapsed = {}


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
