"""Real owned SQLite/HTTP memory CAS; frozen source fixtures, no provider or fitting."""

# ruff: noqa: F401,F811
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.app.relationships.contracts import ReviseSpecification, SaveSpecification
from grammosaic.app.research.memory_contracts import MemoryCorrection
from grammosaic.app.storage import ArtifactRow, MemoryRow, RelationshipRevisionRow, TaskRow
from grammosaic.errors import ConflictError
from grammosaic.modeling.methods.additive_contracts import CONTRACT
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients, op


@pytest.fixture
def current(owned):
    o = owned
    o.target = dict(
        analysis_contract=CONTRACT,
        analysis_plan=o.plan["id"],
        analysis_revision=1,
        analysis_input_job="input-job",
        analysis_input_id=o.input_id,
        analysis_result=None,
        analysis_content_result_id=None,
    )
    o.task_id = "memory-source-task"
    o.ref = "result:memory-source-plan"
    o.entry_id = f"task:{o.task_id}:/result/plan_reviews/0/claims/0"
    frozen = o.service.research.get(o.owner, o.research["id"])
    frozen["view"] = {**frozen["view"], "center": "analysis", **o.target}
    o.source = {
        "input": frozen,
        "question": "Synthetic original plan review",
        "result": {
            "plan_reviews": [
                {
                    "plan_ref": o.ref,
                    "claims": [
                        {
                            "text": "Original attributed review",
                            "basis": "inference",
                            "qualification": "Original sample only",
                            "evidence_refs": [o.ref],
                            "analysis_fact_refs": [o.ref + "#/data/value/plan/revision"],
                        }
                    ],
                    "unresolved": ["Original support remains unreviewed"],
                }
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
                    "tool": "analysis.plan",
                    "status": "ok",
                    "input": {"plan_id": o.plan["id"]},
                    "data": {
                        "value": {
                            "version": "relationship-plan-evidence-v1",
                            "plan": o.plan,
                            "input_binding": {"input_job_id": "input-job", "input_id": o.input_id},
                        }
                    },
                },
            )
        )
        s.commit()
    o.memory_root = f"/api/researches/{o.research['id']}/memory"
    return o


def read(o, target=True):
    response = (
        o.a.post(o.memory_root + "/snapshot", json={"discussion_target": o.target})
        if target
        else o.a.get(o.memory_root)
    )
    assert response.status_code == 200, response.text
    return response.json()


def correction(o, snapshot, **changes):
    return op(
        **{
            "expected_version": snapshot["version"],
            "snapshot_token": snapshot["snapshot_token"],
            "discussion_target": snapshot["discussion_target"],
            "entry_id": o.entry_id,
            "action": "correct",
            "text": "Researcher correction",
            **changes,
        }
    )


def test_explicit_target_ownership_strict_shape_and_legacy_write_cannot_bypass(current):
    o = current
    unknown = read(o, False)
    assert unknown["discussion_scope"] == "unknown" and unknown["discussion_target"] is None
    assert next(e for e in unknown["entries"] if e["id"] == o.entry_id)["status"] == "active"
    assert (
        next(e for e in unknown["entries"] if e["id"] == o.entry_id)["applicability"]
        == "not_checked"
    )
    explicit = read(o)
    assert explicit["discussion_scope"] == "explicit"
    assert next(e for e in explicit["entries"] if e["id"] == o.entry_id)["status"] == "active"
    assert o.a.app.state.memory is o.service.research.memory
    body = correction(o, explicit)
    assert o.b.get(o.memory_root).status_code == 404
    assert (
        o.b.post(o.memory_root + "/snapshot", json={"discussion_target": o.target}).status_code
        == 404
    )
    assert o.b.post(o.memory_root, json=body).status_code == 404
    body.pop("snapshot_token")
    assert o.a.post(o.memory_root, json=body).status_code == 422
    assert o.a.post(o.memory_root, json=correction(o, unknown)).status_code == 200
    for changes in (
        {"analysis_plan": "foreign"},
        {"analysis_input_id": "wrong-content"},
        {"analysis_revision": True},
        {"analysis_revision": "1"},
    ):
        response = o.a.post(
            o.memory_root + "/snapshot", json={"discussion_target": {**o.target, **changes}}
        )
        assert response.status_code in {404, 409, 422}


