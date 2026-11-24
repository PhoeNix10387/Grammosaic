"""Exact judgment checks resolve only the changes actually considered."""

from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from grammosaic.app.storage import MemoryRow
from grammosaic.assistant.tasks.memory import directory
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.records import SaveResearchRecord
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def command(**changes):
    return {
        "operation_id": str(uuid4()),
        "record_type": "reason",
        "title": "Synthetic check",
        "summary": "Synthetic scientific interpretation",
        "content": "Synthetic reasoning.",
        "basis": "inference",
        **changes,
    }


@pytest.fixture
def setup_review(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Synthetic judgment review",
        ),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    evidence = call(tools, ctx, "research.context")
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {},
        artifact=evidence.model_dump(mode="json"),
    )
    refs = [evidence.result_ref]
    target = call(
        tools, ctx, "research.record.save", **command(record_type="finding", evidence_refs=refs)
    ).data["value"]
    objection = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            challenges_record_ids=[target["id"]],
            summary="Overall estimates do not establish within-family relationships.",
        ),
    ).data["value"]
    return ctx, refs, target, objection


def review(target, objection, outcome="retain", **changes):
    return dict(
        reviewed_record_id=target["id"],
        trigger_record_ids=[objection["id"]],
        outcome=outcome,
        reason="The saved overall result supports this limited scope.",
        **changes,
    )


def read(tools, ctx, identity):
    return call(tools, ctx, "research.record.read", record_id=identity).data["value"]


def unresolved(tools, ctx, identity):
    from grammosaic.research.records import read_records, unresolved_challenges

    with tools.service.database.session() as session:
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        return {
            item.id for item in unresolved_challenges(read_records(session, research), identity)
        }


def test_retain_is_idempotent_preserves_directory_and_does_not_duplicate_finding(
    tools, setup_review
):
    ctx, refs, target, objection = setup_review
    args = command(evidence_refs=refs, judgment_review=review(target, objection))
    saved = call(tools, ctx, "research.record.save", **args)
    checked = saved.data["value"]
    assert call(tools, ctx, "research.record.save", **args).data["value"]["id"] == checked["id"]
    assert read(tools, ctx, target["id"])["content"] == target["content"]
    assert unresolved(tools, ctx, target["id"]) == set()
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    assert len([item for item in memory if item["record_type"] == "finding"]) == 1
    assert (
        next(item for item in directory(memory) if item["id"] == checked["id"])["judgment_review"]
        == checked["judgment_review"]
    )
    for result in (saved, call(tools, ctx, "research.record.read", record_id=checked["id"])):
        assert (
            compact(result.model_dump(mode="json"))["data"]["value"]["judgment_review"]
            == checked["judgment_review"]
        )
    with tools.service.database.session() as session:
        rows = list(
            session.scalars(select(MemoryRow).where(MemoryRow.research_id == ctx.research_id))
        )
        assert len(rows) == 3
        assert (
            next(row for row in rows if row.id == checked["id"]).payload["judgment_review"]
            == checked["judgment_review"]
        )
    new = call(
        tools,
        ctx,
        "research.record.save",
        **command(challenges_record_ids=[target["id"]], summary="New measurement objection."),
    ).data["value"]
    assert unresolved(tools, ctx, target["id"]) == {new["id"]}


def test_explicit_narrow_revision_keeps_same_evidence_and_other_objections(tools, setup_review):
    ctx, refs, target, objection = setup_review
    other = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            challenges_record_ids=[target["id"]], summary="Measurement meaning remains uncertain."
        ),
    ).data["value"]
    call(
        tools,
        ctx,
        "research.record.save",
        **command(evidence_refs=refs, judgment_review=review(target, objection, "pending")),
    )
    assert read(tools, ctx, target["id"])["status"] == "needs_review"
    revised = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="correct",
            supersedes=target["id"],
            evidence_refs=refs,
            content="The overall estimate does not answer within-family association.",
            judgment_review=review(target, objection, "revise"),
        ),
    ).data["value"]
    assert revised["evidence_refs"] == target["evidence_refs"]
    assert revised["status"] == "active"
    assert read(tools, ctx, target["id"])["status"] == "superseded"
    assert unresolved(tools, ctx, revised["id"]) == {other["id"]}


@pytest.mark.parametrize("outcome", ["coexist", "pending"])
def test_coexist_keeps_original_and_pending_keeps_objection(tools, setup_review, outcome):
    ctx, refs, target, objection = setup_review
    extra = {}
    if outcome == "coexist":
        alternative = call(
            tools,
            ctx,
            "research.record.save",
            **command(
                record_type="finding",
                evidence_refs=refs,
                content="A distinct conditional interpretation remains available.",
            ),
        ).data["value"]
        extra["resulting_record_id"] = alternative["id"]
    checked = call(
        tools,
        ctx,
        "research.record.save",
        **command(evidence_refs=refs, judgment_review=review(target, objection, outcome, **extra)),
    ).data["value"]
    assert checked["record_type"] == "reason"
    assert read(tools, ctx, target["id"])["status"] == (
        "needs_review" if outcome == "pending" else "active"
    )
    assert unresolved(tools, ctx, target["id"]) == (
        {objection["id"]} if outcome == "pending" else set()
    )


