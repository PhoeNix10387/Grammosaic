"""Real owned SQLite/HTTP memory CAS; frozen source fixtures, no provider or fitting."""

# ruff: noqa: F401,F811
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.app.research.memory_contracts import MemoryCorrection
from grammosaic.errors import ConflictError
from grammosaic.storage.workspace import ArtifactRow, MemoryRow, ResearchRecord, TaskRow
from tests.fixtures.assistant.actions import action_lab, clients
from tests.fixtures.workspace import op


@pytest.fixture
def current(action_lab):
    o = action_lab
    o.task_id = "memory-source-task"
    o.ref = "result:sample-selection"
    o.entry_id = f"task:{o.task_id}:claim:0"
    o.source = {
        "input": o.research,
        "result": {
            "claims": [
                {
                    "text": "The original sample is restricted to the selected observations.",
                    "basis": "inference",
                    "evidence_refs": [o.ref],
                }
            ]
        },
        "citation_locations": {
            o.ref: [
                {"kind": "code", "id": "run", "artifact_name": "results.csv", "row_indices": [1]}
            ]
        },
    }
    with o.service.database.session() as s:
        s.add(
            TaskRow(
                id=o.task_id,
                research_id=o.research["id"],
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload=o.source,
            )
        )
        s.flush()
        s.add(
            ArtifactRow(
                task_id=o.task_id,
                ref=o.ref,
                payload={
                    "research_id": o.research["id"],
                    "result_ref": o.ref,
                    "status": "ok",
                    "tool": "code.artifact",
                    "input": {"run_id": "run", "name": "results.csv"},
                    "data": {"value": {"run_id": "run", "name": "results.csv", "rows": [[0], [1]]}},
                },
            )
        )
        s.commit()
    o.memory_root = o.root + "/memory"
    return o


def read(o):
    response = o.a.get(o.memory_root)
    assert response.status_code == 200, response.text
    return response.json()
def correction(o, snapshot, **changes):
    return op(
        **{
            "expected_version": snapshot["version"],
            "snapshot_token": snapshot["snapshot_token"],
            "entry_id": o.entry_id,
            "action": "correct",
            "text": "Researcher correction",
            **changes,
        }
    )


def test_original_read_is_owned_and_strict_token_required(current):
    o = current
    snapshot = read(o)
    body = correction(o, snapshot)
    assert o.b.get(o.memory_root).status_code == 404
    assert o.b.post(o.memory_root, json=body).status_code == 404
    assert (
        o.a.post(
            o.memory_root, json={k: v for k, v in body.items() if k != "snapshot_token"}
        ).status_code
        == 422
    )
    assert o.a.post(o.memory_root, json={**body, "alias": "untrusted"}).status_code == 422
    assert o.a.post(o.memory_root, json=body).status_code == 200


