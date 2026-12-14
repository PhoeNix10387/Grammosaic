"""Scientific concerns and stopping judgments reuse attributed research records."""

from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from grammosaic.app.storage import CodeRunRow, MemoryRow
from grammosaic.assistant.tasks.memory import directory
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.records import SaveResearchRecord
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.fixture
def active(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Synthetic scientific review",
        ),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    return ctx, store


def concern(status="open"):
    return {
        "question": "Can the measurement support a behavioral interpretation?",
        "why_it_matters": "Norms and observed behavior support different conclusions.",
        "status": status,
        "conclusion_impact": "The behavioral interpretation remains uncertain.",
        "next_step_or_reason": "Read the original measurement definition.",
        "expected_answer_change": None,
    }


def closure(outcome="evidence_limited"):
    return {
        "outcome": outcome,
        "answer": "The synthetic evidence describes norms in the original sample.",
        "stop_reason": "Available evidence cannot answer the behavioral question.",
        "remaining_uncertainties": ["Behavior outside the original sample is unknown."],
    }


def command(**changes):
    return {
        "operation_id": str(uuid4()),
        "record_type": "reason",
        "title": "Synthetic scientific review",
        "summary": "The scientific interpretation has an explicit limitation.",
        "content": "Full synthetic explanation with the original evidence identity.",
        "basis": "inference",
        **changes,
    }


@pytest.mark.parametrize("status", ["open", "addressed", "unavailable", "not_applicable"])
def test_concern_round_trip_keeps_disposition_in_memory_and_compact_receipts(tools, active, status):
    ctx, _ = active
    args = command(concern=concern(status))
    saved = call(tools, ctx, "research.record.save", **args)
    value = saved.data["value"]
    assert value["concern"] == args["concern"]
    repeated = call(tools, ctx, "research.record.save", **args)
    assert repeated.data["value"]["id"] == value["id"]
    read = call(tools, ctx, "research.record.read", record_id=value["id"])
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    assert (
        next(entry for entry in memory if entry["id"] == value["id"])["concern"] == args["concern"]
    )
    for result in (saved, read):
        projected = compact(result.model_dump(mode="json"))
        assert projected["data"]["value"]["concern"] == args["concern"]
    with tools.service.database.session() as session:
        rows = list(
            session.scalars(select(MemoryRow).where(MemoryRow.research_id == ctx.research_id))
        )
        assert len(rows) == 1
        assert rows[0].payload["concern"] == args["concern"]


@pytest.mark.parametrize("outcome", ["supported", "evidence_limited", "incomplete"])
def test_closure_retains_answer_uncertainties_and_linked_unavailable_concern(
    tools, active, outcome
):
    ctx, _ = active
    unresolved = call(
        tools, ctx, "research.record.save", **command(concern=concern("unavailable"))
    ).data["value"]
    args = command(
        closure_review=closure(outcome),
        related_record_ids=[unresolved["id"]],
    )
    saved = call(tools, ctx, "research.record.save", **args)
    result = call(tools, ctx, "research.record.read", record_id=saved.data["value"]["id"])
    value = result.data["value"]
    assert value["closure_review"] == args["closure_review"]
    assert value["related_record_ids"] == [unresolved["id"]]
    assert (
        compact(saved.model_dump(mode="json"))["data"]["value"]["closure_review"]
        == args["closure_review"]
    )
    # Record validity and scientific judgment are independent: unavailable is
    # retained even when the researcher can support a narrower answer.
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    assert next(e for e in memory if e["id"] == unresolved["id"])["concern"]["status"] == (
        "unavailable"
    )
    assert (
        next(e for e in memory if e["id"] == value["id"])["closure_review"]
        == args["closure_review"]
    )


