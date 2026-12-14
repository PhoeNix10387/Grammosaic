"""Synthetic saved interpretations: attribution/scope checks, not content acceptance."""

from copy import deepcopy
from uuid import uuid4

import pytest

from grammosaic.app.storage import ArtifactRow, MemoryRow, TaskRow
from grammosaic.research.interpretation_memory import (
    BINDING_FIELDS,
    applicability,
    frozen_binding,
)
from grammosaic.research.interpretation_memory import (
    interpretation_entries as derive_entries,
)
from grammosaic.research.interpretation_memory import (
    interpretation_provenance as derive_provenance,
)
from grammosaic.assistant.tasks.memory import snapshot
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.modeling.methods.additive_contracts import CONTRACT
from grammosaic.research.memory_contracts import MemoryEntry
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools


def binding(**changes):
    return {
        "analysis_contract": CONTRACT,
        "analysis_plan": "synthetic-plan",
        "analysis_revision": 1,
        "analysis_input_job": "synthetic-input-job",
        "analysis_input_id": "synthetic-input-content",
        "analysis_result": "synthetic-result-handle",
        "analysis_content_result_id": "synthetic-result-content",
        **changes,
    }


def claim(**changes):
    return {
        "basis": "inference",
        "text": "Synthetic conditional interpretation.",
        "qualification": "Only under the original model and frozen sample.",
        "citation_status": "resolved",
        "citation_issues": [],
        "evidence_refs": ["result:synthetic-source#/data/value/definition"],
        "analysis_fact_refs": ["result:synthetic-read#/data/value/contrasts/0"],
        **changes,
    }


def payload():
    original = {
        "input": {"view": {}, "version": 1},
        "result": {
            "claims": [claim(analysis_fact_refs=[])],
            "result_interpretations": [
                {
                    "result_ref": "result:synthetic-read",
                    "contrast_names": ["original numerator"],
                    "fact_refs": ["result:synthetic-read#/data/value/parameters"],
                    "claims": [claim()],
                    "limitations": [
                        "Synthetic calibration remains unchecked.",
                        "Weights are not independent N.",
                    ],
                    "caveats": [
                        {
                            "explanation": "Synthetic uncertainty must be retained.",
                            "fact_refs": ["result:synthetic-read#/data/value/diagnostics"],
                        }
                    ],
                }
            ],
        },
    }

    original["artifacts"] = {
        "result:synthetic-read": {
            "status": "ok",
            "tool": "analysis.result",
            "result_ref": "result:synthetic-read",
            "data": {"value": {}, "binding": binding()},
        }
    }
    return original


def origin_binding(original):
    return next(iter(original["artifacts"].values()))["data"]["binding"]


def interpretation_entries(task_id, original, target=None):
    return derive_entries(task_id, original, target, original.get("artifacts", {}))


def interpretation_provenance(task_id, original):
    return derive_provenance(task_id, original, original.get("artifacts", {}))


def plan_payload(*, ready=False, contract=CONTRACT):
    original = payload()
    origin_binding(original).update(
        analysis_contract=contract,
        analysis_result=None,
        analysis_content_result_id=None,
    )
    if not ready:
        origin_binding(original).update(analysis_input_job=None, analysis_input_id=None)
    original["artifacts"] = {
        "result:original-plan": {
            "status": "ok",
            "tool": "analysis.plan",
            "result_ref": "result:original-plan",
            "data": {"value": {}, "binding": deepcopy(origin_binding(original))},
        }
    }
    original["result"] = {
        "plan_reviews": [
            {
                "plan_ref": "result:original-plan",
                "claims": [
                    claim(
                        evidence_refs=["result:original-input"] if ready else [],
                        analysis_fact_refs=["result:original-plan#/data/value/plan/specification"],
                    )
                ],
                "unresolved": [
                    "Category prior remains undecided.",
                    "Original support not inspected.",
                ],
            }
        ]
    }
    return original


