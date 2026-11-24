"""Prepare a frozen full-library plan; execution is a separate explicit command."""

import argparse
import fcntl
import json
import multiprocessing
import os
import shutil
import sqlite3
import tempfile
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
from datetime import UTC, datetime
from pathlib import Path

from research_literature.preparation.chunking import COUNTER
from research_literature.preparation.parse_assets import ParseAssets, resource_path, sha256
from research_literature.preparation.prose_blocks import POLICY
from research_literature.reading.text import digest

REPO = Path(__file__).resolve().parents[2]
CODE_FILES = [
    "research_literature/commands/batch_chunking.py",
    "research_literature/reading/text.py",
    *[
        f"research_literature/preparation/{name}.py"
        for name in ("chunking", "prose_blocks", "structure", "parse_assets", "chunk_assets")
    ],
]
GIB = 1024**3


def now():
    return datetime.now(UTC).isoformat()


def write_json(path, value):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


def fingerprint():
    import pymupdf

    return {
        "files": {p: sha256(REPO / p) for p in CODE_FILES},
        "pymupdf": pymupdf.VersionBind,
        "sqlite": sqlite3.sqlite_version,
    }


def memory_available():
    fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    return int(fields["MemAvailable"].split()[0]) * 1024


def resources():
    cpus = sorted(os.sched_getaffinity(0))
    half = len(cpus) // 2
    if half < 1:
        raise ValueError("At least two available logical CPUs are required for the half-CPU rule")
    # Where Linux topology is available, avoid spreading half the threads across all physical cores.
    cores = {}
    try:
        for cpu in cpus:
            topology = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
            key = (
                (topology / "physical_package_id").read_text().strip(),
                (topology / "core_id").read_text().strip(),
            )
            cores.setdefault(key, []).append(cpu)
        chosen = sorted(cpu for key in sorted(cores)[: len(cores) // 2] for cpu in cores[key])[
            :half
        ]
    except OSError:
        chosen = []
    chosen = chosen or cpus[:half]
    available = memory_available()
    # Conservative planning estimate, not a measured peak or a memory-limit guarantee.
    workers = min(len(chosen), available // (2 * GIB))
    if workers < 1:
        raise ValueError("Less than 2 GiB available; prepare/run after releasing memory")
    return {
        "available_logical_cpus": len(cpus),
        "cpu_ids": chosen,
        "cpu_limit": len(chosen),
        "available_physical_cores": len(cores) or None,
        "workers": workers,
        "native_threads_per_process": 1,
        "available_memory_bytes": available,
        "estimated_bytes_per_worker": GIB,
        "memory_budget_fraction": 0.5,
    }


def catalogue_selection(root):
    with sqlite3.connect((root / "catalog.sqlite").resolve().as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute("""
            SELECT d.document_id,d.sha256,d.work_id,d.source_path,w.payload
            FROM documents d JOIN document_parsing_plans p ON p.document_id=d.document_id
            JOIN works w ON w.work_id=d.work_id
            WHERE p.eligibility='eligible' AND p.selection_status='active'
              AND p.file_sha256=d.sha256
        """).fetchall()
        excluded = [
            list(r)
            for r in db.execute(
                "SELECT eligibility,selection_status,count(*) FROM document_parsing_plans "
                "WHERE eligibility!='eligible' OR selection_status!='active' "
                "GROUP BY eligibility,selection_status"
            )
        ]
    return {
        r[0]: {
            "file_sha256": r[1],
            "work_id": r[2],
            "source_pdf": r[3],
            "title": json.loads(r[4]).get("title", ""),
        }
        for r in rows
    }, excluded


def verify_input(root, job):
    for key, expected in (("source_pdf", job["file_sha256"]), ("parse_json", job["parse_sha256"])):
        path = resource_path(root, job[key])
        if not path.is_file() or sha256(path) != expected:
            raise ValueError(f"Input missing or changed: {job['document_id']} {key}")
    return job["document_id"]


def prepare(root, plan_dir, output):
    root, plan_dir, output = root.resolve(), plan_dir.absolute(), output.absolute()
    if plan_dir.exists() or output.exists() or output.with_name(output.name + ".building").exists():
        raise FileExistsError("Use new preparation and output paths")
    if not output.resolve().is_relative_to(root / "chunks"):
        raise ValueError("Chunk output must be under the literature chunks directory")
    assets = ParseAssets(root)
    selected, excluded = catalogue_selection(root)
    if set(selected) != set(assets.records):
        raise ValueError("Catalogue eligible selection differs from the installed parse release")
    jobs = []
    for identity, record in assets.records.items():
        current = selected[identity]
        if any(record[k] != current[k] for k in ("file_sha256", "work_id", "source_pdf")):
            raise ValueError(f"Catalogue/source mismatch: {identity}")
        path = record["versions"][record["preferred"]] + "/document.json"
        jobs.append(
            {
                "document_id": identity,
                "file_sha256": record["file_sha256"],
                "preferred": record["preferred"],
                "tier": record["tier"],
                "pages": record["pages"],
                "source_pdf": record["source_pdf"],
                "parse_json": path,
                "parse_sha256": record["files"][path]["sha256"],
                "parse_bytes": record["files"][path]["bytes"],
                "title": current["title"],
            }
        )
    if len({j["file_sha256"] for j in jobs}) != len(jobs):
        raise ValueError("Duplicate selected PDF bytes")
    limits = resources()
    limits["workers"] = min(limits["workers"], len(jobs))
    # Read/hash inputs only. No native parsing, source-unit extraction or chunk production.
    with ThreadPoolExecutor(max_workers=min(8, limits["cpu_limit"])) as pool:
        list(pool.map(lambda j: verify_input(root, j), jobs))
    jobs.sort(key=lambda j: (-j["parse_bytes"], j["document_id"]))
    pointer = json.loads((root / "parsed/current.json").read_text())
    estimate = max(4 * GIB, sum(j["parse_bytes"] for j in jobs) * 40)
    free = shutil.disk_usage(root).free
    if free < estimate:
        raise ValueError("Insufficient free disk for conservative output estimate")
    plan = {
        "schema": 1,
        "created_at": now(),
        "status": "prepared_not_started",
        "root": str(root),
        "output": str(output),
        "policy": POLICY,
        "counter": COUNTER,
        "parse_pointer": pointer,
        "implementation": fingerprint(),
        "resources": limits,
        "estimated_output_reserve_bytes": estimate,
        "free_disk_bytes": free,
        "counts": {
            "documents": len(jobs),
            "pages": sum(j["pages"] for j in jobs),
            "preferred_refined": sum(j["preferred"] == "refined" for j in jobs),
            "preferred_raw": sum(j["preferred"] == "raw" for j in jobs),
        },
        "exclusions": excluded,
        "selection_digest": digest(selected),
        "jobs": jobs,
        "boundary": {
            "embeddings": False,
            "search_indexes": False,
            "catalogue_writes": False,
            "gpu": False,
            "external_models": False,
            "publish_pointer": False,
        },
    }
    plan["plan_id"] = digest(plan)
    plan_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=plan_dir.parent, prefix=".chunk-prepare-") as temporary:
        stage = Path(temporary) / "prepared"
        stage.mkdir()
        write_json(stage / "plan.json", plan)
        stage.rename(plan_dir)
    return plan


def load_plan(path):
    plan = json.loads(path.read_text())
    identity = plan.pop("plan_id")
    if digest(plan) != identity:
        raise ValueError("Preparation plan checksum mismatch")
    plan["plan_id"] = identity
    implementation = fingerprint()
    if plan["implementation"] != implementation:
        amendment_path = path.with_name("implementation-amendment.json")
        amendment = json.loads(amendment_path.read_text()) if amendment_path.exists() else {}
        if not (
            amendment.get("plan_id") == identity
            and amendment.get("original") == plan["implementation"]
            and amendment.get("replacement") == implementation
            and amendment.get("completed_outputs_unchanged") is True
            and amendment.get("reason")
        ):
            raise ValueError("Implementation changed; prepare a new plan before execution")
    if plan["policy"] != POLICY:
        raise ValueError("Chunk policy changed; prepare a new plan before execution")
    root = Path(plan["root"])
    if json.loads((root / "parsed/current.json").read_text()) != plan["parse_pointer"]:
        raise ValueError("Selected parse release changed")
    # Construction validates the actual selected manifest checksum too.
    ParseAssets(root)
    if digest(catalogue_selection(root)[0]) != plan["selection_digest"]:
        raise ValueError("Catalogue selection or bibliographic snapshot changed")
    return plan


def worker_init(cpus):
    os.sched_setaffinity(0, cpus)
    for name in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ):
        os.environ[name] = "1"


def completed_job(directory, job, plan_id, *, deep=False):
    record = json.loads((directory / "record.json").read_text())
    if (
        record["plan_id"] != plan_id
        or record["document_id"] != job["document_id"]
        or record["parse_sha256"] != job["parse_sha256"]
        or record["file_sha256"] != job["file_sha256"]
        or sha256(directory / "chunks.sqlite") != record["sqlite_sha256"]
    ):
        raise ValueError("Completed shard identity/checksum mismatch")
    if deep:
        from research_literature.preparation.chunk_assets import verify_shard

        verify_shard(directory / "chunks.sqlite", job["document_id"], plan_id)
    return record


def execute_job(root_text, stage_text, job, plan_id):
    import pymupdf

    from research_literature.preparation.chunk_assets import write_shard
    from research_literature.preparation.chunking import source_units
    from research_literature.preparation.prose_blocks import prose_blocks

    root, stage = Path(root_text), Path(stage_text)
    final = stage / "documents" / job["file_sha256"]
    if final.exists():
        return completed_job(final, job, plan_id)
    verify_input(root, job)
    assets = ParseAssets(root)
    record = assets.get(job["document_id"])
    with pymupdf.open(resource_path(root, job["source_pdf"])) as pdf:
        # External/action bookmarks have no physical page (PyMuPDF returns -1).
        # Preserve valid entry order/levels; never invent a destination for a link.
        outline = [row for row in pdf.get_toc() if row[2] > 0]
    parsed = assets.read(job["document_id"])
    review = None
    if record["preferred"] == "refined":
        path = resource_path(root, record["versions"]["refined"] + "/heading-review.json")
        if not path.is_file():
            raise ValueError(f"Selected refinement lacks heading review: {job['document_id']}")
        review = json.loads(path.read_text())
    units, structure = source_units(parsed, record, job["parse_sha256"], outline, review)
    blocks = prose_blocks(units)
    final.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=stage / "partials", prefix=job["file_sha256"][:12]
    ) as temp:
        work = Path(temp) / "document"
        work.mkdir()
        stats = write_shard(
            work / "chunks.sqlite",
            {
                "asset": record,
                "title": job["title"],
                "plan_id": plan_id,
                "structure": structure,
            },
            units,
            blocks,
        )
        result = {
            "document_id": job["document_id"],
            "plan_id": plan_id,
            "file_sha256": job["file_sha256"],
            "parse_sha256": job["parse_sha256"],
            "preferred": job["preferred"],
            "policy": POLICY,
            "sqlite_sha256": sha256(work / "chunks.sqlite"),
            "counts": stats,
            "relative_path": f"documents/{job['file_sha256']}/chunks.sqlite",
            "worker_cpu_ids": sorted(os.sched_getaffinity(0)),
        }
        write_json(work / "record.json", result)
        work.rename(final)
    return result