def test_corrected_basis_marks_concern_and_closure_for_review_without_rewriting_result(
    tools, active
):
    ctx, store = active
    binding = {
        "analysis_contract": "synthetic-contract",
        "analysis_plan": "original-plan",
        "analysis_revision": 1,
        "analysis_input_job": "original-job",
        "analysis_input_id": "original-input",
        "analysis_result": "original-result",
        "analysis_content_result_id": "original-content-result",
    }
    evidence = {
        "status": "ok",
        "tool": "analysis.result",
        "result_ref": "result:synthetic-original",
        "research_id": ctx.research_id,
        "data": {"binding": binding, "value": {}},
    }
    ctx.results[evidence["result_ref"]] = evidence
    assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=evidence)
    finding = call(
        tools,
        ctx,
        "research.record.save",
        **command(record_type="finding", evidence_refs=[evidence["result_ref"]]),
    ).data["value"]
    assessment = call(
        tools,
        ctx,
        "research.record.save",
        **command(concern=concern("addressed"), related_record_ids=[finding["id"]]),
    ).data["value"]
    closed = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            closure_review=closure(),
            evidence_refs=[evidence["result_ref"]],
            related_record_ids=[assessment["id"]],
        ),
    ).data["value"]
    assert closed["bindings"] == [binding]
    correction = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="correct",
            supersedes=finding["id"],
            evidence_refs=[evidence["result_ref"]],
            content="Corrected interpretation of the same original synthetic result.",
        ),
    )
    affected = {item["record_id"]: item for item in correction.data["feedback"]["affected_records"]}
    assert affected[assessment["id"]]["status"] == "needs_review"
    assert affected[closed["id"]]["status"] == "needs_review"
    for before in (assessment, closed):
        after = call(tools, ctx, "research.record.read", record_id=before["id"]).data["value"]
        assert after["status"] == "needs_review"
        for field in ("concern", "closure_review", "related_record_ids", "bindings", "content"):
            assert after[field] == before[field]
    assert correction.data["value"]["bindings"] == [binding]


@pytest.mark.parametrize(
    "old_text,new_text,action",
    [
        ("The association disappears after excluding a family.",
         "The estimate remains similar; its interval is wider.", "correct"),
        ("Composition explains the adjusted difference.",
         "The descriptive comparison does not identify that explanation.", "retire"),
        ("There is no strategy association.",
         "Strategy choice remains unresolved in the available sample.", "correct"),
    ],
)
def test_closure_does_not_replace_findings_but_explicit_revision_updates_consumers(
    tools, active, old_text, new_text, action
):
    from grammosaic.research.memory_contracts import record_reading

    ctx, store = active
    evidence = {
        "status": "ok", "tool": "analysis.result", "result_ref": "result:stored-summary",
        "research_id": ctx.research_id,
        "data": {"value": {"estimate": .107, "interval": [.020, .188]}},
    }
    ctx.results[evidence["result_ref"]] = evidence
    assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=evidence)
    original = call(tools, ctx, "research.record.save", **command(
        record_type="finding", summary=old_text, content=old_text,
        evidence_refs=[evidence["result_ref"]],
    )).data["value"]
    closed = call(tools, ctx, "research.record.save", **command(
        record_type="finding", closure_review={**closure(), "answer": new_text},
        summary=new_text, content=new_text, related_record_ids=[original["id"]],
        evidence_refs=[evidence["result_ref"]],
    ))
    assert closed.data["feedback"]["reading_role"] == "closure"
    assert "did not revise any finding" in closed.data["feedback"]["instruction"]
    old = call(tools, ctx, "research.record.read", record_id=original["id"]).data["value"]
    assert old["status"] == "active" and old["content"] == old_text

    revised = call(tools, ctx, "research.record.save", **command(
        record_type="finding", action=action, supersedes=original["id"],
        summary=new_text, content=new_text, evidence_refs=[evidence["result_ref"]],
    )).data["value"]
    old = call(tools, ctx, "research.record.read", record_id=original["id"]).data["value"]
    assert old["status"] == "superseded" and old["superseded_by"] == revised["id"]
    assert old["content"] == old_text  # Historical scientific wording is preserved.
    closing = call(tools, ctx, "research.record.read", record_id=closed.data["value"]["id"])
    assert closing.data["value"]["status"] == "needs_review"
    values = call(tools, ctx, "research.memory").data["value"]["entries"]
    entries = [MemoryEntry.model_validate(value) for value in values]
    projected = {item["id"]: item for item in directory(entries)}
    expected = "history" if action == "retire" else "current"
    assert projected[revised["id"]]["reading_role"] == expected
    assert record_reading(revised) == expected
    current_findings = [entry for entry in entries if record_reading(entry) == "current"]
    assert all(entry.content != old_text for entry in current_findings)
    assert any(entry.content == new_text for entry in current_findings) == (action == "correct")
    assert closed.data["value"]["closure_review"] == closing.data["value"]["closure_review"]