def test_generic_note_without_target_and_receipt_replays_original_snapshot(current):
    o = current
    unknown = read(o, False)
    body = correction(o, unknown)
    body.update(action="note", entry_id=None)
    first = o.a.post(o.memory_root, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 1
    assert first.json()["discussion_scope"] == "unknown"
    # Later content cannot turn an idempotent retry into a fresh write/read.
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        task.payload = {**task.payload, "progress": "changed after committed note"}
        s.commit()
    assert o.a.post(o.memory_root, json=body).json() == first.json()
    changed = {**body, "text": "Different content under same operation ID"}
    assert o.a.post(o.memory_root, json=changed).status_code == 409


@pytest.mark.parametrize(
    "mutation", ["completed_task", "new_task", "artifact", "source_binding", "authority"]
)
def test_derived_source_or_authority_changes_expire_same_manual_version_token(current, mutation):
    o = current
    old = read(o)
    with o.service.database.session() as s:
        if mutation == "new_task":
            value = deepcopy(o.source)
            s.add(
                TaskRow(
                    id="another-completed-task",
                    research_id=o.research["id"],
                    kind="retrieval",
                    status="succeeded",
                    version=1,
                    generation=1,
                    payload=value,
                )
            )
        elif mutation in {"completed_task", "source_binding"}:
            task = s.get(TaskRow, o.task_id)
            value = deepcopy(task.payload)
            if mutation == "completed_task":
                value["result"]["plan_reviews"][0]["claims"][0]["text"] = "Newly completed judgment"
                task.version += 1
            else:
                value["input"]["view"]["analysis_input_id"] = "different-original-input"
            task.payload = value
        elif mutation == "artifact":
            artifact = s.get(ArtifactRow, (o.task_id, o.ref))
            value = deepcopy(artifact.payload)
            value["data"]["value"]["plan"]["reason"] = "Changed saved source bytes"
            artifact.payload = value
        else:
            revision = s.get(RelationshipRevisionRow, (o.plan["id"], 1))
            revision.payload = {
                **revision.payload,
                "reason": "Changed related authoritative source",
            }
        s.commit()
    fresh = read(o)
    assert fresh["version"] == old["version"] == 0
    if mutation in {"completed_task", "new_task"}:
        assert fresh["snapshot_token"] != old["snapshot_token"]
        assert o.a.post(o.memory_root, json=correction(o, old)).status_code == 409
    else:
        # Unrelated specification prose and the historical browser view are not
        # memory authority. Actual evidence identity is checked on selected writes.
        assert fresh["snapshot_token"] == old["snapshot_token"]
        expected = 409 if mutation in {"artifact", "authority"} else 200
        assert o.a.post(o.memory_root, json=correction(o, old)).status_code == expected


def test_browsing_does_not_change_explicit_target_token_and_correction_chain_is_stable(current):
    o = current
    original = deepcopy(o.source)
    old = read(o)
    research = o.service.research.get(o.owner, o.research["id"])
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
    assert "Original interpretation target: " + o.entry_id in entry["text"]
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
    assert o.entry_id in latest["text"] and latest["evidence_refs"] == entry["evidence_refs"]
    assert o.a.post(o.memory_root, json=body).json() == saved
    with o.service.database.session() as s:
        assert s.get(TaskRow, o.task_id).payload == original


def test_other_plan_and_immutable_spec_revision_do_not_reuse_tokens(current):
    o = current
    original = read(o)
    created = o.service.save(
        o.owner,
        o.research["id"],
        SaveSpecification(
            **op(
                preparation=o.plan["preparation"],
                specification=o.plan["specification"],
            )
        ),
    )
    other_target = {
        **o.target,
        "analysis_plan": created["id"],
        "analysis_input_job": None,
        "analysis_input_id": None,
    }
    other = o.a.post(o.memory_root + "/snapshot", json={"discussion_target": other_target})
    assert other.status_code == 200, other.text
    assert (
        next(e for e in other.json()["entries"] if e["id"] == o.entry_id)["applicability"]
        == "other_scope"
    )
    cross = correction(o, original)
    cross["discussion_target"] = other_target
    assert o.a.post(o.memory_root, json=cross).status_code == 409
    current_snapshot = read(o)
    revised = o.service.save(
        o.owner,
        o.research["id"],
        ReviseSpecification(
            **op(
                expected_revision=1,
                preparation=o.plan["preparation"],
                specification=o.plan["specification"],
                reason="New immutable specification for the same original preparation",
            )
        ),
        plan_id=o.plan["id"],
    )
    assert revised["id"] == o.plan["id"]
    assert revised["revision"] == 2
    assert read(o)["snapshot_token"] == current_snapshot["snapshot_token"]
    assert o.a.post(o.memory_root, json=correction(o, current_snapshot)).status_code == 200


@pytest.mark.parametrize(
    "mutation", ["foreign_task", "artifact_research", "artifact_binding", "missing_artifact"]
)
def test_original_source_ownership_and_binding_are_rechecked_even_with_fresh_token(
    current, mutation
):
    o = current
    with o.service.database.session() as s:
        artifact = s.get(ArtifactRow, (o.task_id, o.ref))
        if mutation == "foreign_task":
            # A memory note cannot borrow another research's source task.
            row = MemoryRow(
                id="foreign-source-note",
                research_id=o.research["id"],
                revision=1,
                payload=dict(
                    id="foreign-source-note",
                    kind="researcher_note",
                    text="Invalid source",
                    source_revision=1,
                    status="active",
                    source_task="non-owned-task",
                    evidence_refs=[],
                ),
            )
            s.add(row)
            o.entry_id = row.id
        elif mutation == "missing_artifact":
            s.delete(artifact)
        else:
            value = deepcopy(artifact.payload)
            if mutation == "artifact_research":
                value["research_id"] = "another-research"
            else:
                value["data"]["value"]["plan"]["id"] = "another-plan"
            artifact.payload = value
        s.commit()
    fresh = read(o)
    response = o.a.post(o.memory_root, json=correction(o, fresh))
    assert response.status_code in {404, 409}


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
            o.service.research.memory.correct(o.owner, o.research["id"], command)
            return "committed"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futures) == ["committed", "conflict"]
    assert read(o)["version"] == old["version"] + 1