def test_generic_note_and_receipt_replays_original_snapshot(current):
    o = current
    unknown = read(o)
    body = correction(o, unknown)
    body.update(action="note", entry_id=None)
    first = o.a.post(o.memory_root, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 1
    # Later content cannot turn an idempotent retry into a fresh write/read.
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        task.payload = {**task.payload, "progress": "changed after committed note"}
        s.commit()
    assert o.a.post(o.memory_root, json=body).json() == first.json()
    changed = {**body, "text": "Different content under same operation ID"}
    assert o.a.post(o.memory_root, json=changed).status_code == 409


@pytest.mark.parametrize("part", ["decision", "authority", "source_generation"])
def test_changed_scientific_basis_invalidates_prior_token(current, part):
    o = current
    prior = read(o)
    with o.service.database.session() as session:
        task = session.get(TaskRow, o.task_id)
        value = deepcopy(task.payload)
        if part == "decision":
            value["result"]["claims"][0]["text"] = "New interpretation"
        elif part == "authority":
            session.get(ResearchRecord, o.research["id"]).version += 1
        else:
            task.generation += 1
        task.payload = value
        session.commit()
    assert read(o)["snapshot_token"] != prior["snapshot_token"]
    assert o.a.post(o.memory_root, json=correction(o, prior)).status_code == 409


@pytest.mark.parametrize(
    "part",
    [
        "missing",
        "other_study",
        "wrong_ref",
        "wrong_source_task",
        "unknown_location",
        "missing_tool",
    ],
)
def test_correction_rechecks_its_own_saved_evidence(current, part):
    o = current
    with o.service.database.session() as s:
        row = s.get(ArtifactRow, (o.task_id, o.ref))
        if part == "missing":
            s.delete(row)
        elif part == "other_study":
            row.payload = {**row.payload, "research_id": "unrelated"}
        elif part == "wrong_ref":
            row.payload = {**row.payload, "result_ref": "another"}
        elif part == "missing_tool":
            row.payload = {k: v for k, v in row.payload.items() if k != "tool"}
        else:
            task = s.get(TaskRow, o.task_id)
            source = deepcopy(task.payload)
            if part == "wrong_source_task":
                source["input"]["id"] = "other-study"
            else:
                source["result"]["claims"][0]["evidence_refs"] = [o.ref + "#/data/absent"]
            task.payload = source
        s.commit()
    outcome = o.a.post(o.memory_root, json=correction(o, read(o)))
    assert outcome.status_code == (404 if part == "missing" else 409)


def test_browsing_does_not_change_snapshot_token_and_correction_chain_is_stable(current):
    o = current
    original = deepcopy(o.source)
    old = read(o)
    research = o.service.get(o.owner, o.research["id"])
    response = o.a.put(
        f"/api/researches/{research['id']}/view",
        json=op(
            expected_version=research["view_version"],
            view={**research["view"], "center": "exploration"},
        ),
    )
    assert response.status_code == 200, response.text
    assert read(o)["snapshot_token"] == old["snapshot_token"]
    body = correction(o, old)
    first = o.a.post(o.memory_root, json=body)
    assert first.status_code == 200, first.text
    saved = first.json()
    entry = next(e for e in saved["entries"] if e.get("supersedes") == o.entry_id)
    assert entry["text"] == body["text"]
    assert len(entry["evidence_objects"]) == 1 and (
        entry["evidence_objects"][0]["row_indices"] == [1]
        and entry["evidence_objects"][0]["artifact_name"] == "results.csv"
    )
    assert o.ref in entry["evidence_refs"]
    assert entry["status"] == "active"
    # Fresh token cannot resurrect the already superseded branch.
    assert o.a.post(o.memory_root, json=correction(o, saved)).status_code == 409
    retired_body = correction(o, saved)
    retired_body.update(entry_id=entry["id"], action="retire", text="Recorded retirement reason")
    retired = o.a.post(o.memory_root, json=retired_body)
    assert retired.status_code == 200, retired.text
    latest = next(e for e in retired.json()["entries"] if e.get("supersedes") == entry["id"])
    assert latest["text"].startswith("Rejected / no longer applicable:")
    assert latest["evidence_refs"] == entry["evidence_refs"]
    assert latest["evidence_objects"] == entry["evidence_objects"]
    assert o.a.post(o.memory_root, json=body).json() == saved
    with o.service.database.session() as s:
        assert s.get(TaskRow, o.task_id).payload == original


@pytest.mark.parametrize("foreign", [False, True])
def test_retire_interpretation_with_evidence_from_another_task(current, foreign):
    o = current
    research_id = o.research["id"]
    if foreign:
        research_id = o.a.post("/api/researches", json=op(question="Other study")).json()["id"]
    with o.service.database.session() as s:
        artifact = s.get(ArtifactRow, (o.task_id, o.ref))
        payload = deepcopy(artifact.payload)
        s.delete(artifact)
        s.add(
            TaskRow(
                id="earlier-evidence-task",
                research_id=research_id,
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={"input": {"id": research_id}},
            )
        )
        s.flush()
        # Even forged artifact ownership cannot bypass the actual task's research.
        s.add(ArtifactRow(task_id="earlier-evidence-task", ref=o.ref, payload=payload))
        s.commit()
    body = correction(o, read(o))
    body.update(action="retire", text="Incorrect interpretation")
    response = o.a.post(o.memory_root, json=body)
    assert response.status_code == (404 if foreign else 200), response.text
    if not foreign:
        entries = response.json()["entries"]
        original = next(entry for entry in entries if entry["id"] == o.entry_id)
        retired = next(entry for entry in entries if entry.get("supersedes") == o.entry_id)
        assert original["status"] == "superseded"
        assert retired["action"] == "retire"
        assert retired["source_task"] == o.task_id
        assert retired["evidence_refs"] == original["evidence_refs"]


def test_stop_invalidates_memory_token_and_atomic_concurrent_corrections(current):
    o = current
    old = read(o)
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        task.status = "running"
        s.commit()
    guarded = read(o)
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        task.status = "cancelled"
        task.generation += 1
        task.version += 1
        s.commit()
    assert o.a.post(o.memory_root, json=correction(o, guarded)).status_code == 409
    fresh = read(o)
    barrier = Barrier(2)

    def execute():
        command = MemoryCorrection.model_validate(correction(o, fresh), strict=True)
        barrier.wait(timeout=10)
        try:
            o.service.memory.correct(o.owner, o.research["id"], command)
            return "committed"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futures) == ["committed", "conflict"]
    assert read(o)["version"] == old["version"] + 1


