"""Python variant runner. Executed only inside the calculation sandbox."""

import json
import os
import sys
import time
import traceback
from pathlib import Path

from grammosaic.research.progress import _next_case


def execute(run_case):
    failures = 0
    cases = json.loads(Path("/work/cases.json").read_text())
    for position, case in enumerate(cases, 1):
        _next_case()
        try:
            marker = Path("/work/.current-case.json")
            temp = marker.with_suffix(".tmp")
            temp.write_text(json.dumps([position, len(cases), failures]))
            temp.replace(marker)
        except OSError:
            pass
        key = case["key"]
        record = Path("/work/case-status", key + ".json")
        output = Path("/work/outputs", key)
        print(f"[case {key}]", file=sys.stderr, flush=True)
        started = time.monotonic()
        record.write_text(json.dumps({"key": key, "status": "interrupted"}))
        try:
            output.mkdir()
            run_case(case["parameters"], case["seed"], output)
            status = "succeeded"
        except Exception:
            traceback.print_exc()
            failures += 1
            status = "failed"
        finally:
            os.chdir("/work")
        elapsed = round(1000 * (time.monotonic() - started))
        record.write_text(json.dumps({"key": key, "status": status, "elapsed_ms": elapsed}))
    if failures:
        raise SystemExit(1)