@pytest.mark.parametrize("ready", [False, True])
def test_plan_reviews_keep_stable_claim_and_unresolved_origins_without_a_result(ready):
    original = plan_payload(ready=ready)
    untouched = deepcopy(original)
    target = origin_binding(original)
    entries = interpretation_entries("P", original, target)
    descriptors = interpretation_provenance("P", original)
    assert [e.id for e in entries] == [
        "task:P:/result/plan_reviews/0/claims/0",
        "task:P:/result/plan_reviews/0/unresolved/0",
        "task:P:/result/plan_reviews/0/unresolved/1",
    ]
    assert all(e.status == "active" for e in entries)
    assert claim()["qualification"] in entries[0].text
    assert all("result:original-plan" in e.evidence_refs for e in entries)
    assert all("Category prior remains undecided." in e.text for e in entries)
    assert descriptors[0]["parent"]["plan_ref"] == "result:original-plan"
    assert descriptors[0]["binding"] == target
    assert all(
        e.status == "active" and e.applicability == "not_checked"
        for e in interpretation_entries("P", original)
    )
    changed = {**target, "analysis_plan": "different-plan"}
    assert all(
        e.status == "active" and e.applicability == "other_scope"
        for e in interpretation_entries("P", original, changed)
    )
    del origin_binding(original)["analysis_input_id"]
    assert all(e.status == "needs_review" for e in interpretation_entries("P", original, target))
    origin_binding(original)["analysis_input_id"] = origin_binding(untouched)["analysis_input_id"]
    assert original == untouched


def saved_task(tools):
    ctx = begin(tools, "blank")
    store = TaskStore(tools.service, tools.config)
    research = tools.service.get(ctx.owner, ctx.research_id)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=research["version"],
            question="Synthetic saved interpretation memory fixture",
        ),
    )
    # This isolated task is a shape fixture, not a real host-validated analysis.
    with tools.service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        value = deepcopy(row.payload)
        original = payload()
        value["result"] = original["result"]
        for ref, artifact in original["artifacts"].items():
            session.add(
                ArtifactRow(
                    task_id=task["id"],
                    ref=ref,
                    payload={
                        **artifact,
                        "research_id": ctx.research_id,
                    },
                )
            )
        row.payload = value
        row.status = "succeeded"
        session.commit()
    return ctx, store, task["id"]


def test_nested_claims_and_caveats_keep_all_limits_refs_and_stable_positions():
    original = payload()
    original["result"]["result_interpretations"][0]["claims"][0]["scope_basis"] = "frozen"
    untouched = deepcopy(original)
    entries = interpretation_entries("T", original, binding())
    descriptors = interpretation_provenance("T", original)
    assert original == untouched
    assert [e.id for e in entries] == [
        "task:T:/result/result_interpretations/0/claims/0",
        "task:T:/result/result_interpretations/0/caveats/0",
    ]
    assert entries[0].kind == "suggestion" and entries[1].kind == "open_question"
    assert [e.scope_basis for e in entries] == ["frozen", "unspecified"]
    assert all(e.status == "active" for e in entries)
    for entry in entries:
        assert all(
            note in entry.text
            for note in original["result"]["result_interpretations"][0]["limitations"]
        )
        assert "original numerator" in entry.text
        assert "result:synthetic-read" in entry.evidence_refs
        assert "result:synthetic-read#/data/value/parameters" in entry.evidence_refs
        assert "Original frozen binding:" in entry.text
    assert claim()["qualification"] in entries[0].text
    assert claim()["evidence_refs"][0] in entries[0].evidence_refs
    assert claim()["analysis_fact_refs"][0] in entries[0].evidence_refs
    assert "Synthetic uncertainty must be retained." in entries[1].text
    assert "result:synthetic-read#/data/value/diagnostics" in entries[1].evidence_refs
    assert descriptors[0]["pointer"] == "/result/result_interpretations/0/claims/0"
    assert descriptors[0]["binding"] == binding()
    assert descriptors[0]["binding_fields_missing"] == []
    descriptors[0]["parent"]["limitations"].append("changed descriptor")
    assert original == untouched
    # Same prose under a different parent binding or position is a separate entry.
    original["result"]["result_interpretations"].append(
        deepcopy(original["result"]["result_interpretations"][0])
    )
    assert len({e.id for e in interpretation_entries("T", original, binding())}) == 4


@pytest.mark.parametrize(
    "basis", ["source", "inference", "unknown", "program_fact", "researcher_decision"]
)
def test_every_nested_basis_remains_attributed_without_becoming_a_decision(basis):
    original = payload()
    original["result"]["result_interpretations"][0]["claims"][0]["basis"] = basis
    entry = interpretation_entries("T", original, binding())[0]
    assert entry.kind == "suggestion"
    assert basis in entry.text and "not a researcher decision" in entry.text


@pytest.mark.parametrize("field", BINDING_FIELDS)
def test_same_selection_and_revision_cannot_hide_a_different_frozen_identity(field):
    target = binding(**{field: 2 if field == "analysis_revision" else "other"})
    entries = interpretation_entries("T", payload(), target)
    assert all(e.status == "active" for e in entries)
    assert all(e.applicability in {"other_scope", "unknown"} for e in entries)