@pytest.mark.parametrize(
    "payload",
    [
        {"concern": concern("passed")},
        {"concern": {**concern(), "question": "  "}},
        {"concern": {**concern(), "why_it_matters": ""}},
        {"concern": {**concern(), "conclusion_impact": "  "}},
        {"concern": {**concern(), "next_step_or_reason": ""}},
        {"closure_review": closure("passed")},
        {"closure_review": {**closure(), "answer": "  "}},
        {"closure_review": {**closure(), "stop_reason": ""}},
        {"closure_review": {**closure(), "remaining_uncertainties": ["  "]}},
    ],
)
def test_scientific_review_boundary_rejects_pass_flags_and_empty_explanations(payload):
    with pytest.raises(ValidationError):
        SaveResearchRecord.model_validate(command(**payload))


def test_persisted_review_uses_same_validated_contract_as_save():
    with pytest.raises(ValidationError):
        MemoryEntry.model_validate(
            {
                "id": "invalid-saved-assessment",
                "kind": "suggestion",
                "text": "Saved scientific assessment",
                "concern": concern("passed"),
            }
        )


def test_tentative_question_and_proposed_check_round_trip_without_claiming_work(tools, active):
    ctx, _ = active
    hypothesis = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            judgment_kind="hypothesis",
            research_question="Does the overall pattern also hold within families?",
            summary="A within-family association is possible but has not been established.",
        ),
    ).data["value"]
    assert hypothesis["kind"] == "suggestion"
    assert hypothesis["evidence_refs"] == hypothesis["bindings"] == []
    proposed = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            related_record_ids=[hypothesis["id"]],
            research_question=hypothesis["research_question"],
            concern={
                **concern(),
                "question": "Is within-family support sufficient?",
                "next_step_or_reason": "Inspect within-family variation before fitting.",
                "expected_answer_change": "Sparse variation would restrict the answer to "
                "between-family patterns; adequate variation would permit a within-family check.",
            },
        ),
    ).data["value"]
    assert proposed["motivates"] == []
    assert proposed["related_record_ids"] == [hypothesis["id"]]
    for original in (hypothesis, proposed):
        read = call(tools, ctx, "research.record.read", record_id=original["id"])
        assert read.data["value"] == original
        projected = compact(read.model_dump(mode="json"))["data"]["value"]
        for field in ("judgment_kind", "research_question", "concern"):
            assert projected.get(field) == original.get(field)
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    assert next(e for e in memory if e["id"] == hypothesis["id"])["judgment_kind"] == "hypothesis"
    assert next(e for e in memory if e["id"] == proposed["id"])["concern"] == proposed["concern"]
    for target in (
        {"kind": "analysis", "id": "proposed-analysis"},
        {"kind": "code", "id": "unexecuted-check"},
    ):
        invalid = tools.call(ctx, "research.record.save", command(motivates=[target]))
        assert invalid.status == "error"
    with tools.service.database.session() as session:
        session.add(
            CodeRunRow(
                id="actual-saved-check",
                research_id=ctx.research_id,
                operation_id=str(uuid4()),
                payload={"artifacts": []},
            )
        )
        session.commit()
    completed = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            action="correct",
            supersedes=proposed["id"],
            related_record_ids=[hypothesis["id"]],
            concern={
                **proposed["concern"],
                "status": "addressed",
                "conclusion_impact": "Sparse variation limits a within-family answer.",
                "next_step_or_reason": "The saved support check establishes the limitation.",
            },
            motivates=[{"kind": "code", "id": "actual-saved-check"}],
        ),
    ).data["value"]
    assert completed["motivates"] == [
        {"kind": "code", "id": "actual-saved-check", "artifact_name": None}
    ]
    assert completed["concern"]["status"] == "addressed"