def test_withdraw_keeps_historical_chain_and_evidence(tools, setup_review):
    ctx, refs, target, objection = setup_review
    withdrawn = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="retire",
            supersedes=target["id"],
            evidence_refs=refs,
            judgment_review=review(target, objection, "withdraw"),
        ),
    ).data["value"]
    original = read(tools, ctx, target["id"])
    assert original["superseded_by"] == withdrawn["id"]
    assert original["content"] == target["content"]
    assert original["evidence_refs"] == refs
    assert withdrawn["action"] == "retire"
    assert withdrawn["judgment_review"]["reason"]


@pytest.mark.parametrize(
    "field", ["reviewed_record_id", "trigger_record_ids", "resulting_record_id"]
)
@pytest.mark.parametrize("foreign", [False, True])
def test_review_references_must_exist_in_same_research(tools, setup_review, field, foreign):
    ctx, refs, target, objection = setup_review
    identity = "missing-record"
    if foreign:
        other = begin(tools)
        store = TaskStore(tools.service, tools.config)
        task = store.command(
            other.owner,
            other.research_id,
            "start",
            StartTask(
                operation_id=str(uuid4()),
                expected_version=other.research["version"],
                question="Separate synthetic research",
            ),
        )
        assert store.write(task["id"], task["generation"], "started", {}, status="running")
        other.task_id, other.task_generation = task["id"], task["generation"]
        # A second isolated research has its own exact record namespace.
        identity = call(tools, other, "research.record.save", **command()).data["value"]["id"]
    payload = review(target, objection, "coexist" if field == "resulting_record_id" else "retain")
    payload[field] = [identity] if field == "trigger_record_ids" else identity
    assert (
        tools.call(
            ctx, "research.record.save", command(evidence_refs=refs, judgment_review=payload)
        ).status
        == "error"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"trigger_record_ids": []},
        {"trigger_record_ids": [" "]},
        {"reason": " "},
        {"outcome": "approved"},
        {"reviewed_record_id": " "},
    ],
)
def test_review_contract_rejects_unreadable_or_ambiguous_checks(changes):
    payload = {**review({"id": "judgment"}, {"id": "objection"}), **changes}
    with pytest.raises(ValidationError):
        SaveResearchRecord.model_validate(command(judgment_review=payload))
    with pytest.raises(ValidationError):
        MemoryEntry.model_validate(
            dict(id="bad", kind="suggestion", text="x", judgment_review=payload)
        )


@pytest.mark.parametrize("outcome", ["revise", "withdraw"])
def test_revision_and_withdrawal_require_matching_action_and_exact_target(outcome):
    payload = review({"id": "judgment"}, {"id": "objection"}, outcome)
    with pytest.raises(ValidationError):
        SaveResearchRecord.model_validate(command(judgment_review=payload))
    with pytest.raises(ValidationError):
        SaveResearchRecord.model_validate(
            command(
                record_type="finding",
                action="correct" if outcome == "revise" else "retire",
                supersedes="different-judgment",
                judgment_review=payload,
            )
        )


def test_objection_correction_preserves_edge_until_explicitly_cleared(tools, setup_review):
    ctx, _, target, objection = setup_review
    args = command(
        action="correct",
        supersedes=objection["id"],
        content="A clearer statement of the original objection.",
    )
    corrected = call(tools, ctx, "research.record.save", **args).data["value"]
    assert corrected["challenges_record_ids"] == [target["id"]]
    assert unresolved(tools, ctx, target["id"]) == {corrected["id"]}
    assert (
        tools.call(ctx, "research.record.save", {**args, "challenges_record_ids": []}).status
        == "error"
    )
    cleared = call(
        tools,
        ctx,
        "research.record.save",
        **command(action="correct", supersedes=corrected["id"], challenges_record_ids=[]),
    ).data["value"]
    assert cleared["challenges_record_ids"] == []
    assert unresolved(tools, ctx, target["id"]) == set()


def test_explicit_check_correction_can_reopen_retained_judgment(tools, setup_review):
    ctx, refs, target, objection = setup_review
    retained = call(
        tools,
        ctx,
        "research.record.save",
        **command(evidence_refs=refs, judgment_review=review(target, objection)),
    ).data["value"]
    pending = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            action="correct",
            supersedes=retained["id"],
            evidence_refs=refs,
            judgment_review=review(target, objection, "pending"),
        ),
    ).data["value"]
    assert pending["judgment_review"]["outcome"] == "pending"
    assert read(tools, ctx, target["id"])["status"] == "needs_review"
    assert unresolved(tools, ctx, target["id"]) == {objection["id"]}


