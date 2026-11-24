"""Detached fixed-tier queue supervisor; restart after isolated file failure, never retry it."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from research_literature.preparation.files import write_json


def run(args):
    lane = args.run / args.tier
    lane.mkdir(parents=True, exist_ok=False)
    artifacts = args.artifacts / args.tier
    artifacts.mkdir(parents=True, exist_ok=False)
    files = [
        x
        for x in json.loads((args.run / "manifest.json").read_text())["files"]
        if x["tier"] == args.tier
    ]
    done, failures = [], []
    attempts = 0
    no_progress = 0

    def status(state):
        write_json(
            lane / "status.json",
            {
                "state": state,
                "tier": args.tier,
                "total": len(files),
                "complete": done,
                "failed": failures,
                "remaining": len(files) - len(done) - len(failures),
                "attempts": attempts,
            },
        )

    status("starting")
    while len(done) + len(failures) < len(files):
        if (lane / "STOP").exists():
            status("stopped")
            return 130
        seen = set(done) | {x["document_id"] for x in failures}
        pending = [x for x in files if x["document_id"] not in seen]
        attempts += 1
        manifest = lane / f"attempt-{attempts:04d}.json"
        write_json(manifest, {"files": pending})
        attempt = lane / f"attempt-{attempts:04d}"
        status("running")
        cmd = [
            sys.executable,
            *(
                [str(args.runner)]
                if args.runner
                else ["-m", "research_literature.commands.mineru_runner"]
            ),
            "monitor",
            str(manifest),
            str(attempt),
            "--tier",
            args.tier,
            "--gpu",
            str(args.gpu),
            "--vulkan-gpu",
            str(args.vulkan_gpu),
            "--cpus",
            args.cpus,
            "--max-rss-gib",
            "18",
            "--min-available-gib",
            "8",
        ]
        if not args.runner:
            cmd.extend(["--python", str(getattr(args, "python", sys.executable))])
        with (lane / f"attempt-{attempts:04d}-supervisor.log").open("w") as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log)
            moved = set()
            while True:
                code = proc.poll()
                for marker in attempt.glob("*/complete.json"):
                    folder = marker.parent
                    identity = json.loads((folder / "input.json").read_text())["document_id"]
                    if identity not in moved:
                        folder.rename(artifacts / folder.name)
                        moved.add(identity)
                        done.append(identity)
                        status("running")
                if code is not None:
                    break
                if (lane / "STOP").exists() and attempt.exists():
                    (attempt / "STOP").touch()
                time.sleep(5)
        if (lane / "STOP").exists():
            status("stopped")
            return 130
        if code == 0:
            if len(moved) != len(pending):
                status("blocked_missing_outputs")
                return 1
            continue
        reason = "parser_failure"
        if (attempt / "resource-stop.json").exists():
            reason = json.loads((attempt / "resource-stop.json").read_text())["reason"]
        if reason == "host_memory_pressure":
            status("blocked_host_memory_pressure")
            return 1
        activity = (
            json.loads((attempt / "activity.json").read_text())
            if (attempt / "activity.json").exists()
            else {}
        )
        failed_id = activity.get("document_id")
        if failed_id is None or failed_id in done:
            status("blocked_startup_or_supervisor_failure")
            return 1
        failures.append(
            {"document_id": failed_id, "reason": reason, "attempt": str(attempt), "exit_code": code}
        )
        no_progress = 0 if moved else no_progress + 1
        if no_progress >= 3:
            status("blocked_three_attempts_without_completed_document")
            return 1
    status("complete_with_failures" if failures else "complete")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("artifacts", type=Path)
    p.add_argument("--runner", type=Path)
    p.add_argument("--python", type=Path, default=Path(sys.executable))
    p.add_argument("--tier", choices=["standard", "advanced"], required=True)
    p.add_argument("--gpu", type=int, required=True)
    p.add_argument("--vulkan-gpu", type=int, required=True)
    p.add_argument("--cpus", required=True)
    args = p.parse_args()
    raise SystemExit(run(args))