def test_unknown_target_and_missing_original_scope_are_not_filled_from_current_sources():
    original = payload()
    entries = interpretation_entries("T", original)
    assert all(e.status == "active" and e.applicability == "not_checked" for e in entries)
    assert "Discussion target not supplied" in entries[0].text
    del origin_binding(original)["analysis_content_result_id"]
    descriptors = interpretation_provenance("T", original)
    assert descriptors[0]["binding_fields_missing"] == ["analysis_content_result_id"]
    assert descriptors[0]["binding"]["analysis_content_result_id"] is None
    entry = interpretation_entries("T", original, binding())[0]
    assert entry.status == "needs_review" and "Original frozen scope unknown" in entry.text
    assert entry.applicability == "unknown"
    assert entry.review_reasons == [
        "Original frozen scope unknown: analysis_content_result_id, analysis_result."
    ]
    assert "synthetic-result-content" not in entry.text


@pytest.mark.parametrize("ready", [False, True])
def test_explicit_null_plan_and_ready_bindings_are_known_but_missing_keys_are_unknown(ready):
    target = binding(analysis_result=None, analysis_content_result_id=None)
    if not ready:
        target.update(analysis_input_job=None, analysis_input_id=None)
    assert applicability(frozen_binding(target), target)[0] == "matches"
    assert applicability(frozen_binding({"view": target}), {"view": target})[0] == "matches"
    incomplete = {k: v for k, v in target.items() if k != "analysis_result"}
    assert applicability(frozen_binding(target), incomplete)[0] == "unknown"
    original = payload()
    original["artifacts"]["result:synthetic-read"]["data"]["binding"] = incomplete
    assert interpretation_entries("T", original, target)[0].status == "needs_review"


@pytest.mark.parametrize("ready", [False, True])
def test_result_interpretation_cannot_use_matching_null_pairs_as_its_original_result(ready):
    original = payload()
    target = binding(analysis_result=None, analysis_content_result_id=None)
    if not ready:
        target.update(analysis_input_job=None, analysis_input_id=None)
    original["artifacts"]["result:synthetic-read"]["data"]["binding"] = target
    # The same target remains a known plan-only/ready target, not a saved result.
    assert applicability(frozen_binding(target), target)[0] == "matches"
    entries = interpretation_entries("T", original, target)
    assert all(entry.status == "needs_review" for entry in entries)
    assert all("Original frozen scope unknown" in entry.text for entry in entries)
    assert all("analysis_result" in entry.text for entry in entries)
    assert interpretation_provenance("T", original)[0]["binding_fields_missing"] == []


@pytest.mark.parametrize(
    "changes",
    [
        {"analysis_revision": True},
        {"analysis_revision": "1"},
        {"analysis_input_job": None},
        {"analysis_content_result_id": None},
        {"analysis_plan": ""},
    ],
)
def test_malformed_scope_remains_unknown(changes):
    target = binding(**changes)
    assert applicability(frozen_binding(target), target)[0] == "unknown"


def test_snapshot_keeps_claim_ids_and_does_not_use_live_browser_target(tools):
    ctx, store, task_id = saved_task(tools)
    saved = store.get(ctx.owner, ctx.research_id, task_id)
    with tools.service.database.session() as session:
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        unknown = snapshot(session, research)
        unscoped = next(e for e in unknown.entries if e.id == f"task:{task_id}:claim:0")
        assert unscoped.status == "active"
        scoped = next(e for e in unknown.entries if "/claims/0" in e.id)
        assert scoped.status == "active" and scoped.applicability == "not_checked"
        matching = snapshot(session, research, discussion_target=binding())
        assert next(e for e in matching.entries if e.id == scoped.id).status == "active"
        changed = snapshot(session, research, discussion_target=binding(analysis_plan="other-plan"))
        assert next(e for e in changed.entries if e.id == scoped.id).applicability == "other_scope"
    assert store.get(ctx.owner, ctx.research_id, task_id) == saved


def test_structured_interpretation_keeps_original_content_and_binding():
    original = payload()
    changed_target = binding(analysis_plan="changed-X-plan")
    entries = interpretation_entries("T", original, changed_target)
    assert entries[0].content == claim()["text"]
    assert entries[0].basis == "inference"
    assert entries[0].qualification == claim()["qualification"]
    assert entries[0].limitations == original["result"]["result_interpretations"][0]["limitations"]
    assert entries[1].content == "Synthetic uncertainty must be retained."
    assert entries[1].basis is None
    assert all(entry.bindings[0].model_dump() == binding() for entry in entries)
    assert all(
        entry.status == "active" and entry.applicability == "other_scope" for entry in entries
    )