@pytest.mark.parametrize("judgment_kind", [None, "observation", "interpretation"])
def test_hypothesis_cannot_be_promoted_without_actual_support(tools, active, judgment_kind):
    ctx, _ = active
    original = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            judgment_kind="hypothesis",
            research_question="Could this be an association?",
        ),
    ).data["value"]
    changed = command(
        record_type="finding",
        judgment_kind=judgment_kind,
        action="correct",
        supersedes=original["id"],
    )
    assert tools.call(ctx, "research.record.save", changed).status == "error"
    # Omission preserves tentative status and question, rather than converting
    # a wording correction into an evidence-supported finding.
    corrected = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="correct",
            supersedes=original["id"],
        ),
    ).data["value"]
    assert corrected["judgment_kind"] == "hypothesis"
    assert corrected["research_question"] == original["research_question"]
    retired = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="retire",
            supersedes=corrected["id"],
            judgment_kind=None,
            research_question=None,
        ),
    ).data["value"]
    assert retired["action"] == "retire"
    assert retired["judgment_kind"] is retired["research_question"] is None
    old = call(tools, ctx, "research.record.read", record_id=original["id"]).data["value"]
    compact_old = directory([old], include_superseded_content=False)[0]
    assert "judgment_kind" not in compact_old and "research_question" not in compact_old


@pytest.mark.parametrize("judgment_kind", ["observation", "interpretation"])
def test_supported_classification_retains_original_evidence_identity(tools, active, judgment_kind):
    ctx, store = active
    original = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            judgment_kind="hypothesis",
            research_question="Original question?",
        ),
    ).data["value"]
    source = call(tools, ctx, "research.context")
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {},
        artifact=source.model_dump(mode="json"),
    )
    supported = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            judgment_kind=judgment_kind,
            action="correct",
            supersedes=original["id"],
            evidence_refs=[source.result_ref],
            research_question="Revised question?",
        ),
    ).data["value"]
    assert supported["kind"] == "evidence"
    assert supported["judgment_kind"] == judgment_kind
    assert supported["research_question"] == "Revised question?"
    updated = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            action="correct",
            supersedes=supported["id"],
            research_question=None,
        ),
    ).data["value"]
    assert updated["evidence_refs"] == supported["evidence_refs"]
    assert updated["bindings"] == supported["bindings"]
    assert updated["judgment_kind"] == judgment_kind
    assert updated["research_question"] is None


@pytest.mark.parametrize(
    "fields",
    [
        {"judgment_kind": "observation"},
        {"record_type": "finding", "judgment_kind": "proven"},
        {"research_question": "  "},
        {"concern": {**concern(), "expected_answer_change": " "}},
    ],
)
def test_judgment_contract_rejects_invalid_scientific_labels_and_empty_fields(fields):
    with pytest.raises(ValidationError):
        SaveResearchRecord.model_validate(command(**fields))


def test_retry_distinguishes_omitted_question_from_explicit_clear(tools, active):
    ctx, _ = active
    original = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            judgment_kind="hypothesis",
            research_question="Open question?",
        ),
    ).data["value"]
    args = command(record_type="finding", action="correct", supersedes=original["id"])
    saved = call(tools, ctx, "research.record.save", **args).data["value"]
    assert call(tools, ctx, "research.record.save", **args).data["value"]["id"] == saved["id"]
    assert (
        tools.call(ctx, "research.record.save", {**args, "research_question": None}).status
        == "error"
    )
    assert (
        tools.call(ctx, "research.record.save", {**args, "judgment_kind": None}).status == "error"
    )