@pytest.mark.parametrize("unknown_scope", ["missing_input", "null_result"])
def test_unknown_original_binding_is_not_filled_from_explicit_target(current, unknown_scope):
    o = current
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        value = deepcopy(task.payload)
        if unknown_scope == "missing_input":
            artifact = s.get(ArtifactRow, (o.task_id, o.ref))
            original_artifact = deepcopy(artifact.payload)
            del original_artifact["data"]["value"]["input_binding"]["input_id"]
            artifact.payload = original_artifact
        else:
            value["result"]["result_interpretations"] = [
                {
                    "result_ref": o.ref,
                    "claims": value["result"]["plan_reviews"][0]["claims"],
                }
            ]
            o.entry_id = f"task:{o.task_id}:/result/result_interpretations/0/claims/0"
        task.payload = value
        s.commit()
    unknown = read(o)
    prior = next(e for e in unknown["entries"] if e["id"] == o.entry_id)
    assert prior["status"] == "needs_review"
    assert "Original frozen scope unknown" in prior["text"]
    if unknown_scope == "missing_input":
        assert o.input_id not in prior["text"]
    else:
        assert "analysis_result" in prior["text"]
    response = o.a.post(o.memory_root, json=correction(o, unknown))
    if unknown_scope == "missing_input":
        assert response.status_code == 409, response.text
        return
    assert response.status_code == 200, response.text
    corrected = next(e for e in response.json()["entries"] if e.get("supersedes") == o.entry_id)
    assert corrected["status"] == "needs_review"
    assert "Original frozen scope unknown" in corrected["text"]
    if unknown_scope == "missing_input":
        assert o.input_id not in corrected["text"]
    else:
        assert "analysis_result" in corrected["text"]


@pytest.mark.parametrize(
    "reference",
    [
        "result:memory-source-plan#/data/value/absent",
        "result:memory-source-plan#/data/value/~2plan",
        "result:foreign-artifact",
        "result:memory-source-plan#",
    ],
)
def test_unavailable_or_malformed_original_reference_never_substitutes_current_source(
    current, reference
):
    o = current
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        value = deepcopy(task.payload)
        value["result"]["plan_reviews"][0]["claims"][0]["analysis_fact_refs"] = [reference]
        task.payload = value
        s.commit()
    response = o.a.post(o.memory_root, json=correction(o, read(o)))
    assert response.status_code in {404, 409}


@pytest.mark.parametrize("mutation", ["malformed_plan", "input_binding"])
def test_original_artifact_shape_and_declared_input_binding_cannot_be_bypassed(current, mutation):
    o = current
    with o.service.database.session() as s:
        artifact = s.get(ArtifactRow, (o.task_id, o.ref))
        value = deepcopy(artifact.payload)
        if mutation == "malformed_plan":
            value["data"]["value"]["plan"] = ["not a saved plan"]
        else:
            value["data"]["value"]["input_binding"] = {
                "input_job_id": "input-job",
                "input_id": "different-original-input",
            }
        artifact.payload = value
        s.commit()
    response = o.a.post(o.memory_root, json=correction(o, read(o)))
    assert response.status_code == 409, response.text