def test_prose_correction_keeps_historical_check_disposition(tools, setup_review):
    ctx, refs, target, objection = setup_review
    retained = call(
        tools,
        ctx,
        "research.record.save",
        **command(evidence_refs=refs, judgment_review=review(target, objection)),
    ).data["value"]
    edited = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            action="correct",
            supersedes=retained["id"],
            content="A clearer explanation of the check.",
        ),
    ).data["value"]
    assert edited["supersedes"] == retained["id"]
    assert unresolved(tools, ctx, target["id"]) == set()
    assert read(tools, ctx, target["id"])["status"] == "active"
    assert read(tools, ctx, retained["id"])["judgment_review"] == retained["judgment_review"]


def test_retiring_later_check_exposes_earlier_pending_disposition(tools, setup_review):
    ctx, refs, target, objection = setup_review
    call(
        tools,
        ctx,
        "research.record.save",
        **command(evidence_refs=refs, judgment_review=review(target, objection, "pending")),
    )
    retained = call(
        tools,
        ctx,
        "research.record.save",
        **command(evidence_refs=refs, judgment_review=review(target, objection)),
    ).data["value"]
    assert read(tools, ctx, target["id"])["status"] == "active"
    call(
        tools,
        ctx,
        "research.record.save",
        **command(
            action="retire", supersedes=retained["id"], content="This check no longer applies."
        ),
    )
    assert read(tools, ctx, target["id"])["status"] == "needs_review"
    assert unresolved(tools, ctx, target["id"]) == {objection["id"]}


def test_new_evidence_receipt_does_not_resolve_unhandled_objection(tools, setup_review):
    ctx, refs, target, objection = setup_review
    source = call(tools, ctx, "research.record.read", record_id=objection["id"])
    store = TaskStore(tools.service, tools.config)
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {},
        artifact=source.model_dump(mode="json"),
    )
    assert source.result_ref not in refs
    corrected = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="correct",
            supersedes=target["id"],
            evidence_refs=[source.result_ref],
            content="A reworded interpretation with a new receipt.",
        ),
    ).data["value"]
    assert corrected["evidence_refs"] != refs
    assert unresolved(tools, ctx, corrected["id"]) == {objection["id"]}


def test_retain_cannot_repair_missing_original_binding(tools, setup_review):
    ctx, refs, target, objection = setup_review
    # Simulate a historical saved original with an incomplete frozen result binding.
    # Keep the check's own evidence valid so scientific disposition and technical
    # availability can be assessed independently.
    from grammosaic.research.records import _task_records

    historical, _ = _task_records(
        ctx.task_id,
        {
            "result": {
                "claims": [
                    {
                        "text": "An original saved-result interpretation.",
                        "basis": "inference",
                        "analysis_fact_refs": ["result:missing-original"],
                    }
                ]
            }
        },
        {},
        None,
    )
    assert historical[0].status == "needs_review"
    with tools.service.database.session() as session:
        row = session.get(MemoryRow, target["id"])
        row.payload = {
            **row.payload,
            "status": historical[0].status,
            "review_reasons": historical[0].review_reasons,
            "bindings": [binding.model_dump(mode="json") for binding in historical[0].bindings],
        }
        session.commit()
    before = read(tools, ctx, target["id"])
    assert before["status"] == "needs_review"
    call(
        tools,
        ctx,
        "research.record.save",
        **command(evidence_refs=refs, judgment_review=review(target, objection)),
    )
    after = read(tools, ctx, target["id"])
    assert after["status"] == "needs_review"
    assert after["review_reasons"]


def test_successive_revisions_keep_all_previously_addressed_exact_objections(tools, setup_review):
    ctx, refs, target, first_objection = setup_review
    second_objection = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            challenges_record_ids=[target["id"]], summary="Another independent scope limitation."
        ),
    ).data["value"]
    first_revision = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="correct",
            supersedes=target["id"],
            evidence_refs=refs,
            content="The interpretation now addresses the first limitation.",
            judgment_review=review(target, first_objection, "revise"),
        ),
    ).data["value"]
    assert unresolved(tools, ctx, first_revision["id"]) == {second_objection["id"]}
    second_revision = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="correct",
            supersedes=first_revision["id"],
            evidence_refs=refs,
            content="The interpretation now addresses both independent limitations.",
            judgment_review=review(first_revision, second_objection, "revise"),
        ),
    ).data["value"]
    assert unresolved(tools, ctx, second_revision["id"]) == set()