@pytest.mark.parametrize("action", ["correct", "retire"])
def test_expert_text_correction_preserves_tentative_classification_and_question(
    tools, active, action
):
    from grammosaic.app.research.memory import HostMemoryService
    from grammosaic.app.research.memory_contracts import MemoryCorrection

    ctx, _ = active
    original = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            record_type="finding",
            judgment_kind="hypothesis",
            research_question="Original question?",
        ),
    ).data["value"]
    memory = HostMemoryService(tools.service)
    current = memory.read(ctx.owner, ctx.research_id)
    updated = memory.correct(
        ctx.owner,
        ctx.research_id,
        MemoryCorrection(
            operation_id=str(uuid4()),
            expected_version=current.version,
            snapshot_token=current.snapshot_token,
            discussion_target=None,
            entry_id=original["id"],
            action=action,
            text="Expert clarification of tentative idea.",
        ),
    )
    replacement = next(e for e in updated.entries if e.supersedes == original["id"])
    assert replacement.judgment_kind == "hypothesis"
    assert replacement.research_question == original["research_question"]
    assert replacement.evidence_refs == []


def test_challenges_keep_exact_target_without_falsifying_or_following_replacement(tools, active):
    ctx, _ = active
    target_args = command()
    target = call(tools, ctx, "research.record.save", **target_args).data["value"]
    objection_args = command(
        challenges_record_ids=[target["id"]],
        concern=concern("open"),
        reconsider_when="A definition check resolves the measurement disagreement.",
    )
    objection = call(tools, ctx, "research.record.save", **objection_args).data["value"]
    assert (
        call(tools, ctx, "research.record.save", **objection_args).data["value"]["id"]
        == objection["id"]
    )
    assert (
        call(tools, ctx, "research.record.read", record_id=target["id"]).data["value"]["status"]
        == "active"
    )
    refreshed = call(tools, ctx, "research.record.save", **target_args)
    assert refreshed.data["feedback"]["unresolved_challenges"][0]["record_id"] == objection["id"]
    replacement = call(
        tools,
        ctx,
        "research.record.save",
        **command(action="correct", supersedes=target["id"], content="A narrowed interpretation."),
    ).data["value"]
    after = call(tools, ctx, "research.record.read", record_id=objection["id"]).data["value"]
    assert after["status"] == "active"
    assert after["challenges_record_ids"] == [target["id"]]
    assert replacement["status"] == "active"
    historical = call(
        tools, ctx, "research.record.save", **command(challenges_record_ids=[target["id"]])
    )
    assert historical.data["feedback"]["challenges"][0]["replacement_id"] == replacement["id"]
    for changes in (
        {"challenges_record_ids": ["missing-record"]},
        {"challenges_record_ids": [replacement["id"]], "related_record_ids": [replacement["id"]]},
    ):
        assert tools.call(ctx, "research.record.save", command(**changes)).status == "error"


def test_correction_preserves_omitted_caveats_and_allows_explicit_clear(tools, active):
    ctx, _ = active
    original = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            qualification="Original sample only",
            limitations=["Sparse within-family support"],
            reconsider_when="New within-family observations become available.",
        ),
    ).data["value"]
    args = command(action="correct", supersedes=original["id"])
    preserved = call(tools, ctx, "research.record.save", **args).data["value"]
    for field in ("qualification", "limitations", "reconsider_when"):
        assert preserved[field] == original[field]
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    assert next(entry for entry in memory if entry["id"] == preserved["id"])["qualification"] == (
        "Original sample only"
    )
    assert (
        tools.call(ctx, "research.record.save", {**args, "reconsider_when": None}).status == "error"
    )
    cleared = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            action="correct",
            supersedes=preserved["id"],
            qualification="",
            limitations=[],
            reconsider_when=None,
        ),
    ).data["value"]
    assert cleared["qualification"] == ""
    assert cleared["limitations"] == []
    assert cleared["reconsider_when"] is None
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    reread = next(entry for entry in memory if entry["id"] == cleared["id"])
    assert reread["qualification"] == "" and reread["limitations"] == []
    assert reread["reconsider_when"] is None
    assert (
        call(tools, ctx, "research.record.read", record_id=cleared["id"]).data["value"] == cleared
    )