@pytest.mark.parametrize("wrong_content_id", [False, True])
def test_saved_result_interpretation_uses_original_content_and_owned_run(current, wrong_content_id):
    o = current
    # Read existing saved numerical artifacts through the owned domain reader;
    # the fixture's _run_r fails if any calculation is attempted.
    result = o.service.result(o.owner, o.research["id"], "saved-result", o.input_id, o.result_id)
    o.target.update(analysis_result="saved-result", analysis_content_result_id=o.result_id)
    o.entry_id = f"task:{o.task_id}:/result/result_interpretations/0/claims/0"
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        original = deepcopy(task.payload)
        original["input"]["view"].update(o.target)
        original["result"] = {
            "result_interpretations": [
                {
                    "result_ref": o.ref,
                    "claims": [
                        {
                            "text": "Original saved result interpretation",
                            "basis": "inference",
                            "qualification": "Original saved calculation only",
                            "evidence_refs": [o.ref],
                        }
                    ],
                    "limitations": ["Saved sample and model only"],
                    "caveats": [
                        {"explanation": "Calibration remains unchecked", "fact_refs": [o.ref]}
                    ],
                }
            ]
        }
        task.payload = original
        artifact = s.get(ArtifactRow, (o.task_id, o.ref))
        value = deepcopy(artifact.payload)
        value.update(
            tool="analysis.result",
            input={
                "result_id": "saved-result",
                "input_id": o.input_id,
                "content_result_id": o.result_id,
            },
        )
        value["data"]["binding"] = deepcopy(o.target)
        value["data"]["value"] = deepcopy(result["value"])
        if wrong_content_id:
            value["data"]["value"]["result_id"] = "different-numerical-content"
        artifact.payload = value
        s.commit()
    snapshot = read(o)
    prior = next(e for e in snapshot["entries"] if e["id"] == o.entry_id)
    assert prior["status"] == "active"
    response = o.a.post(o.memory_root, json=correction(o, snapshot))
    if wrong_content_id:
        assert response.status_code == 409, response.text
    else:
        assert response.status_code == 200, response.text
        corrected = next(e for e in response.json()["entries"] if e.get("supersedes") == o.entry_id)
        assert corrected["status"] == "active"
        assert o.entry_id in corrected["text"] and corrected["evidence_refs"] == [o.ref]
        with o.service.database.session() as s:
            assert s.get(TaskRow, o.task_id).payload == original
        note_body = correction(o, response.json())
        note_body.update(action="note", entry_id=None, text="General research note")
        noted = o.a.post(o.memory_root, json=note_body)
        assert noted.status_code == 200, noted.text
        note = next(
            e
            for e in noted.json()["entries"]
            if e["kind"] == "researcher_note" and not e.get("supersedes")
        )
        with o.service.database.session() as s:
            saved_notes = {
                identity: deepcopy(s.get(MemoryRow, identity).payload)
                for identity in (corrected["id"], note["id"])
            }
        research = o.service.research.get(o.owner, o.research["id"])
        edited = o.a.patch(
            f"/api/researches/{o.research['id']}",
            json=op(
                expected_version=research["version"],
                **{k: research[k] for k in ("title", "notes")},
                question="A separate question; the saved calculation is unchanged",
            ),
        )
        assert edited.status_code == 200, edited.text
        matching = read(o)
        caveat_id = f"task:{o.task_id}:/result/result_interpretations/0/caveats/0"
        for identity in (corrected["id"], caveat_id):
            entry = next(e for e in matching["entries"] if e["id"] == identity)
            assert entry["status"] == "active"
            assert entry["source_task"] == o.task_id
        assert next(e for e in matching["entries"] if e["id"] == note["id"])["status"] == "active"
        unknown = read(o, False)
        for identity in (corrected["id"], caveat_id):
            entry = next(e for e in unknown["entries"] if e["id"] == identity)
            assert entry["status"] == "active"
            assert entry["applicability"] == "not_checked"
        with o.service.database.session() as s:
            assert s.get(TaskRow, o.task_id).payload == original
            assert all(
                s.get(MemoryRow, identity).payload == value
                for identity, value in saved_notes.items()
            )


@pytest.mark.parametrize("source_state", ["owned", "missing", "foreign_binding"])
def test_public_source_locator_requires_original_saved_owned_artifact(current, source_state):
    o = current
    reference = "source:" + json.dumps(
        {"release": "original-release", "document_id": "original-doc", "identity": "unit:1"}
    )
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        value = deepcopy(task.payload)
        value["result"]["plan_reviews"][0]["claims"][0]["evidence_refs"].append(reference)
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


