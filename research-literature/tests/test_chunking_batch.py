"""Full-run machinery uses only tiny synthetic resources; never execute the production plan."""

import json
import os
import sqlite3

import pymupdf
import pytest

from research_literature.commands import batch_chunking as batch
from research_literature.preparation.chunk_assets import verify_shard
from research_literature.preparation.parse_assets import sha256


def library(tmp_path):
    root = tmp_path / "library"
    (root / "documents").mkdir(parents=True)
    records = []
    for i in range(2):
        pdf_path = root / f"documents/source{i}.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((30, 30), f"Synthetic source {i}")
            pdf.set_toc([[1, "1. Methods", 1], [1, "External publisher link", -1]])
            pdf.save(pdf_path)
        raw = f"parsed/synthetic/doc{i}/raw"
        (root / raw).mkdir(parents=True)
        parsed = {
            "pages": [
                {
                    "page_idx": 0,
                    "blocks": [
                        {"index": 0, "type": "paragraph_title", "content": "1. Methods"},
                        {
                            "index": 1,
                            "type": "text",
                            "content": f"Source {i} discusses sampling choices.",
                        },
                        {"index": 2, "type": "code", "content": "context_only_code"},
                    ],
                }
            ]
        }
        relative = raw + "/document.json"
        (root / relative).write_text(json.dumps(parsed))
        records.append(
            {
                "document_id": f"doc{i}",
                "work_id": f"work{i}",
                "file_sha256": sha256(pdf_path),
                "source_pdf": f"documents/source{i}.pdf",
                "preferred": "raw",
                "tier": "standard",
                "pages": 1,
                "versions": {"raw": raw},
                "files": {
                    relative: {
                        "sha256": sha256(root / relative),
                        "bytes": (root / relative).stat().st_size,
                    }
                },
                "limitations": [],
            }
        )
    manifest = root / "parsed/manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "documents": records}))
    (root / "parsed/current.json").write_text(
        json.dumps(
            {
                "manifest": "parsed/manifest.json",
                "sha256": sha256(manifest),
            }
        )
    )
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.executescript("""
            CREATE TABLE documents(document_id,sha256,work_id,source_path);
            CREATE TABLE document_parsing_plans(
                document_id,file_sha256,eligibility,selection_status);
            CREATE TABLE works(work_id,payload);
        """)
        for r in records:
            db.execute(
                "INSERT INTO documents VALUES (?,?,?,?)",
                (
                    r["document_id"],
                    r["file_sha256"],
                    r["work_id"],
                    r["source_pdf"],
                ),
            )
            db.execute(
                "INSERT INTO document_parsing_plans VALUES (?,?,?,?)",
                (
                    r["document_id"],
                    r["file_sha256"],
                    "eligible",
                    "active",
                ),
            )
            db.execute(
                "INSERT INTO works VALUES (?,?)", (r["work_id"], '{"title":"Synthetic source"}')
            )
        db.execute("INSERT INTO document_parsing_plans VALUES ('held','unused','hold','active')")
    return root


def make_plan(tmp_path):
    root = library(tmp_path)
    plan_dir, output = tmp_path / "plan", root / "chunks/test"
    plan = batch.prepare(root, plan_dir, output)
    return root, plan_dir / "plan.json", output, plan


def test_prepare_hashes_inputs_but_never_creates_or_dispatches_chunks(tmp_path, monkeypatch):
    monkeypatch.setattr(
        batch, "execute_job", lambda *args: pytest.fail("Preparation dispatched work")
    )
    root, path, output, plan = make_plan(tmp_path)
    assert plan["status"] == "prepared_not_started"
    assert plan["counts"]["documents"] == 2 and plan["exclusions"] == [["hold", "active", 1]]
    assert not output.exists() and not output.with_name(output.name + ".building").exists()
    assert not list(root.rglob("chunks.sqlite"))
    assert batch.load_plan(path)["plan_id"] == plan["plan_id"]
    changed = json.loads(path.read_text())
    changed["resources"]["workers"] += 1
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="checksum"):
        batch.load_plan(path)


@pytest.mark.parametrize(
    ("cores", "expected"),
    [
        (list(range(8)), [0, 1, 2, 3]),
        ([0, 1, 2, 3, 0, 1, 2, 3], [0, 1, 4, 5]),
    ],
)
def test_resource_plan_caps_half_cpus_and_conservatively_limits_memory(
    monkeypatch, tmp_path, cores, expected
):
    # Synthetic CPU affinity must use matching topology, independent of the host's core IDs.
    for cpu, core in enumerate(cores):
        topology = tmp_path / f"sys/devices/system/cpu/cpu{cpu}/topology"
        topology.mkdir(parents=True)
        (topology / "physical_package_id").write_text("0")
        (topology / "core_id").write_text(str(core))
    monkeypatch.setattr(batch, "Path", lambda path: tmp_path / path.lstrip("/"))
    monkeypatch.setattr(batch.os, "sched_getaffinity", lambda pid: set(range(8)))
    monkeypatch.setattr(batch, "memory_available", lambda: 6 * batch.GIB)
    r = batch.resources()
    assert r["cpu_ids"] == expected and r["cpu_limit"] == 4 and r["workers"] == 3