def test_expert_correction_preserves_concern_closure_objections_and_reopen_condition(tools, active):
    from grammosaic.app.research.memory import HostMemoryService
    from grammosaic.app.research.memory_contracts import MemoryCorrection

    ctx, _ = active
    target = call(tools, ctx, "research.record.save", **command()).data["value"]
    original = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            challenges_record_ids=[target["id"]],
            concern=concern("unavailable"),
            closure_review=closure(),
            reconsider_when="New source definition becomes available.",
            qualification="Original measurement only",
            limitations=["Definition unresolved"],
        ),
    ).data["value"]
    service = HostMemoryService(tools.service)
    current = service.read(ctx.owner, ctx.research_id)
    correction = MemoryCorrection(
        operation_id=str(uuid4()),
        expected_version=current.version,
        snapshot_token=current.snapshot_token,
        discussion_target=None,
        entry_id=original["id"],
        action="correct",
        text="Expert narrows the explanation.",
    )
    updated = service.correct(ctx.owner, ctx.research_id, correction)
    replacement = next(e for e in updated.entries if e.supersedes == original["id"])
    for field in (
        "concern",
        "closure_review",
        "challenges_record_ids",
        "reconsider_when",
        "qualification",
        "limitations",
    ):
        assert replacement.model_dump(mode="json")[field] == original[field]
    assert service.correct(ctx.owner, ctx.research_id, correction) == updated


@pytest.mark.parametrize("fields", [{"reconsider_when": " "}, {"challenges_record_ids": [" "]}])
def test_conflict_memory_boundary_rejects_blank_conditions_and_targets(fields):
    with pytest.raises(ValidationError):
        SaveResearchRecord.model_validate(command(**fields))
    with pytest.raises(ValidationError):
        MemoryEntry.model_validate({"id": "bad", "kind": "suggestion", "text": "x", **fields})

def test_source_scope_follows_its_evidence_on_revision(tools, active):
    ctx, store = active
    refs = ["result:published-study", "result:separate-release"]
    for ref in refs:
        receipt = {
            "status": "ok", "tool": "literature.read", "result_ref": ref,
            "research_id": ctx.research_id,
            "data": {"value": {
                "source": {"kind": "web", "url": "https://example.org"},
                "content": {"snippet": "Observed scope."},
            }},
        }
        ctx.results[ref] = receipt
        assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=receipt)
    def save(**fields):
        return call(tools, ctx, "research.record.save", **command(
            record_type="finding", basis="source", **fields)).data["value"]
    scoped = save(evidence_scope="Published analysis sample", evidence_refs=refs[:1])
    assert directory([scoped])[0]["evidence_scope"] == "Published analysis sample"
    same = save(action="correct", supersedes=scoped["id"])
    assert same["evidence_scope"] == scoped["evidence_scope"]
    changed = save(action="correct", supersedes=same["id"], evidence_refs=refs[1:])
    assert changed["evidence_scope"] is None
    assert "not recorded" in directory([changed])[0]["evidence_scope_status"]