@pytest.mark.parametrize(
    "tool,mutation",
    [
        ("result", "missing_input"),
        ("result", "missing_result_id"),
        ("result", "missing_request_id"),
        ("result", "wrong_input_id"),
        ("plan", "missing_input_binding"),
        ("plan", "missing_revision"),
        ("input", "missing_job_input_id"),
        ("input", "missing_request_id"),
        ("input", "wrong_job_plan"),
        ("input", "wrong_job_revision"),
    ],
)
def test_declared_relationship_method_requires_complete_original_artifact_identities(
    current, tool, mutation
):
    o = current
    # Synthetic saved envelopes isolate current-method host binding checks.
    # They contain no numerical values or fitted method claims.
    plan = deepcopy(o.plan)
    plan["specification"]["version"] = CONTRACT
    if tool == "plan":
        args = {"plan_id": o.plan["id"]}
        value = {
            "plan": plan,
            "input_binding": {"input_job_id": "input-job", "input_id": o.input_id},
        }
    elif tool == "input":
        args = {"input_job_id": "input-job", "input_id": o.input_id}
        value = {
            "plan": plan,
            "job": {
                "id": "input-job",
                "input_id": o.input_id,
                "plan_id": o.plan["id"],
                "revision": 1,
                "research_id": o.research["id"],
            },
            "value": {"input_id": o.input_id, "contract": CONTRACT},
        }
    else:
        args = {"result_id": "saved-result"}
        value = {"result_id": o.result_id, "input": {"input_id": o.input_id, "contract": CONTRACT}}
    if mutation == "missing_input":
        del value["input"]
    elif mutation == "missing_result_id":
        del value["result_id"]
    elif mutation == "missing_request_id":
        args.clear()
    elif mutation == "wrong_input_id":
        value["input"]["input_id"] = "other-numerical-input"
    elif mutation == "missing_input_binding":
        del value["input_binding"]
    elif mutation == "missing_revision":
        del value["plan"]["revision"]
    elif mutation == "missing_job_input_id":
        del value["job"]["input_id"]
    elif mutation == "wrong_job_revision":
        value["job"]["revision"] = 2
    else:
        value["job"]["plan_id"] = "other-plan"
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        source = deepcopy(task.payload)
        source["input"]["view"].update(
            analysis_contract=CONTRACT,
            analysis_result="saved-result" if tool == "result" else None,
            analysis_content_result_id=o.result_id if tool == "result" else None,
        )
        source["result"]["plan_reviews"][0]["claims"][0]["analysis_fact_refs"] = []
        task.payload = source
        artifact = s.get(ArtifactRow, (o.task_id, o.ref))
        artifact.payload = {
            "research_id": o.research["id"],
            "result_ref": o.ref,
            "tool": "analysis." + tool,
            "status": "ok",
            "input": args,
            "data": {"value": value},
        }
        s.commit()
    before = read(o)
    response = o.a.post(o.memory_root, json=correction(o, before))
    assert response.status_code == 409, response.text
    assert read(o)["version"] == before["version"] == 0


@pytest.mark.parametrize("method", ["retired-model", "unrecognized-declared-method"])
def test_unknown_declared_method_does_not_fall_back_to_legacy_result_shape(current, method):
    o = current
    with o.service.database.session() as s:
        task = s.get(TaskRow, o.task_id)
        source = deepcopy(task.payload)
        source["input"]["view"]["analysis_contract"] = method
        source["result"]["plan_reviews"][0]["claims"][0]["analysis_fact_refs"] = []
        task.payload = source
        artifact = s.get(ArtifactRow, (o.task_id, o.ref))
        artifact.payload = {
            "research_id": o.research["id"],
            "result_ref": o.ref,
            "tool": "analysis.result",
            "status": "ok",
            "input": {"result_id": "legacy-result"},
            "data": {
                "value": {
                    "id": "legacy-result",
                    "manifest_hash": "original-legacy-manifest",
                    "plan": {"id": o.plan["id"], "revision": 1},
                    "result": {},
                }
            },
        }
        s.commit()
    response = o.a.post(o.memory_root, json=correction(o, read(o)))
    assert response.status_code == 409, response.text


@pytest.mark.parametrize("action", ["correct", "retire"])
def test_human_memory_guidance_changes_original_requirement_without_shadow_rows(current, action):
    o = current
    root = f"/api/researches/{o.research['id']}"
    response = o.a.post(
        root + "/requirements", json=op(text="Original expert guidance", targets=[])
    )
    assert response.status_code == 200, response.text
    requirement = response.json()["requirements"][-1]
    snapshot = read(o, False)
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
    actual = o.service.research.get(o.owner, o.research["id"])["requirements"][-1]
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