def test_general_claim_retains_each_result_binding(tools):
    ctx, store, task_id = saved_task(tools)
    second = binding(analysis_plan="second-plan", analysis_result="second-result")
    with tools.service.database.session() as session:
        task = session.get(TaskRow, task_id)
        saved = deepcopy(task.payload)
        saved["result"]["claims"] = [
            claim(
                analysis_fact_refs=[
                    "result:synthetic-read#/data/value/contrasts/0",
                    "result:second-read#/data/value/contrasts/0",
                ]
            )
        ]
        task.payload = saved
        session.add(
            ArtifactRow(
                task_id=task_id,
                ref="result:second-read",
                payload={
                    "research_id": ctx.research_id,
                    "status": "ok",
                    "tool": "analysis.result",
                    "result_ref": "result:second-read",
                    "data": {"binding": second, "value": {}},
                },
            )
        )
        session.flush()
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        result = snapshot(session, research, discussion_target=binding())
        entry = next(item for item in result.entries if item.id == f"task:{task_id}:claim:0")
        assert [scope.model_dump() for scope in entry.bindings] == [binding(), second]
        assert entry.content == claim()["text"]
        assert entry.basis == "inference"
        assert entry.status == "active"
        assert entry.applicability == "other_scope"
        assert entry.review_reasons == []


def test_correction_and_retirement_retain_original_result_scope(tools):
    ctx, store, task_id = saved_task(tools)
    original_id = f"task:{task_id}:/result/result_interpretations/0/claims/0"
    with tools.service.database.session() as session:
        for revision, item in enumerate(
            [
                MemoryEntry(
                    id="corrected",
                    kind="researcher_note",
                    action="correct",
                    content="Corrected interpretation.",
                    text="Corrected interpretation.",
                    supersedes=original_id,
                    source_task=task_id,
                    qualification=claim()["qualification"],
                    limitations=payload()["result"]["result_interpretations"][0]["limitations"],
                ),
                MemoryEntry(
                    id="retired",
                    kind="researcher_note",
                    action="retire",
                    content="Unsupported interpretation.",
                    text="Rejected: unsupported.",
                    supersedes="corrected",
                    source_task=task_id,
                    qualification=claim()["qualification"],
                    limitations=payload()["result"]["result_interpretations"][0]["limitations"],
                ),
            ],
            start=1,
        ):
            # The current writer persists inherited caveats. Explicit null/[] in
            # a saved row means cleared content, not an instruction to inherit.
            session.add(
                MemoryRow(
                    id=item.id,
                    research_id=ctx.research_id,
                    revision=revision,
                    payload=item.model_dump(),
                )
            )
        session.commit()
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        result = snapshot(session, research, discussion_target=binding())
        by_id = {entry.id: entry for entry in result.entries}
        assert by_id[original_id].status == "superseded"
        assert by_id["corrected"].status == "superseded"
        retired = by_id["retired"]
        assert retired.action == "retire"
        assert retired.content == "Unsupported interpretation."
        assert retired.bindings[0].model_dump() == binding()
        assert retired.basis == "inference"
        assert retired.qualification == claim()["qualification"]
        assert (
            retired.limitations == payload()["result"]["result_interpretations"][0]["limitations"]
        )


def test_each_interpretation_uses_its_own_original_artifact_in_a_multi_result_turn():
    original = payload()
    other = deepcopy(original["result"]["result_interpretations"][0])
    other["result_ref"] = "result:second-read"
    original["result"]["result_interpretations"].append(other)
    second_binding = binding(
        analysis_plan="second-plan",
        analysis_result="second-result",
        analysis_input_job="second-input-job",
        analysis_input_id="second-input",
        analysis_content_result_id="second-result-content",
    )
    original["artifacts"]["result:second-read"] = {
        "tool": "analysis.result",
        "status": "ok",
        "data": {"binding": second_binding, "value": {}},
    }
    original["input"]["view"] = binding(analysis_plan="unrelated-browsing")
    descriptors = interpretation_provenance("T", original)
    assert [value["binding"]["analysis_plan"] for value in descriptors] == [
        "synthetic-plan",
        "synthetic-plan",
        "second-plan",
        "second-plan",
    ]
    entries = interpretation_entries("T", original, binding())
    assert all(entry.status == "active" for entry in entries)
    assert [entry.applicability for entry in entries] == [
        "matches",
        "matches",
        "other_scope",
        "other_scope",
    ]
    assert "second-result-content" in entries[2].text
    assert "unrelated-browsing" not in "\n".join(entry.text for entry in entries)


def test_missing_artifacts_never_borrow_a_global_task_target():
    original = payload()
    original["input"]["view"] = binding()
    original["artifacts"] = {}
    descriptors = interpretation_provenance("T", original)
    assert descriptors[0]["binding_fields_missing"] == list(BINDING_FIELDS)
    assert all(value is None for value in descriptors[0]["binding"].values())