def test_correction_keeps_the_subject_but_replaces_the_evidentiary_binding(tools, active):
    ctx, store = active
    fitted = "result:original-fitted-contrast"
    text = "result:source-definition"
    binding = {"analysis_result": "frozen-run"}
    for ref, tool, data in [
        (fitted, "analysis.result", {"binding": binding}),
        (text, "literature.read", {"value": {"source": {"kind": "web", "url": "https://example.org"},
                                             "content": {"text": "An original definition."}}}),
    ]:
        receipt = {"status": "ok", "tool": tool, "result_ref": ref,
                   "research_id": ctx.research_id, "data": data}
        ctx.results[ref] = receipt
        assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=receipt)

    def save(**fields):
        return call(tools, ctx, "research.record.save", **command(
            record_type="finding", basis="inference", **fields)).data["value"]

    original = save(evidence_refs=[fitted])
    assert original["bindings"][0]["analysis_result"] == "frozen-run"
    narrowed = save(action="correct", supersedes=original["id"])
    assert narrowed["bindings"] == original["bindings"]
    replaced = save(action="correct", supersedes=narrowed["id"], evidence_refs=[text])
    reread = call(tools, ctx, "research.record.read", record_id=replaced["id"]).data["value"]
    assert reread["bindings"] == replaced["bindings"] == []
    assert reread["evidence_refs"] == [text]
    assert reread["supersedes"] == narrowed["id"]
    old = call(tools, ctx, "research.record.read", record_id=original["id"]).data["value"]
    assert old["bindings"] == original["bindings"]

def test_source_acquisition_survives_writing_a_judgment_and_receipt_rereads(tools, active):
    ctx, store = active
    root = "result:search-edition"
    from tests.app.test_report_web_sources import web_receipt

    selected = root + "#/data/value/content/summary"
    wrapper = "result:reread-edition"
    original = web_receipt("https://example.org/grammar")
    original.update(status="ok", result_ref=root, research_id=ctx.research_id)
    original["data"]["value"]["content"]["summary"] = "A service summary"
    original["data"]["value"]["reading"]["text_origins"] = {"summary": "search_service_summary"}
    reread = {"tool": "evidence.result", "status": "ok", "result_ref": wrapper,
              "input": {"result_ref": selected}, "research_id": ctx.research_id,
              "data": {"value": original["data"]["value"]["content"]["summary"]}}
    for receipt in (original, reread):
        ctx.results[receipt["result_ref"]] = receipt
        assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=receipt)
    result = call(tools, ctx, "research.record.save", **command(
        record_type="finding", basis="source", evidence_refs=[wrapper],
        evidence_scope="Author's interpretation of the grammatical domain.",
    )).data["value"]
    observed = [{"reference": wrapper, "scope": "search_snippet",
                 "text_origins": {"summary": "search_service_summary"}}]
    assert result["source_readings"] == observed
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    current = next(r for r in memory if r["id"] == result["id"])
    assert current["source_readings"] == observed
    assert current["evidence_scope"] == result["evidence_scope"]