@pytest.mark.parametrize("source_state", ["owned", "missing", "foreign_binding"])
def test_public_source_locator_requires_original_saved_owned_artifact(current, source_state):
    o = current
    reference = "source:" + json.dumps(
        {"release": "original-release", "document_id": "original-doc", "identity": "unit:1"}
    )
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        value = deepcopy(task.payload)
        value["result"]["claims"][0]["evidence_refs"].append(reference)
        task.payload = value
        if source_state != "missing":
            s.add(
                ArtifactRow(
                    task_id=o.task_id,
                    ref="original-literature-read",
                    payload={
                        "result_ref": "original-literature-read",
                        "research_id": (
                            o.research["id"] if source_state == "owned" else "other-research"
                        ),
                        "tool": "literature.read",
                        "status": "ok",
                        "resource_versions": {"literature": "original-release"},
                        "data": {
                            "value": {
                                "source": {
                                    "work_id": "original-work",
                                    "document_id": "original-doc",
                                    "file_sha256": "original-file-hash",
                                },
                                "content": {"hit": {"id": "unit:1", "page": 1}},
                            }
                        },
                    },
                )
            )
        s.commit()
    response = o.a.post(o.memory_root, json=correction(o, read(o)))
    expected = {"owned": 200, "missing": 404, "foreign_binding": 409}
    assert response.status_code == expected[source_state], response.text
    if source_state == "owned":
        corrected = next(e for e in response.json()["entries"] if e.get("supersedes") == o.entry_id)
        assert reference in corrected["evidence_refs"]


@pytest.mark.parametrize("action", ["correct", "retire"])
def test_human_memory_guidance_changes_original_requirement_without_shadow_rows(current, action):
    o = current
    root = f"/api/researches/{o.research['id']}"
    response = o.a.post(
        root + "/requirements", json=op(text="Original expert guidance", targets=[])
    )
    assert response.status_code == 200, response.text
    requirement = response.json()["requirements"][-1]
    snapshot = read(o)
    entry_id = f"requirement:{requirement['id']}:1"
    response = o.a.post(
        o.memory_root,
        json=correction(
            o,
            snapshot,
            entry_id=entry_id,
            action=action,
            text="Expert corrected this guidance",
        ),
    )
    assert response.status_code == 200, response.text
    actual = o.service.get(o.owner, o.research["id"])["requirements"][-1]
    assert actual["version"] == 2
    assert actual["origin"]["actor"] == "user"
    assert actual["withdrawal_reason"] == (
        "Expert corrected this guidance" if action == "retire" else None
    )
    assert actual["history"][0]["text"] == "Original expert guidance"
    assert actual["status"] == ("withdrawn" if action == "retire" else "active")
    assert actual["text"] == (
        "Original expert guidance" if action == "retire" else "Expert corrected this guidance"
    )
    assert (
        next(e for e in response.json()["entries"] if e["id"] == entry_id)["status"] == "superseded"
    )
    with o.service.database.session() as session:
        assert not list(
            session.scalars(select(MemoryRow).where(MemoryRow.research_id == o.research["id"]))
        )


def test_background_progress_does_not_invalidate_expert_correction(current):
    o = current
    before = read(o)
    with o.service.database.session() as session:
        task = session.get(TaskRow, o.task_id)
        task.version += 1
        task.payload = {
            **task.payload,
            "updated_at": "later-progress",
            "progress": {"message": "still running"},
        }
        session.commit()
    assert read(o)["snapshot_token"] == before["snapshot_token"]
    response = o.a.post(o.memory_root, json=correction(o, before))
    assert response.status_code == 200, response.text
