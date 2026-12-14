"""Shared records publish during a live task without duplicating evidence authority."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.app.storage import CodeRunRow, MemoryRow
from grammosaic.assistant.tasks.context import model_research_state, worker_context
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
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
            question="Synthetic research",
        ),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    source = call(tools, ctx, "research.context")
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {},
        artifact=source.model_dump(mode="json"),
    )
    return ctx, store, source


def test_delivered_claim_retains_original_run_without_reopening_tool_receipts(tools, active):
    from sqlalchemy import event

    from grammosaic.app.storage import ResearchRecord, TaskRow
    from grammosaic.research import records
    from grammosaic.research.objects import RecordTarget

    ctx, store, _ = active
    run_id = str(uuid4())
    ref = "result:run-reading"
    with tools.service.database.session() as session:
        session.add(CodeRunRow(id=run_id, research_id=ctx.research_id, operation_id=str(uuid4()),
                               payload={"status": "succeeded", "artifacts": []}))
        session.commit()
    artifact = {"tool": "code.read", "status": "ok", "result_ref": ref,
                "research_id": ctx.research_id, "input": {"run_id": run_id},
                "data": {"value": {"id": run_id, "status": "succeeded", "count": 7}}}
    cited = ref + "#/data/value/count"
    score_root = "result:prediction"
    score = {"tool": "analysis.model_comparison", "status": "ok", "result_ref": score_root,
             "research_id": ctx.research_id, "data": {"value": {
                 "left": "reference", "right": "alternative",
                 "value": {"comparable": True, "elpd_new_minus_old": 1.3, "paired_se": 1.1,
                           "score_semantics": {"direction": "new_minus_old"}}}}}
    score_ref = score_root + "#/data/value/value/elpd_new_minus_old"
    output = {"claims": [
        {"text": "Seven selected observations.", "basis": "program_fact", "evidence_refs": [cited]},
        {"text": "The alternative gains 1.3.", "basis": "program_fact", "evidence_refs": [score_ref]},
    ], "text": "Seven selected observations."}
    assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=artifact)
    assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=score)
    assert store.write(ctx.task_id, ctx.task_generation, "result", output, status="succeeded",
                       issued={ref: artifact, score_root: score})
    with tools.service.database.session() as session:
        assert session.get(TaskRow, ctx.task_id).payload["citation_locations"][cited] == [
            {"kind": "code", "id": run_id}
        ]
        statements = []
        connection = session.connection()

        def observe(conn, cursor, statement, parameters, context, many):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", observe)
        try:
            entries = records.read_records(session, session.get(ResearchRecord, ctx.research_id))
            supporting = next(e for e in entries if e.id == f"task:{ctx.task_id}:claim:0")
            requested = RecordTarget(kind="code", id=run_id)
            assert records._supporting_artifact_reads(
                session, ctx.research_id, [supporting], [requested, RecordTarget(kind="code", id="other-run")]
            ) == [requested]
            records.project_evidence_objects(session, ctx.research_id, entries, object_ids={run_id})
        finally:
            event.remove(connection, "before_cursor_execute", observe)
        claim = next(e for e in entries if e.id == f"task:{ctx.task_id}:claim:0")
        assert [t.id for t in claim.evidence_objects] == [run_id]
        assert not claim.targets
        quantity, = next(e for e in entries if e.id == f"task:{ctx.task_id}:claim:1").quantity_readings
        assert quantity.values == {"elpd_new_minus_old": 1.3}
        assert quantity.context == {"left": "reference", "right": "alternative"}
        assert quantity.semantics["direction"] == "new_minus_old"
        assert statements and not any("workspace_task_artifacts" in sql for sql in statements)


def command(source, **changes):
    return dict(
        operation_id=str(uuid4()),
        record_type="finding",
        title="Synthetic finding",
        summary="An explicitly synthetic distinction.",
        content="Full synthetic explanation.",
        basis="inference",
        qualification="Synthetic only",
        evidence_refs=[source.result_ref],
        **changes,
    )


def test_finding_can_target_issued_sample_handle(tools, active):
    from grammosaic.app.evidence.references import EvidenceHandles

    ctx, store, _ = active
    coverage = call(tools, ctx, "data.connections", kind="coverage",
                    measurement_ids=["grambank:GB079", "grambank:GB080"])
    assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {},
                       artifact=coverage.model_dump(mode="json"))
    summary = coverage.data["value"]["summary"]
    ref = (summary.get("matched_sample") or summary["sample"])["sample_ref"]
    handles = EvidenceHandles()
    handle = handles.encode({"sample_ref": ref})["sample_ref"]
    target = {"kind": "common_sample", "id": handle}
    command_args = handles.decode(command(coverage, targets=[target]))
    saved = call(tools, ctx, "research.record.save", **command_args)
    assert saved.data["value"]["targets"][0]["id"] == ref
    assert handles.encode({"kind": "common_sample", "id": ref}) == target
    assert handles.decode({"kind": "material", "id": handle})["id"] == handle


def test_save_read_memory_refresh_and_correction_are_one_shared_record_authority(tools, active):
    ctx, store, source = active
    first = call(tools, ctx, "research.memory")
    old = tools.service.get(ctx.owner, ctx.research_id)
    saved = call(tools, ctx, "research.record.save", **command(source))
    record = saved.data["value"]
    assert record["origin"]["actor"] == "assistant" and record["source_task"] == ctx.task_id
    assert store.get(ctx.owner, ctx.research_id, ctx.task_id)["status"] == "running"
    current = tools.service.get(ctx.owner, ctx.research_id)
    assert current["version"] == old["version"] and current["updated_at"] != old["updated_at"]
    frame = worker_context(ctx, {}, "Continue", None, {}, [])
    assert "updated_at" in frame["research_state"]
    assert (
        model_research_state(tools.service, ctx.owner, ctx.research_id, current)["updated_at"]
        == current["updated_at"]
    )
    assert (
        call(tools, ctx, "research.record.read", record_id=record["id"]).data["value"]["content"]
        == record["content"]
    )
    refreshed = call(tools, ctx, "research.memory")
    assert refreshed.result_ref != first.result_ref
    assert sum(entry["id"] == record["id"] for entry in refreshed.data["value"]["entries"]) == 1
    updated = call(
        tools,
        ctx,
        "research.record.save",
        **command(source, supersedes=record["id"], action="correct"),
    )
    assert (
        call(tools, ctx, "research.record.read", record_id=record["id"]).data["value"]["status"]
        == "superseded"
    )
    assert updated.data["value"]["origin"]["actor"] == "assistant"


@pytest.mark.parametrize("invalid", ["unread", "researcher_decision", "stopped", "generation"])
def test_save_rejects_unread_evidence_false_authority_and_stale_task(tools, active, invalid):
    ctx, store, source = active
    args = command(source)
    if invalid == "unread":
        args["evidence_refs"] = ["result:unread"]
    elif invalid == "researcher_decision":
        args["basis"] = "researcher_decision"
    elif invalid == "stopped":
        store.write(ctx.task_id, ctx.task_generation, "failed", {}, status="failed")
    else:
        ctx.task_generation += 1
    assert tools.call(ctx, "research.record.save", args).status == "error"
    with tools.service.database.session() as session:
        assert not list(
            session.scalars(select(MemoryRow).where(MemoryRow.research_id == ctx.research_id))
        )


def test_code_finding_publishes_shared_record_with_exact_product_and_survives_failure(
    tools, active, monkeypatch
):
    ctx, store, _ = active
    with tools.service.database.session() as session:
        session.add(
            CodeRunRow(
                id="synthetic-run",
                research_id=ctx.research_id,
                operation_id=str(uuid4()),
                payload={"artifacts": [{"name": "plot.svg"}]},
            )
        )
        session.commit()
    run = SimpleNamespace(id="synthetic-run", artifacts=[SimpleNamespace(name="plot.svg")])
    monkeypatch.setattr("grammosaic.research.code.read_run", lambda *a, **kw: run)
    evidence = {
        "status": "ok",
        "tool": "code.read",
        "result_ref": "result:synthetic-code",
        "research_id": ctx.research_id,
        "data": {"value": {"id": run.id}},
    }
    ctx.results[evidence["result_ref"]] = evidence
    store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=evidence)
    args = dict(
        operation_id="synthetic-finding",
        record_type="finding",
        title="Synthetic finding",
        summary="Synthetic interpretation",
        content="Synthetic interpretation",
        basis="inference",
        qualification="Not scientific data",
        evidence_refs=[evidence["result_ref"]],
        targets=[{"kind": "code", "id": run.id, "artifact_name": "plot.svg"}],
    )
    result = call(tools, ctx, "research.record.save", **args)
    value = result.data["value"]
    repeated = call(tools, ctx, "research.record.save", **args)
    assert repeated.data["value"]["id"] == value["id"]
    store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {},
        artifact=result.model_dump(mode="json"),
    )
    from grammosaic.app.storage import TaskRow

    with tools.service.database.session() as session:
        task = session.get(TaskRow, ctx.task_id)
        task.payload = {
            **task.payload,
            "result": {
                "claims": [
                    {
                        "text": value["content"],
                        "basis": value["basis"],
                        "qualification": value["qualification"],
                        "evidence_refs": [result.result_ref],
                    }
                ]
            },
        }
        session.commit()
    store.write(ctx.task_id, ctx.task_generation, "failed", {}, status="failed")
    record = call(tools, ctx, "research.record.read", record_id=value["id"]).data["value"]
    assert record["targets"] == [{"kind": "code", "id": run.id, "artifact_name": "plot.svg"}]
    assert record["evidence_refs"] == [evidence["result_ref"]]
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    assert sum(entry["id"] == record["id"] for entry in memory) == 1
    assert not any(entry["id"] == f"task:{ctx.task_id}:claim:0" for entry in memory)
    assert not any(entry["id"] == "finding:" + result.result_ref for entry in memory)


def test_native_tool_catalogue_exposes_record_read_and_save_without_skill_gate(tools, active):
    ctx, _, _ = active
    driver = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["research.record.read", "research.record.save"])
    )
    offered = {function["name"] for function in driver.native_surface()[0]}
    assert {"research__record__read", "research__record__save"} <= offered
    functions, _, dispatch = driver.native_surface()
    save = next(item for item in functions if item["name"] == "research__record__save")
    assert "operation_id" not in save["parameters"]["properties"]
    assert "origin" not in save["parameters"]["properties"]
    assert dispatch[save["name"]]["name"] == "research.record.save"


def test_record_reader_rejects_another_research(tools, active):
    ctx, _, source = active
    saved = call(tools, ctx, "research.record.save", **command(source))
    other = begin(tools)
    rejected = tools.call(other, "research.record.read", {"record_id": saved.data["value"]["id"]})
    assert rejected.status == "error" and rejected.error.code == "not_found"


def test_correction_marks_explicit_dependent_reason_for_review_without_rewriting_it(tools, active):
    ctx, _, source = active
    original = call(tools, ctx, "research.record.save", **command(source)).data["value"]
    reason = call(
        tools,
        ctx,
        "research.record.save",
        **{
            **command(source),
            "record_type": "reason",
            "title": "Check the distinction",
            "summary": "The distinction motivates a check",
            "related_record_ids": [original["id"]],
        },
    ).data["value"]
    replacement = call(
        tools,
        ctx,
        "research.record.save",
        **{
            **command(source),
            "supersedes": original["id"],
            "action": "correct",
            "summary": "The source measures norms, not observed behavior",
            "content": "A corrected measurement interpretation, with original numerical evidence.",
        },
    ).data["value"]
    old = call(tools, ctx, "research.record.read", record_id=original["id"]).data["value"]
    dependent = call(tools, ctx, "research.record.read", record_id=reason["id"]).data["value"]
    assert old["superseded_by"] == replacement["id"]
    assert dependent["status"] == "needs_review"
    assert dependent["content"] == reason["content"]
    assert dependent["related_record_ids"] == [original["id"]]


def test_correction_receipt_reports_effective_dependencies_and_does_not_inherit_old_basis(
    tools, active
):
    ctx, _, source = active
    original = call(tools, ctx, "research.record.save", **command(source)).data["value"]
    dependent = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            source,
            related_record_ids=[original["id"]],
        ),
    ).data["value"]
    saved = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            source,
            supersedes=original["id"],
            action="correct",
        ),
    )
    correction = saved.data["value"]
    feedback = saved.data["feedback"]
    assert feedback["status"] == "active"
    affected = {record["record_id"]: record for record in feedback["affected_records"]}
    assert affected[dependent["id"]]["status"] == "needs_review"
    assert affected[dependent["id"]]["dependencies"] == [
        {
            "record_id": original["id"],
            "status": "superseded",
            "replacement_id": correction["id"],
        }
    ]
    assert affected[dependent["id"]]["review_reasons"]
    stale = tools.call(
        ctx,
        "research.record.save",
        command(
            source,
            related_record_ids=[original["id"]],
        ),
    )
    assert stale.status == "error" and stale.error.code == "invalid_input"
    assert correction["id"] in stale.error.message
    pending = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            source,
            related_record_ids=[dependent["id"]],
        ),
    )
    assert pending.data["value"]["status"] == "needs_review"
    assert pending.data["feedback"]["status"] == "needs_review"
    assert pending.data["feedback"]["dependencies"] == [
        {
            "record_id": dependent["id"],
            "status": "needs_review",
            "replacement_id": None,
        }
    ]
    fixed = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            source,
            supersedes=dependent["id"],
            action="correct",
            related_record_ids=[correction["id"]],
        ),
    )
    assert fixed.data["feedback"]["status"] == "active"
    assert fixed.data["value"]["related_record_ids"] == [correction["id"]]
    # A separate fresh correction may rely on raw evidence alone; the old
    # dependency must not be silently copied back into its current basis.
    raw_only = call(
        tools,
        ctx,
        "research.record.save",
        **command(
            source,
            supersedes=fixed.data["value"]["id"],
            action="correct",
        ),
    )
    assert raw_only.data["value"]["related_record_ids"] == []
    assert raw_only.data["feedback"]["status"] == "active"


def test_historical_replacement_is_not_accepted_as_its_own_current_basis(tools, active):
    ctx, _, source = active
    original = call(tools, ctx, "research.record.save", **command(source)).data["value"]
    rejected = tools.call(
        ctx,
        "research.record.save",
        command(
            source,
            supersedes=original["id"],
            action="correct",
            related_record_ids=[original["id"]],
        ),
    )
    assert rejected.status == "error" and rejected.error.code == "invalid_input"


def test_saved_guidance_is_one_record_source_in_memory_and_graph(tools, active):
    from grammosaic.research.path import read

    ctx, _, _ = active
    call(
        tools,
        ctx,
        "workspace.requirement.save",
        operation_id=str(uuid4()),
        text="This measurement records norms rather than observed behavior",
        targets=[],
    )
    memory = call(tools, ctx, "research.memory").data["value"]["entries"]
    guidance = [entry for entry in memory if entry["record_type"] == "expert_guidance"]
    assert len(guidance) == 1
    graph = read(tools.service, ctx.owner, ctx.research_id)
    node = next(node for node in graph.nodes if node.record_id == guidance[0]["id"])
    assert node.summary == guidance[0]["summary"]
    assert guidance[0]["origin"]["actor"] == "assistant"
    with tools.service.database.session() as session:
        assert not list(
            session.scalars(select(MemoryRow).where(MemoryRow.research_id == ctx.research_id))
        )


@pytest.mark.parametrize("citation", ["original", "save", "read"])
def test_final_repetition_uses_saved_record_identity_and_stays_retired(tools, active, citation):
    from grammosaic.app.storage import TaskRow

    ctx, store, source = active
    saved = call(tools, ctx, "research.record.save", **command(source))
    record = saved.data["value"]
    cited = source
    if citation != "original":
        cited = (
            saved
            if citation == "save"
            else call(tools, ctx, "research.record.read", record_id=record["id"])
        )
        store.write(
            ctx.task_id,
            ctx.task_generation,
            "tool_completed",
            {},
            artifact=cited.model_dump(mode="json"),
        )
    claim = {
        "text": record["content"],
        "basis": record["basis"],
        "qualification": record["qualification"],
        "evidence_refs": [cited.result_ref],
    }
    with tools.service.database.session() as session:
        task = session.get(TaskRow, ctx.task_id)
        task.payload = {**task.payload, "result": {"claims": [claim]}}
        session.commit()
    entries = call(tools, ctx, "research.memory", include_superseded=True).data["value"]["entries"]
    assert (
        sum(e["record_type"] == "finding" and e["content"] == record["content"] for e in entries)
        == 1
    )
    assert not any(e["id"] == f"task:{ctx.task_id}:claim:0" for e in entries)
    correction = call(
        tools,
        ctx,
        "research.record.save",
        **command(source, action="retire", supersedes=record["id"]),
    )
    entries = call(tools, ctx, "research.memory", include_superseded=True).data["value"]["entries"]
    assert next(e for e in entries if e["id"] == record["id"])["status"] == "superseded"
    assert not any(
        e["status"] == "active" and e["action"] != "retire" and e["content"] == record["content"]
        for e in entries
    )
    assert any(e["id"] == correction.data["value"]["id"] for e in entries)


@pytest.mark.parametrize(
    "difference", ["text", "basis", "qualification", "evidence", "addressed", "challenged"]
)
def test_final_claim_with_different_meaning_or_existing_identity_is_preserved(
    tools, active, difference
):
    from grammosaic.app.storage import TaskRow

    ctx, store, source = active
    saved = call(tools, ctx, "research.record.save", **command(source))
    record = saved.data["value"]
    claim = {
        "text": record["content"],
        "basis": record["basis"],
        "qualification": record["qualification"],
        "evidence_refs": [source.result_ref],
    }
    if difference == "text":
        claim["text"] += " A further inference."
    elif difference == "basis":
        claim["basis"] = "program_fact"
    elif difference == "qualification":
        claim["qualification"] = "Another sample restriction"
    elif difference == "evidence":
        claim["evidence_refs"] = [source.result_ref + "#/data/value"]
    identity = f"task:{ctx.task_id}:claim:0"
    with tools.service.database.session() as session:
        task = session.get(TaskRow, ctx.task_id)
        task.payload = {**task.payload, "result": {"claims": [claim]}}
        if difference in {"addressed", "challenged"}:
            session.add(
                MemoryRow(
                    id="existing-correction",
                    research_id=ctx.research_id,
                    revision=2,
                    payload={
                        "id": "existing-correction",
                        "kind": "researcher_note",
                        "text": "Historical correction",
                        "content": "Historical correction",
                        "action": "correct" if difference == "addressed" else "note",
                        "supersedes": identity if difference == "addressed" else None,
                        "challenges_record_ids": [identity] if difference == "challenged" else [],
                    },
                )
            )
        session.commit()
    entries = call(tools, ctx, "research.memory", include_superseded=True).data["value"]["entries"]
    final = next(e for e in entries if e["id"] == identity)
    if difference == "addressed":
        assert final["status"] == "superseded"
        assert (
            next(e for e in entries if e["id"] == "existing-correction")["supersedes"] == identity
        )
    else:
        assert final["status"] == "active"
    assert any(e["id"] == record["id"] for e in entries)


@pytest.mark.parametrize("invalid", ["unrelated", "missing_artifact", "other_run"])
def test_code_record_requires_existing_original_product_and_same_run_evidence(
    tools, active, invalid
):
    ctx, store, source = active
    with tools.service.database.session() as session:
        session.add(
            CodeRunRow(
                id="original-code",
                research_id=ctx.research_id,
                operation_id=str(uuid4()),
                payload={"artifacts": [{"name": "plot.svg"}]},
            )
        )
        session.commit()
    evidence = {
        "tool": "code.read",
        "status": "ok",
        "result_ref": "result:code-source",
        "research_id": ctx.research_id,
        "data": {"value": {"id": "other-code" if invalid == "other_run" else "original-code"}},
    }
    ctx.results[evidence["result_ref"]] = evidence
    store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=evidence)
    args = command(source)
    args["evidence_refs"] = [
        source.result_ref if invalid == "unrelated" else evidence["result_ref"]
    ]
    args["targets"] = [
        {
            "kind": "code",
            "id": "original-code",
            "artifact_name": "missing.svg" if invalid == "missing_artifact" else "plot.svg",
        }
    ]
    result = tools.call(ctx, "research.record.save", args)
    assert result.status == "error"


def test_code_record_correction_preserves_original_target_and_read_evidence(tools, active):
    ctx, store, source = active
    with tools.service.database.session() as session:
        session.add(
            CodeRunRow(
                id="original-code",
                research_id=ctx.research_id,
                operation_id=str(uuid4()),
                payload={"artifacts": [{"name": "plot.svg"}]},
            )
        )
        session.commit()
    evidence = {
        "tool": "code.artifact",
        "status": "ok",
        "result_ref": "result:code-source",
        "research_id": ctx.research_id,
        "data": {"value": {"run_id": "original-code", "name": "plot.svg"}},
    }
    ctx.results[evidence["result_ref"]] = evidence
    store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=evidence)
    args = command(source)
    args["evidence_refs"] = [evidence["result_ref"]]
    args["targets"] = [{"kind": "code", "id": "original-code", "artifact_name": "plot.svg"}]
    first = call(tools, ctx, "research.record.save", **args).data["value"]
    correction = {
        **args,
        "operation_id": "correct-code",
        "targets": [],
        "action": "correct",
        "supersedes": first["id"],
        "content": "Corrected synthetic interpretation",
    }
    correction.pop("evidence_refs")
    saved = call(tools, ctx, "research.record.save", **correction).data["value"]
    assert saved["targets"] == first["targets"]
    assert saved["evidence_refs"] == first["evidence_refs"]


def test_existing_needs_review_propagates_to_new_explicit_dependency(tools, active):
    ctx, _, source = active
    with tools.service.database.session() as session:
        session.add(
            MemoryRow(
                id="uncertain-original",
                research_id=ctx.research_id,
                revision=1,
                payload={
                    "id": "uncertain-original",
                    "kind": "suggestion",
                    "text": "Unknown original scope",
                    "content": "Unknown original scope",
                    "record_type": "finding",
                    "status": "needs_review",
                },
            )
        )
        session.commit()
    dependent = call(
        tools,
        ctx,
        "research.record.save",
        **{
            **command(source),
            "related_record_ids": ["uncertain-original"],
        },
    ).data["value"]
    reread = call(tools, ctx, "research.record.read", record_id=dependent["id"]).data["value"]
    assert dependent["status"] == "needs_review"
    assert reread["status"] == "needs_review"
    assert reread["review_reasons"] == [
        "Explicit supporting record uncertain-original is unavailable or needs review."
    ]
    assert reread["content"] == dependent["content"]


def test_guidance_projection_keeps_trial_target():
    from grammosaic.research.records import _guidance

    research = SimpleNamespace(
        payload={
            "requirements": [
                {
                    "id": "guidance",
                    "version": 1,
                    "text": "Only this exploratory trial",
                    "origin": {"actor": "user"},
                    "targets": [{"kind": "trial", "id": "trial-original"}],
                }
            ]
        }
    )
    entry = next(_guidance(research))
    assert entry.targets[0].model_dump()["kind"] == "trial"
    assert entry.targets[0].id == "trial-original"


@pytest.mark.parametrize("second_state", ["complete", "missing", "malformed"])
def test_cross_result_claim_validates_each_original_and_preserves_correction_scope(
    active, second_state
):
    from grammosaic.modeling.methods.additive_contracts import CONTRACT
    from grammosaic.research.memory_contracts import MemoryEntry
    from grammosaic.research.records import _apply_corrections, _task_records

    ctx, _, _ = active
    first = dict(
        analysis_contract=CONTRACT,
        analysis_plan="first-plan",
        analysis_revision=1,
        analysis_input_job="first-job",
        analysis_input_id="first-input",
        analysis_result="first-result",
        analysis_content_result_id="first-content",
    )
    second = {
        **first,
        "analysis_plan": "second-plan",
        "analysis_input_job": "second-job",
        "analysis_input_id": "second-input",
        "analysis_result": "second-result",
        "analysis_content_result_id": "second-content",
    }
    artifacts = {
        "result:first": {"status": "ok", "tool": "analysis.result", "data": {"binding": first}},
        "result:second": {
            "status": "ok",
            "tool": "analysis.result",
            "data": {"binding": dict(second)},
        },
    }
    if second_state == "missing":
        del artifacts["result:second"]
    elif second_state == "malformed":
        artifacts["result:second"]["data"]["binding"]["analysis_input_id"] = None
    entries, origins = _task_records(
        ctx.task_id,
        {
            "result": {
                "claims": [
                    {
                        "text": "Compare these two original results",
                        "basis": "inference",
                        "analysis_fact_refs": [
                            "result:first#/data/value",
                            "result:second#/data/value",
                        ],
                    }
                ]
            }
        },
        artifacts,
        first,
    )
    entry = entries[0]
    expected_status = "active" if second_state == "complete" else "needs_review"
    assert entry.status == expected_status
    assert entry.bindings[0].model_dump() == first
    if second_state == "complete":
        assert entry.bindings[1].model_dump() == second
        assert entry.applicability == "other_scope"
        assert entry.review_reasons == []
    else:
        assert entry.applicability == "unknown"
        assert entry.review_reasons
    payload = {
        "id": "cross-result-correction",
        "kind": "researcher_note",
        "action": "correct",
        "text": "Corrected comparative interpretation",
        "supersedes": entry.id,
    }
    _apply_corrections(
        entries,
        [(payload, MemoryEntry.from_saved(payload))],
        interpretation_origins=origins,
        discussion_target=first,
    )
    corrected = entries[-1]
    assert corrected.status == expected_status
    assert corrected.bindings == entry.bindings
    assert corrected.applicability == entry.applicability
    assert corrected.review_reasons == entry.review_reasons


def test_withdrawn_guidance_is_current_retirement_fact_in_default_memory(tools, active):
    ctx, _, _ = active
    call(
        tools,
        ctx,
        "workspace.requirement.save",
        operation_id=str(uuid4()),
        text="Original professional guidance",
        targets=[],
    )
    requirement = tools.service.get(ctx.owner, ctx.research_id)["requirements"][-1]
    call(
        tools,
        ctx,
        "workspace.requirement.remove",
        operation_id=str(uuid4()),
        requirement_id=requirement["id"],
        expected_version=1,
    )
    entries = call(tools, ctx, "research.memory").data["value"]["entries"]
    current_id = f"requirement:{requirement['id']}:2"
    current = next(e for e in entries if e["id"] == current_id)
    assert current["status"] == "active" and current["action"] == "retire"
    assert current["supersedes"] == f"requirement:{requirement['id']}:1"
    assert not any(e["id"] == current["supersedes"] for e in entries)
    old = call(tools, ctx, "research.record.read", record_id=current["supersedes"]).data["value"]
    assert old["status"] == "superseded"
    assert old["superseded_by"] == current_id
    assert not any(
        e["record_type"] == "expert_guidance" and e["action"] != "retire" for e in entries
    )


def test_guidance_scope_uses_targets_and_keeps_referenced_source_through_human_revision(tools):
    from grammosaic.app.research.memory import HostMemoryService
    from grammosaic.app.research.memory_contracts import MemoryCorrection
    from grammosaic.assistant.tasks.memory import current_memory
    from grammosaic.research.choices import SaveRequirement, save_requirement
    from grammosaic.research.objects import ChoiceOrigin

    ctx = begin(tools)
    references = [
        {
            "kind": "code",
            "run_id": "original-run",
            "artifact_name": "original.view.json",
            "selection_ids": ["selected"],
        }
    ]
    with tools.service.database.session() as session:
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        save_requirement(
            research,
            SaveRequirement(
                operation_id=str(uuid4()),
                text="Global professional correction",
                targets=[],
            ),
            ChoiceOrigin(actor="user"),
            references=references,
        )
        original = research.payload["requirements"][-1]
        session.commit()
    focus = [
        {
            "kind": "result",
            "request": {"result_handle": "different-result"},
            "value": {
                "id": "different-result",
                "input_job_id": "different-input-job",
                "plan": {
                    "id": "different-plan",
                    "revision": 1,
                    "specification": {"version": "wide-additive-binary-relationship-v3"},
                },
                "value": {
                    "input": {"input_id": "different-input"},
                    "result_id": "different-content",
                },
            },
        }
    ]
    entries = current_memory(tools.service, ctx.owner, ctx.research_id, None, focus)["entries"]
    identity = f"requirement:{original['id']}:1"
    entry = next(e for e in entries if e["id"] == identity)
    assert "targets" not in entry
    memory = HostMemoryService(tools.service)
    for action, text in [
        ("correct", "Revised global guidance"),
        ("retire", "Withdraw global guidance"),
    ]:
        snapshot = memory.read(ctx.owner, ctx.research_id)
        current = next(
            e
            for e in snapshot.entries
            if e.status == "active" and e.record_type == "expert_guidance"
        )
        result = memory.correct(
            ctx.owner,
            ctx.research_id,
            MemoryCorrection(
                operation_id=str(uuid4()),
                expected_version=snapshot.version,
                snapshot_token=snapshot.snapshot_token,
                entry_id=current.id,
                action=action,
                text=text,
                discussion_target=None,
            ),
        )
        latest = next(
            e for e in result.entries if e.status == "active" and e.record_type == "expert_guidance"
        )
        assert latest.targets == [] and latest.content == text
        assert latest.action == action
        with tools.service.database.session() as session:
            saved = tools.service.owned(session, ctx.owner, ctx.research_id).payload[
                "requirements"
            ][-1]
            assert saved["references"] == original["references"]
            assert saved["history"][0]["references"] == original["references"]
            assert saved["origin"]["actor"] == "user"


def test_explicit_guidance_scope_is_not_expanded_by_source_chart_reference():
    from grammosaic.assistant.tasks.memory import select_entries
    from grammosaic.research.objects import RecordTarget
    from grammosaic.research.records import _guidance

    requirement = {
        "id": "local",
        "version": 1,
        "text": "Only this material",
        "status": "active",
        "origin": {"actor": "user", "message_event_id": 123},
        "targets": [{"kind": "material", "id": "original-material"}],
        "references": [{"kind": "code", "run_id": "source-run", "artifact_name": "plot.view.json"}],
    }
    entries = list(_guidance(SimpleNamespace(payload={"requirements": [requirement]})))
    assert entries[0].origin.message_event_id == 123
    assert select_entries(entries, targets=[RecordTarget(kind="result", id="other-result")]) == []
    assert select_entries(entries, targets=[RecordTarget(kind="code", id="source-run")]) == []
    assert (
        select_entries(entries, targets=[RecordTarget(kind="material", id="original-material")])
        == entries
    )


def test_worker_candidates_do_not_become_adopted_memory(tools, active):
    from grammosaic.app.storage import TaskRow
    from grammosaic.research.records import read_records

    ctx, _, source = active
    with tools.service.database.session() as session:
        row = session.get(TaskRow, ctx.task_id)
        row.payload = {
            **row.payload,
            "result": {
                "claims": [
                    {
                        "text": "The measurement may not match the construct.",
                        "basis": "inference",
                        "evidence_refs": [source.result_ref],
                    }
                ]
            },
        }
        session.commit()
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        assert any(item.source_task == row.id for item in read_records(session, research))
        row.payload = {**row.payload, "worker": {"question": "Check definition"}}
        session.commit()
        assert not any(item.source_task == row.id for item in read_records(session, research))
        assert row.payload["result"]["claims"][0]["text"]  # Candidate is still readable.


def test_record_artifacts_select_exact_task_alias_and_keep_inherited_evidence(tools, active):
    from grammosaic.app.storage import ArtifactRow, TaskRow
    from grammosaic.research.records import _artifact_directory, read_records

    ctx, _, source = active
    alias = source.result_ref.partition("#")[0]
    with tools.service.database.session() as session:
        parent = session.get(TaskRow, ctx.task_id)
        child_payload = {
            **parent.payload,
            "id": "inheriting-task",
            "parent_id": parent.id,
            "result": {"claims": [{"text": "Inherited original artifact remains usable.",
                                    "basis": "program_fact", "evidence_refs": [alias]}]},
        }
        session.add(TaskRow(id="inheriting-task", research_id=ctx.research_id,
                            kind=parent.kind, status="succeeded", version=1,
                            generation=1, payload=child_payload))
        session.flush()
        original = {"tool": "code.read", "status": "ok",
                    "research_id": ctx.research_id,
                    "provenance": {"source_task": parent.id},
                    "data": {"value": {"id": "original-code"}}}
        session.add(ArtifactRow(task_id="inheriting-task", ref=alias, payload=original))
        session.flush()
        directory = _artifact_directory(session, ctx.research_id, {("inheriting-task", alias)})
        assert set(directory) == {"inheriting-task"}
        assert directory["inheriting-task"][alias]["data"]["value"]["id"] == "original-code"
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        entry = next(item for item in read_records(session, research)
                     if item.id == "task:inheriting-task:claim:0")
        assert entry.evidence_refs == [alias]
        assert not entry.targets
        assert session.get(ArtifactRow, ("inheriting-task", alias)).payload == original


@pytest.mark.parametrize("code_event", ["tool_completed", "reference_read", None])
def test_saved_record_targets_keep_plural_bindings_and_code_without_reading_unneeded_bodies(
    tools, active, monkeypatch, code_event
):
    from grammosaic.app.storage import ArtifactRow
    from grammosaic.research import records
    from grammosaic.research.memory_contracts import MemoryEntry

    ctx, store, _ = active
    predictive_ref, code_ref, explicit_ref = (
        "result:predictive-target-only",
        "result:code-target-only",
        "result:explicit-target",
    )
    for ref, tool, value, event_kind in [
        (predictive_ref, "analysis.predictive", {}, "tool_completed"),
        (code_ref, "code.artifact", {"run_id": "original-code", "name": "plot.svg"}, code_event),
        (explicit_ref, "code.read", {"id": "irrelevant-code"}, "tool_completed"),
    ]:
        artifact = {
            "tool": tool,
            "status": "ok",
            "research_id": ctx.research_id,
            "result_ref": ref,
            "data": {"value": value},
        }
        if event_kind:
            store.write(
                ctx.task_id,
                ctx.task_generation,
                event_kind,
                {"tool": tool, "status": "ok", "result_ref": ref},
                artifact=artifact,
            )
        else:
            # Inherited artifacts can exist without a completion descriptor in
            # the consuming task. Their bodies remain authoritative.
            with tools.service.database.session() as session:
                session.add(ArtifactRow(task_id=ctx.task_id, ref=ref, payload=artifact))
                session.commit()
    bindings = [
        {"analysis_result": "first-result", "analysis_input_job": "first-job"},
        {"analysis_input_job": "second-job"},
    ]
    saved = [
        MemoryEntry(
            id="inferred-targets",
            kind="evidence",
            record_type="finding",
            text="An existing judgment on multiple original inputs and one code figure.",
            content="An existing judgment on multiple original inputs and one code figure.",
            source_task=ctx.task_id,
            bindings=bindings,
            evidence_refs=[predictive_ref, code_ref],
        ),
        MemoryEntry(
            id="explicit-targets",
            kind="evidence",
            record_type="finding",
            text="An explicit target stays exact.",
            source_task=ctx.task_id,
            targets=[{"kind": "result", "id": "explicit-result"}],
            evidence_refs=[explicit_ref],
        ),
    ]
    seen = []
    original_directory = records._artifact_directory

    def directory(session, research_id, references):
        seen.append(references.copy())
        return original_directory(session, research_id, references)

    def unexpected_empty_task(*args, **kwargs):
        pytest.fail("Empty task results should not invoke task judgment projection")

    monkeypatch.setattr(records, "_artifact_directory", directory)
    monkeypatch.setattr(records, "_task_records", unexpected_empty_task)
    with tools.service.database.session() as session:
        for revision, entry in enumerate(saved, 1):
            session.add(
                MemoryRow(
                    id=entry.id,
                    research_id=ctx.research_id,
                    revision=revision,
                    payload=entry.model_dump(mode="json"),
                )
            )
        session.flush()
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        projected = {item.id: item for item in records.read_records(session, research)}
    assert not any(seen)
    inferred = projected["inferred-targets"]
    assert inferred.bindings == saved[0].bindings
    assert inferred.evidence_refs == [predictive_ref, code_ref]
    assert [target.model_dump(exclude_none=True) for target in inferred.targets] == [
        {"kind": "result", "id": "first-result"},
        {"kind": "job", "id": "second-job"},
    ]
    assert projected["explicit-targets"].targets == saved[1].targets


def test_task_claim_deduplication_keeps_full_metadata_for_known_noncode_evidence(
    tools, active, monkeypatch
):
    from grammosaic.app.storage import TaskRow
    from grammosaic.research import records

    ctx, store, source = active
    saved = call(tools, ctx, "research.record.save", **command(source))
    for artifact in [source, saved]:
        store.write(
            ctx.task_id,
            ctx.task_generation,
            "tool_completed",
            {"tool": artifact.tool, "status": artifact.status, "result_ref": artifact.result_ref},
            artifact=artifact.model_dump(mode="json"),
        )
    seen = []
    original_directory = records._artifact_directory

    def directory(session, research_id, references):
        seen.append(references.copy())
        return original_directory(session, research_id, references)

    monkeypatch.setattr(records, "_artifact_directory", directory)
    record = saved.data["value"]
    with tools.service.database.session() as session:
        task = session.get(TaskRow, ctx.task_id)
        task.payload = {
            **task.payload,
            "result": {
                "claims": [
                    {
                        "text": record["content"],
                        "basis": record["basis"],
                        "qualification": record["qualification"],
                        "evidence_refs": [saved.result_ref],
                    }
                ]
            },
        }
        session.flush()
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        projected = records.read_records(session, research)
        assert seen == [{(ctx.task_id, source.result_ref), (ctx.task_id, saved.result_ref)}]
        assert [item.id for item in projected if item.record_type == "finding"] == [record["id"]]
        # Equal wording and evidence can still have different applicability.
        (claim,) = task.payload["result"]["claims"]
        task.payload = {
            **task.payload,
            "result": {"claims": [{**claim, "scope_basis": "frozen"}]},
        }
        session.flush()
        projected = records.read_records(session, research)
        assert {item.scope_basis for item in projected if item.record_type == "finding"} == {
            "unspecified", "frozen"
        }


def test_explicit_citation_removal_does_not_return_when_rereading_a_correction(tools, active):
    ctx, _, source = active
    baseline = call(tools, ctx, "research.record.save", **command(source)).data["value"]
    other = call(tools, ctx, "research.record.save", **command(source)).data["value"]
    change = command(source, action="correct", supersedes=baseline["id"], related_record_ids=[other["id"]])
    change["evidence_refs"] = []
    current = call(tools, ctx, "research.record.save", **change).data["value"]
    again = call(tools, ctx, "research.record.read", record_id=current["id"]).data["value"]
    assert current["evidence_refs"] == again["evidence_refs"] == []
    assert again["related_record_ids"] == [other["id"]]
    assert not again.get("evidence_objects")
    for unchanged in [baseline, other]:
        record = call(tools, ctx, "research.record.read", record_id=unchanged["id"]).data["value"]
        assert record["evidence_refs"] == [source.result_ref]


def test_measurement_definition_in_catalogue_and_sample_uses_same_original(tools, active):
    from grammosaic.research.cited_objects import cited_objects

    ctx, _, _ = active
    ids = ["grambank:GB079", "grambank:GB080"]
    variables = call(tools, ctx, "variables.read", ids=ids).model_dump(mode="json")
    address, = cited_objects(variables, "/data/items/1/definition")
    assert address.id == ids[1] and address.version == variables["data"]["items"][1]["measurement_ref"]["digest"]
    coverage = call(tools, ctx, "data.connections", kind="coverage", measurement_ids=ids)
    summary = coverage.data["value"]["summary"]
    sample = summary.get("matched_sample") or summary["sample"]
    answer = call(tools, ctx, "workspace.read", part="evidence", target={
        "kind": "common_sample", "id": sample["sample_ref"],
    })
    assert address in [type(address).model_validate(link["target"]) for link in answer.data["evidence"]["inputs"]]
    detail, = cited_objects(variables, "/data/items/1/definition/name")
    assert detail.evidence_for(address) and not address.evidence_for(detail)
    reread = call(tools, ctx, "workspace.read", part="evidence", target=detail.model_dump(exclude_none=True))
    assert reread.data["evidence"]["original"]["value"] == variables["data"]["items"][1]["definition"]["name"]
    assert cited_objects(reread.model_dump(mode="json"), "/data/evidence/original/value") == [detail]