def test_scientific_quantity_survives_fragment_reread_memory_correction_and_report(tools, active):
    from types import SimpleNamespace

    from research_methods.comparison import paired_elpd_difference

    from grammosaic.app.report_narrative import ReportDraft, render_narrative
    from grammosaic.app.report_quantities import quantity_text
    from grammosaic.research.claims import Claim
    from grammosaic.research.quantity_readings import cited_quantities

    ctx, store = active
    before = [{"observation_key": k, "y": 0, "elpd_loo": -4} for k in ("one", "two")]
    after = [dict(row, elpd_loo=v) for row, v in zip(before, [-2, -3], strict=True)]
    paired = paired_elpd_difference(
        before, after, old_task="x", new_task="x", observation_unit="language"
    )
    paired["old"] = {
        "input": {"specification": {"terms": []}},
        "loo": {"result": {"bad_pareto_k_count": 1, "pareto_k_threshold": 0.7}},
    }
    paired["new"] = {
        "input": {
            "specification": {"terms": [{"variable_id": "lineage"}]},
            "measurements": [{"variable_id": "lineage", "name": "世系类型"}],
        },
        "loo": {"result": {"bad_pareto_k_count": 0, "pareto_k_threshold": 0.7}},
    }
    for row, k in zip(paired["pointwise"], (0.5, 0.7), strict=True):
        row.update(old_pareto_k=k, new_pareto_k=0.3)
    root = "result:saved-pair"
    ref = root + "#/data/value/value/elpd_new_minus_old"
    wrapper = "result:fragment-copy"
    owned = {"left": {"result_id": "old"}, "right": {"result_id": "new"},
             "value": {**paired, "comparable": True, "reasons": [], "limitations": []}}
    for receipt in [
        {"tool": "analysis.model_comparison", "result_ref": root, "data": {"value": owned}},
        {"tool": "evidence.result", "result_ref": wrapper,
         "input": {"result_ref": ref}, "data": {"value": 3}},
    ]:
        receipt.update(status="ok", research_id=ctx.research_id)
        ctx.results[receipt["result_ref"]] = receipt
        assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=receipt)

    returned = compact(ctx.results[wrapper], result_lookup=ctx.results.get)
    assert returned["data"]["value"] == 3
    assert returned["quantity_readings"][0]["semantics"]["observations"] == 2

    args = command(record_type="finding", evidence_refs=[wrapper])
    saved = call(tools, ctx, "research.record.save", **args).data["value"]
    expected = saved["quantity_readings"]
    assert expected[0]["values"] == {"elpd_new_minus_old": 3.0}
    assert expected[0]["semantics"]["aggregation"] == "sum"
    assert expected[0]["context"] == {
        "left": owned["left"], "right": owned["right"],
        "predictors": {"left": [], "right": ["世系类型"]},
        "unreliable_holdouts": {"left": 1},
    }
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    assert next(r for r in memory if r["id"] == saved["id"])["quantity_readings"] == expected

    read = call(tools, ctx, "research.record.read", record_id=saved["id"])
    ref = read.result_ref + "#/data/value/content"
    evidence = tools._report_evidence(ctx, ref)
    exact = tools._report_evidence(
        ctx, read.result_ref + "#/data/value/quantity_readings/0/values/elpd_new_minus_old"
    )
    assert exact.quantity_readings == evidence.quantity_readings
    draft = ReportDraft(title="预测比较", answer=Claim(
        text="加入预测项后，总分比基线高。", basis="inference",
        evidence_refs=[ref], qualification="同一批留出对象。",
    ))
    materials = SimpleNamespace(
        narrative=draft, evidence=[evidence], analyses=[], code_artifacts=[],
        records=[], research=SimpleNamespace(question="预测是否改善？"),
    )
    html = render_narrative(materials, {}, "today", "")
    assert 'data-report-target="report-quantity-1"' in html and 'id="report-quantity-1"' in html
    assert "2 种语言" in html and "预测总分差为 3" in html
    assert "对照方案（世系类型）减原方案（无测量预测项）" in html
    assert "原方案有 1 种语言的留出预测不够可靠" in html
    assert "配对标准误为" not in html

    point = root + "#/data/value/value/pointwise/0/elpd_new_minus_old"
    updated = call(tools, ctx, "research.record.save", **command(
        record_type="finding", action="correct", supersedes=saved["id"], evidence_refs=[point]
    )).data["value"]
    local = updated["quantity_readings"][0]
    assert local["kind"] == "held_out_score_difference"
    assert local["context"]["object_key"] == "one"
    assert "unreliable_holdouts" not in local["context"]
    flagged, = cited_quantities(
        root, {"tool": "analysis.model_comparison", "data": {"value": owned}},
        "/data/value/value/pointwise/1/elpd_new_minus_old",
    )
    assert flagged.context["unreliable_holdouts"] == {"left": 1}
    assert "原方案对这门语言的留出预测不够可靠" in quantity_text(flagged)
    assert local["values"] == {"elpd_new_minus_old": 2}
    assert "aggregation" not in local["semantics"]
    original = call(tools, ctx, "research.record.read", record_id=saved["id"])
    assert original.data["value"]["quantity_readings"] == expected
