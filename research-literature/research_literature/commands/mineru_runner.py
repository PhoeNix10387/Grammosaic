"""Run a fixed-tier local MinerU lane with resource and interruption evidence."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from research_literature.preparation.files import write_json


def stop_tree(process):
    import psutil

    try:
        children = psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:
        children = []
    # Dedicated process group plus explicitly tracked children (some engines start their own group).
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    for child in children:
        with contextlib.suppress(psutil.NoSuchProcess):
            child.terminate()
    _, alive = psutil.wait_procs(children, timeout=5)
    for child in alive:
        with contextlib.suppress(psutil.NoSuchProcess):
            child.kill()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def worker(manifest, tier, output):
    from importlib.metadata import version

    import torch
    from mineru.config import config
    from mineru.parser import MinerUParser
    from mineru.parser.writer import FileBasedDataWriter

    if version("mineru") != "4.0.7" or not torch.cuda.is_available():
        raise RuntimeError("Expected MinerU 4.0.7 and CUDA; CPU fallback is disabled")
    if config.llm_aided.features.title_leveling or (
        config.llm_aided.features.cross_page_table_cell_merge
    ):
        raise RuntimeError("External LLM postprocessing must remain disabled")
    from research_literature.commands.mineru_runtime import install_utf8_retry

    if config.model.source != "local":
        raise RuntimeError("MinerU model.source=local is required")
    if config.model.small_backend != "torch" or config.model.vlm.engine != "llama-cpp":
        raise RuntimeError("Explicit Torch and llama-cpp backends are required")
    if config.model.vlm.server_url:
        raise RuntimeError("Remote VLM servers are disabled")
    install_utf8_retry()
    torch.set_num_threads(8)
    parser = MinerUParser(tier=tier, parse_mode="txt", image_analysis=False)
    for entry in json.loads(manifest.read_text())["files"]:
        if entry["tier"] != tier:
            continue
        if (output / "STOP").exists():
            raise RuntimeError("Stopped by operator")
        target = output / entry["document_id"].replace(":", "_")
        target.mkdir(exist_ok=False)
        start = time.monotonic()
        write_json(
            output / "activity.json", {"document_id": entry["document_id"], "state": "running"}
        )
        try:
            source = Path(entry["pdf"])
            with source.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                    raise ValueError("Source hash changed")
            write_json(
                target / "input.json",
                entry
                | {
                    "parse_mode": "txt",
                    "page_range": "",
                    "image_analysis": False,
                    "mineru": "4.0.7",
                    "manifest": str(manifest),
                },
            )
            os.environ["MINERU_UTF8_EVIDENCE"] = str(target / "utf8-recovery")
            result = parser.parse(source)
            result.save(FileBasedDataWriter(str(target)))
            (target / "middle_json.json").rename(target / "document.json")
            (target / "markdown.md").rename(target / "document.md")
            write_json(target / "complete.json", {"seconds": time.monotonic() - start})
        except BaseException as exc:
            write_json(target / "failed.json", {"type": type(exc).__name__, "message": str(exc)})
            raise  # Stop this lane; do not silently continue after a failure.
    write_json(output / "activity.json", {"state": "complete"})


def monitor(args):
    import psutil

    if args.vulkan_gpu is None:
        raise ValueError("Explicit UUID-verified Vulkan device mapping is required")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    cpus = [int(v) for v in args.cpus.split(",")]
    os.sched_setaffinity(0, cpus)
    env = dict(
        os.environ,
        CUDA_VISIBLE_DEVICES=str(args.gpu),
        GGML_VK_VISIBLE_DEVICES=str(args.vulkan_gpu),
        OMP_NUM_THREADS="8",
        MKL_NUM_THREADS="8",
        OPENBLAS_NUM_THREADS="8",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        MINERU_HOME=str(output / "mineru-home"),
    )
    write_json(
        output / "resources-config.json",
        {
            "gpu": args.gpu,
            "vulkan_gpu": args.vulkan_gpu,
            "cpu_affinity": cpus,
            "threads": 8,
            "tier": args.tier,
            "rss_note": "Process-tree RSS sum may count shared pages repeatedly",
            "gpu_note": "Whole physical-device memory, not exclusive allocator peak",
        },
    )
    start = time.monotonic()
    with (output / "parser.log").open("w") as log, (output / "resources.jsonl").open("w") as trace:
        proc = subprocess.Popen(
            [
                str(args.python.absolute()),
                "-m",
                "research_literature.commands.mineru_runner",
                "worker",
                str(args.manifest.resolve()),
                str(output),
                "--tier",
                args.tier,
                "--gpu",
                str(args.gpu),
                "--vulkan-gpu",
                str(args.vulkan_gpu),
                "--cpus",
                args.cpus,
            ],
            env=env,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
        try:
            while proc.poll() is None:
                rss = 0
                try:
                    parent = psutil.Process(proc.pid)
                    for child in [parent, *parent.children(recursive=True)]:
                        with contextlib.suppress(psutil.NoSuchProcess):
                            rss += child.memory_info().rss
                except psutil.NoSuchProcess:
                    pass
                query = subprocess.check_output(
                    [
                        "nvidia-smi",
                        "-i",
                        str(args.gpu),
                        "--query-gpu=memory.used,utilization.gpu",
                        "--format=csv,noheader,nounits",
                    ],
                    text=True,
                )
                memory, utilization = [int(v.strip()) for v in query.strip().split(",")]
                activity = (
                    json.loads((output / "activity.json").read_text())
                    if (output / "activity.json").exists()
                    else {"state": "loading"}
                )
                trace.write(
                    json.dumps(
                        {
                            "seconds": time.monotonic() - start,
                            "rss_bytes": rss,
                            "gpu_used_mib": memory,
                            "gpu_utilization": utilization,
                            "activity": activity,
                        }
                    )
                    + "\n"
                )
                trace.flush()
                if args.max_rss_gib and rss > args.max_rss_gib * 1024**3:
                    write_json(output / "resource-stop.json", {"reason": "worker_rss_limit"})
                    stop_tree(proc)
                    raise RuntimeError("Worker memory limit reached")
                if args.min_available_gib and psutil.virtual_memory().available < (
                    args.min_available_gib * 1024**3
                ):
                    write_json(output / "resource-stop.json", {"reason": "host_memory_pressure"})
                    stop_tree(proc)
                    raise RuntimeError("Host memory pressure")
                if (output / "STOP").exists():
                    write_json(output / "resource-stop.json", {"reason": "operator_stop"})
                    stop_tree(proc)
                    raise RuntimeError("Stopped by operator")
                time.sleep(2)
        except BaseException:
            stop_tree(proc)
            raise
        finally:
            write_json(
                output / "profile.json",
                {"seconds": time.monotonic() - start, "exit_code": proc.poll()},
            )
    return proc.returncode


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["worker", "monitor"])
    p.add_argument("manifest", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--tier", required=True, choices=["advanced", "standard"])
    p.add_argument("--python", type=Path, default=Path(sys.executable))
    p.add_argument("--gpu", type=int, required=True)
    p.add_argument("--vulkan-gpu", type=int, required=True)
    p.add_argument("--cpus", required=True)
    p.add_argument("--max-rss-gib", type=float, default=0)
    p.add_argument("--min-available-gib", type=float, default=0)
    args = p.parse_args()
    if args.mode == "worker":
        worker(args.manifest, args.tier, args.output)
    else:
        raise SystemExit(monitor(args))