def run(plan_path, *, workers=None, retry_failed=False):
    plan = load_plan(plan_path)
    root, output = Path(plan["root"]), Path(plan["output"])
    stage = output.with_name(output.name + ".building")
    if output.exists():
        raise FileExistsError("Completed output already exists")
    available = resources()
    cpus = sorted(set(plan["resources"]["cpu_ids"]) & os.sched_getaffinity(0))
    cpus = cpus[: available["cpu_limit"]]
    cap = min(len(cpus), plan["resources"]["workers"], available["workers"])
    workers = cap if workers is None else workers
    if workers < 1 or workers > cap:
        raise ValueError(f"Workers must be between 1 and {cap}")
    stage.mkdir(parents=True, exist_ok=True)
    (stage / "partials").mkdir(exist_ok=True)
    with (stage / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state_path = stage / "status.json"
        if state_path.exists():
            state = json.loads(state_path.read_text())
            if state["plan_id"] != plan["plan_id"]:
                raise ValueError("Output stage belongs to another plan")
            if state["errors"] and not retry_failed:
                raise ValueError("Inspect failures and use --retry-failed for a deliberate retry")
        else:
            state = {"plan_id": plan["plan_id"], "errors": {}, "completed": {}}
        # No trust in an interrupted status ledger: validate atomic per-document receipts.
        state["completed"] = {}
        for job in plan["jobs"]:
            directory = stage / "documents" / job["file_sha256"]
            if directory.exists():
                state["completed"][job["document_id"]] = completed_job(
                    directory, job, plan["plan_id"]
                )
        if retry_failed:
            state["errors"] = {}
        todo = iter(j for j in plan["jobs"] if j["document_id"] not in state["completed"])
        state.update(status="running", workers=workers, cpu_ids=cpus, started_at=now())
        write_json(state_path, state)
        original_cpus = os.sched_getaffinity(0)
        os.sched_setaffinity(0, cpus)  # The controller and all workers share the hard half-CPU set.
        pending, exhausted = {}, False
        try:
            with ProcessPoolExecutor(
                max_workers=workers,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=worker_init,
                initargs=(cpus,),
            ) as pool:
                while pending or not exhausted:
                    stop = (stage / "STOP").exists() or bool(state["errors"])
                    while not stop and not exhausted and len(pending) < workers:
                        job = next(todo, None)
                        if job is None:
                            exhausted = True
                            break
                        future = pool.submit(
                            execute_job, str(root), str(stage), job, plan["plan_id"]
                        )
                        pending[future] = job
                    if not pending:
                        break
                    done, _ = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
                    for future in done:
                        job = pending.pop(future)
                        try:
                            state["completed"][job["document_id"]] = future.result()
                        except Exception as exc:
                            state["errors"][job["document_id"]] = f"{type(exc).__name__}: {exc}"
                        with (stage / "events.jsonl").open("a") as events:
                            events.write(
                                json.dumps(
                                    {
                                        "at": now(),
                                        "document_id": job["document_id"],
                                        "status": "failed"
                                        if job["document_id"] in state["errors"]
                                        else "complete",
                                        "error": state["errors"].get(job["document_id"]),
                                    }
                                )
                                + "\n"
                            )
                    if done:
                        state["updated_at"] = now()
                        write_json(state_path, state)
        finally:
            os.sched_setaffinity(0, original_cpus)
        complete = len(state["completed"]) == len(plan["jobs"]) and not state["errors"]
        state["status"] = (
            "ready_to_finalize" if complete else "failed" if state["errors"] else "stopped"
        )
        write_json(state_path, state)
    return state


def finalize(plan_path):
    plan = load_plan(plan_path)
    output = Path(plan["output"])
    stage = output.with_name(output.name + ".building")
    if output.exists():
        raise FileExistsError(output)
    with (stage / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads((stage / "status.json").read_text())
        if state["status"] != "ready_to_finalize" or state["plan_id"] != plan["plan_id"]:
            raise ValueError("Batch not completely ready")
        records = []
        for job in plan["jobs"]:
            verify_input(Path(plan["root"]), job)
            records.append(
                completed_job(
                    stage / "documents" / job["file_sha256"], job, plan["plan_id"], deep=True
                )
            )
        if any((stage / "partials").iterdir()):
            raise ValueError("Interrupted partials remain; archive them before finalizing")
        write_json(
            stage / "manifest.json",
            {
                "status": "complete_not_selected",
                "policy": POLICY,
                "plan_id": plan["plan_id"],
                "documents": records,
                "boundary": plan["boundary"],
            },
        )
        write_json(stage / "plan.json", plan)
        stage.rename(output)
    return {"output": str(output), "documents": len(records), "current_pointer_changed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("root", type=Path)
    prep.add_argument("plan_directory", type=Path)
    prep.add_argument("output", type=Path)
    execute = commands.add_parser("run")
    execute.add_argument("plan", type=Path)
    execute.add_argument("--workers", type=int)
    execute.add_argument("--retry-failed", action="store_true")
    finish = commands.add_parser("finalize")
    finish.add_argument("plan", type=Path)
    if (args := parser.parse_args()).command == "prepare":
        plan = prepare(args.root, args.plan_directory, args.output)
        print(
            json.dumps({k: plan[k] for k in ("status", "counts", "resources", "plan_id")}, indent=2)
        )
    elif args.command == "run":
        state = run(args.plan, workers=args.workers, retry_failed=args.retry_failed)
        print(
            json.dumps(
                {
                    "status": state["status"],
                    "completed": len(state["completed"]),
                    "errors": state["errors"],
                },
                indent=2,
            )
        )
    else:
        print(json.dumps(finalize(args.plan), indent=2))


if __name__ == "__main__":
    main()
