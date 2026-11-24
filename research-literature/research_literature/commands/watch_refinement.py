"""Poll completed immutable parses and dispatch non-overlapping paid refinement batches."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def discover(stage, expected, claimed):
    selected = []
    for marker in sorted(stage.glob("**/complete.json")):
        source = marker.parent
        info = json.loads((source / "input.json").read_text())
        identity = info["document_id"]
        if identity in claimed:
            continue
        entry = expected.get(identity)
        if not entry or info["sha256"] != entry["sha256"] or info["tier"] != "advanced":
            raise ValueError("Unexpected source identity: " + identity)
        raw = (source / "document.json").read_bytes()
        document = json.loads(raw)
        if not document.get("is_full_document") or len(document["pages"]) != entry["pages"]:
            raise ValueError("Incomplete page coverage: " + identity)
        if any(e["document_id"] == identity for e in selected):
            raise ValueError("Duplicate completed source: " + identity)
        selected.append(
            {
                "document_id": identity,
                "source": str(source.resolve()),
                "document_sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    return selected


def main(args):
    args.run.mkdir(parents=True, exist_ok=True)
    lock = (args.run / "watch.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    state_path = args.run / "state.json"
    state = (
        json.loads(state_path.read_text())
        if state_path.exists()
        else {"claimed": [], "batches": []}
    )
    # A crash during a paid request must not silently replay the batch.
    if any(b["state"] == "running" for b in state["batches"]):
        raise RuntimeError("Unfinished batch requires explicit reconciliation before restart")
    if any(b["state"] != "complete" for b in state["batches"]):
        raise RuntimeError("Failed batch requires explicit recovery before restart")
    if args.monitor:
        spec = importlib.util.spec_from_file_location("parse_monitor", args.monitor)
        monitor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(monitor)
        check_health = monitor.check
    else:
        from research_literature.commands.parse_health import check

        def check_health():
            return check(args.parse_run or args.manifest.parent)

    expected = {e["document_id"]: e for e in json.loads(args.manifest.read_text())["files"]}
    initial = json.loads(args.initial_sources.read_text())["files"] if args.initial_sources else []
    selection = json.loads(args.selection_baseline.read_text()) if args.selection_baseline else None

    def publish_selection():
        if selection is not None:
            from research_literature.preparation.advanced_selection import publish

            ready, pending = publish(
                args.literature_root.resolve(), selection, state, args.selection_target.resolve()
            )
            write(args.run / "selection-status.json", {"ready": ready, "pending": pending})

    publish_selection()
    process = None
    active_log = None
    next_check = 0
    while True:
        if process is not None and process.poll() is not None:
            batch = state["batches"][-1]
            report = Path(batch["run"]) / "status.json"
            status = json.loads(report.read_text()) if report.exists() else {}
            batch["state"] = (
                "complete"
                if process.returncode == 0 and status.get("state") == "complete"
                else "failed"
            )
            write(state_path, state)
            active_log.close()
            process = None
            publish_selection()
            usage_path = Path(batch["run"]) / "usage.json"
            usage = json.loads(usage_path.read_text()) if usage_path.exists() else {}
            if usage.get("warnings"):
                write(
                    args.run / "attention.json",
                    {"reason": "unusual_token_usage", "batch": batch["name"]},
                )
                return 1
            if batch["state"] == "failed":
                write(
                    args.run / "attention.json",
                    {"reason": "refinement_batch_failed", "batch": batch},
                )
                return 1
        if (args.run / "STOP").exists():
            if process is not None:
                (Path(state["batches"][-1]["run"]) / "STOP").touch()
            else:
                return 0
        if time.monotonic() >= next_check:
            health = check_health()
            health["refinement_running"] = process is not None
            write(args.run / "health-latest.json", health)
            with (args.run / "checks.jsonl").open("a") as log:
                log.write(json.dumps(health) + "\n")
            next_check = time.monotonic() + args.interval
            if health["alerts"]:
                write(
                    args.run / "attention.json",
                    {"reason": "parse_health_alert", "alerts": health["alerts"]},
                )
            elif process is None and not (args.run / "STOP").exists():
                entries = discover(args.stage, expected, set(state["claimed"]))
                for entry in initial:
                    if entry["document_id"] in state["claimed"]:
                        continue
                    source = Path(entry["source"])
                    info = json.loads((source / "input.json").read_text())
                    raw = (source / "document.json").read_bytes()
                    document = json.loads(raw)
                    expected_entry = expected[entry["document_id"]]
                    if (
                        info["tier"] != "advanced"
                        or info["sha256"] != expected_entry["sha256"]
                        or not document["is_full_document"]
                        or len(document["pages"]) != expected_entry["pages"]
                    ):
                        raise ValueError("Invalid initial advanced source")
                    entries.append({**entry, "document_sha256": hashlib.sha256(raw).hexdigest()})
                if entries:
                    name = f"batch-{len(state['batches']) + 1:04d}"
                    manifest = args.run / (name + ".json")
                    write(
                        manifest,
                        {
                            "total_documents": len(entries),
                            "files": entries,
                            "reused_or_not_applicable": [],
                        },
                    )
                    run = args.run / name
                    output = args.output / name
                    state["claimed"].extend(e["document_id"] for e in entries)
                    state["batches"].append(
                        {
                            "name": name,
                            "run": str(run),
                            "output": str(output),
                            "state": "running",
                            "count": len(entries),
                        }
                    )
                    write(state_path, state)  # Durable claim precedes any provider call.
                    active_log = (args.run / (name + ".log")).open("w")
                    process = subprocess.Popen(
                        [
                            sys.executable,
                            *(
                                [str(args.runner)]
                                if args.runner
                                else ["-m", "research_literature.commands.batch_refine_mineru"]
                            ),
                            str(manifest),
                            str(run),
                            str(output),
                        ],
                        stdout=active_log,
                        stderr=active_log,
                    )
                elif health["all_succeeded"] and len(state["claimed"]) == len(expected):
                    write(
                        args.run / "complete.json",
                        {"documents": len(expected), "batches": len(state["batches"])},
                    )
                    return 0
            if health["all_lanes_terminal"] and process is None:
                write(
                    args.run / "attention.json",
                    {"reason": "parse_terminal_without_all_refinements", "health": health},
                )
                return 1
        time.sleep(2)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ["run", "stage", "output", "manifest"]:
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--monitor", type=Path)
    p.add_argument("--runner", type=Path)
    p.add_argument("--parse-run", type=Path)
    p.add_argument("--interval", type=int, default=1800)
    for name in ["initial-sources", "selection-baseline", "selection-target", "literature-root"]:
        p.add_argument("--" + name, type=Path)
    raise SystemExit(main(p.parse_args()))