def test_parallel_resume_and_finalization_on_synthetic_documents(tmp_path):
    root, path, output, plan = make_plan(tmp_path)
    affinity = os.sched_getaffinity(0)
    state = batch.run(path, workers=min(2, plan["resources"]["workers"]))
    assert os.sched_getaffinity(0) == affinity
    assert state["status"] == "ready_to_finalize" and len(state["completed"]) == 2
    assert all(
        set(record["worker_cpu_ids"]) <= set(plan["resources"]["cpu_ids"])
        for record in state["completed"].values()
    )
    stage = output.with_name(output.name + ".building")
    mtimes = {p: p.stat().st_mtime_ns for p in stage.rglob("chunks.sqlite")}
    assert batch.run(path, workers=1)["status"] == "ready_to_finalize"
    assert mtimes == {p: p.stat().st_mtime_ns for p in stage.rglob("chunks.sqlite")}
    # One independent serial execution has identical source/chunk bytes.
    serial = tmp_path / "serial"
    (serial / "partials").mkdir(parents=True)
    job = plan["jobs"][0]
    record = batch.execute_job(str(root), str(serial), job, plan["plan_id"])
    assert record["sqlite_sha256"] == state["completed"][job["document_id"]]["sqlite_sha256"]
    assert batch.finalize(path)["documents"] == 2
    assert not (root / "chunks/current.json").exists()
    for job in plan["jobs"]:
        shard = output / "documents" / job["file_sha256"] / "chunks.sqlite"
        assert verify_shard(shard, job["document_id"], plan["plan_id"])


def test_stop_before_dispatch_and_failed_source_retry(tmp_path):
    root, path, output, plan = make_plan(tmp_path)
    stage = output.with_name(output.name + ".building")
    stage.mkdir(parents=True)
    stop = stage / "STOP"
    stop.touch()
    state = batch.run(path, workers=1)
    assert state["status"] == "stopped" and not state["completed"]
    stop.unlink()
    job = plan["jobs"][0]
    original = root / job["parse_json"]
    saved = original.read_bytes()
    original.write_text("Changed after preparation")
    state = batch.run(path, workers=1)
    assert state["status"] == "failed" and len(state["errors"]) == 1
    assert not state["completed"]
    with pytest.raises(ValueError, match="not completely ready"):
        batch.finalize(path)
    original.write_bytes(saved)
    with pytest.raises(ValueError, match="retry-failed"):
        batch.run(path, workers=1)
    assert batch.run(path, workers=1, retry_failed=True)["status"] == "ready_to_finalize"


def test_changed_code_and_corrupt_completed_shard_refused(tmp_path, monkeypatch):
    _, path, output, plan = make_plan(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(batch, "fingerprint", lambda: {"changed": True})
        with pytest.raises(ValueError, match="Implementation changed"):
            batch.load_plan(path)
    batch.run(path, workers=1)
    stage = output.with_name(output.name + ".building")
    shard = stage / "documents" / plan["jobs"][0]["file_sha256"] / "chunks.sqlite"
    shard.write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        batch.run(path, workers=1)


def test_active_lock_and_excess_workers_prevent_dispatch(tmp_path):
    import fcntl

    _, path, output, plan = make_plan(tmp_path)
    with pytest.raises(ValueError, match="Workers must"):
        batch.run(path, workers=plan["resources"]["cpu_limit"] + 1)
    stage = output.with_name(output.name + ".building")
    stage.mkdir(parents=True)
    with (stage / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            batch.run(path, workers=1)
    assert not list(stage.rglob("chunks.sqlite"))


def test_explicit_implementation_amendment_binds_exact_versions(tmp_path, monkeypatch):
    _, path, _, plan = make_plan(tmp_path)
    replacement = {"repair": "external bookmarks"}
    monkeypatch.setattr(batch, "fingerprint", lambda: replacement)
    amendment = {
        "plan_id": plan["plan_id"],
        "original": plan["implementation"],
        "replacement": replacement,
        "completed_outputs_unchanged": True,
        "reason": "Verified unchanged output semantics for completed shards",
    }
    target = path.with_name("implementation-amendment.json")
    target.write_text(json.dumps(amendment))
    assert batch.load_plan(path)["plan_id"] == plan["plan_id"]
    for field, invalid in [
        ("plan_id", "wrong"),
        ("original", {}),
        ("replacement", {}),
        ("completed_outputs_unchanged", False),
    ]:
        target.write_text(json.dumps({**amendment, field: invalid}))
        with pytest.raises(ValueError, match="Implementation changed"):
            batch.load_plan(path)
