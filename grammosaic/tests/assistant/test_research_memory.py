"""Shared judgments are discoverable without replaying the research's tool log."""

from uuid import uuid4

from sqlalchemy import event, select

from grammosaic.app.research.memory import HostMemoryService
from grammosaic.app.research.memory_contracts import MemoryCorrection
from grammosaic.app.storage import ArtifactRow, MemoryRow, TaskRow
from grammosaic.assistant.tasks.memory import current_memory, directory, select_entries
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.research.memory_contracts import MemoryEntry
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def start(tools, ctx):
    return TaskStore(tools.service, tools.config).command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Continue the synthetic research",
        ),
    )


def save_record(tools, ctx, **fields):
    entry = MemoryEntry(
        id=str(uuid4()),
        kind="evidence",
        record_type="finding",
        title="Synthetic finding",
        summary="A qualified synthetic finding.",
        text="Full synthetic content.",
        content="Full synthetic content.",
        **fields,
    )
    with tools.service.database.session() as session:
        version = (
            len(
                list(
                    session.scalars(
                        select(MemoryRow).where(MemoryRow.research_id == ctx.research_id)
                    )
                )
            )
            + 1
        )
        session.add(
            MemoryRow(
                id=entry.id,
                research_id=ctx.research_id,
                revision=version,
                payload=entry.model_dump(mode="json"),
            )
        )
        session.commit()
    return entry


def test_scoped_memory_retains_dissent_without_reversing_shared_support():
    def entry(identity, **fields):
        return MemoryEntry(id=identity, kind="evidence", text=identity, **fields)

    concern = {
        "question": "Does the original measurement support this interpretation?",
        "why_it_matters": "The measurement determines the scope of the answer.",
        "status": "open",
        "conclusion_impact": "The interpretation may need a narrower scope.",
        "next_step_or_reason": "Read the original definition.",
    }
    entries = [
        entry("guidance"),
        entry("original", targets=[{"kind": "analysis", "id": "a"}],
              status="superseded", superseded_by="current"),
        entry("current", targets=[{"kind": "analysis", "id": "a"}],
              supersedes="original", related_record_ids=["guidance"]),
        entry("objection", targets=[{"kind": "analysis", "id": "review"}],
              challenges_record_ids=["original"], concern=concern,
              judgment_kind="hypothesis", reconsider_when="The original definition is available."),
        entry("legacy-concern", targets=[{"kind": "analysis", "id": "review"}],
              related_record_ids=["original"], concern=concern),
        entry("unrelated", targets=[{"kind": "analysis", "id": "b"}],
              related_record_ids=["guidance"]),
        entry("unrelated-objection", targets=[{"kind": "analysis", "id": "b"}],
              challenges_record_ids=["guidance"]),
    ]
    selected = select_entries(entries, record_ids=["current"], include_global=True)
    assert {e.id for e in selected} == {
        "guidance", "original", "current", "objection", "legacy-concern"
    }
    projected = {e["id"]: e for e in directory(selected, include_superseded_content=False)}
    objection = projected["objection"]
    assert objection["challenges_record_ids"] == ["original"]
    assert objection["judgment_kind"] == "hypothesis"
    assert objection["reconsider_when"] == "The original definition is available."
    assert objection["concern"] == concern | {"expected_answer_change": None}
    assert "related_record_ids" not in objection
    assert entries[2].status == "active" and entries[3].evidence_refs == []
    assert projected["original"]["read"]["arguments"] == {"record_id": "original"}
    assert projected["original"]["reading_role"] == "history"
    assert projected["objection"]["reading_role"] == "context"


def test_directory_keeps_withdrawal_fact_and_hypothesis_scope_distinct():
    withdrawn = MemoryEntry(
        id="withdrawal", kind="evidence", record_type="finding", action="retire",
        text="Withdrawn interpretation", summary="Withdrawn interpretation",
        supersedes="original",
    )
    hypothesis = MemoryEntry(
        id="hypothesis", kind="evidence", record_type="finding",
        judgment_kind="hypothesis", text="A possible explanation",
    )
    shown = {item["id"]: item for item in directory([withdrawn, hypothesis])}
    assert shown["withdrawal"]["reading_role"] == "history"
    assert shown["withdrawal"]["action"] == "retire"
    assert shown["withdrawal"]["supersedes"] == "original"
    assert "summary" not in shown["withdrawal"]
    assert shown["withdrawal"]["read"]["arguments"] == {"record_id": "withdrawal"}
    assert shown["hypothesis"]["reading_role"] == "current"
    assert shown["hypothesis"]["judgment_kind"] == "hypothesis"
    expanded = directory([withdrawn], include_superseded_content=True)[0]
    assert expanded["summary"] == withdrawn.summary


def test_saved_challenge_is_discovered_from_finding_without_invalidating_it(tools):
    ctx = begin(tools)
    finding = save_record(tools, ctx, targets=[{"kind": "material", "id": "measurement"}])
    objection = save_record(
        tools, ctx, targets=[{"kind": "material", "id": "source-review"}],
        challenges_record_ids=[finding.id], judgment_kind="hypothesis",
        reconsider_when="The original definition is available.",
    )
    reference = {"kind": "material", "request": {"material_id": "measurement"}}
    memory = current_memory(tools.service, ctx.owner, ctx.research_id, None, [reference])
    entries = {entry["id"]: entry for entry in memory["entries"]}
    assert set(entries) == {finding.id, objection.id}
    assert entries[finding.id]["status"] == "active"
    assert entries[objection.id]["challenges_record_ids"] == [finding.id]
    assert entries[objection.id]["reconsider_when"] == objection.reconsider_when
    detailed = call(tools, ctx, "research.record.read", record_id=objection.id).data["value"]
    assert detailed["evidence_refs"] == []
    assert detailed["judgment_kind"] == "hypothesis"


def test_memory_does_not_load_tool_bodies_or_promote_old_failures_to_current_work(tools):
    ctx = begin(tools)
    task = start(tools, ctx)
    saved = save_record(tools, ctx, source_task=task["id"])
    with tools.service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        row.status = "failed"
        row.payload = {
            **row.payload,
            "partial_candidate_groups": [{"unused": "candidate"}],
            "result": {"gaps": ["Old task gap"], "text": "Old reply"},
        }
        session.add(
            ArtifactRow(
                task_id=task["id"],
                ref="result:large-unused",
                payload={
                    "tool": "code.artifact",
                    "status": "ok",
                    "data": {"rows": ["unused"] * 10000},
                },
            )
        )
        session.commit()
    queries = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        queries.append(statement)

    event.listen(tools.service.database.engine, "before_cursor_execute", observe)
    try:
        memory = call(tools, ctx, "research.memory").data["value"]
    finally:
        event.remove(tools.service.database.engine, "before_cursor_execute", observe)
    assert [entry["id"] for entry in memory["entries"]] == [saved.id]
    assert not any("workspace_task_artifacts.payload" in sql for sql in queries)
    assert all("Old task gap" not in entry["text"] for entry in memory["entries"])
    assert TaskStore(tools.service, tools.config).get(ctx.owner, ctx.research_id, task["id"])[
        "result"
    ]["gaps"] == ["Old task gap"]


def test_directory_filters_exact_objects_and_keeps_related_correction_readable(tools):
    ctx = begin(tools)
    original = save_record(tools, ctx, targets=[{"kind": "material", "id": "m-one"}])
    replacement = save_record(
        tools,
        ctx,
        supersedes=original.id,
        action="correct",
        targets=[{"kind": "material", "id": "m-one"}],
    )
    unrelated = save_record(tools, ctx, targets=[{"kind": "material", "id": "m-two"}])
    selected = call(
        tools,
        ctx,
        "research.memory",
        targets=[{"kind": "material", "id": "m-one"}],
        include_global=False,
    ).data["value"]["entries"]
    assert [entry["id"] for entry in selected] == [replacement.id]
    expanded = call(
        tools,
        ctx,
        "research.memory",
        targets=[{"kind": "material", "id": "m-one"}],
        include_global=False,
        include_superseded=True,
    ).data["value"]["entries"]
    assert {entry["id"] for entry in expanded} == {original.id, replacement.id}
    assert unrelated.id not in {entry["id"] for entry in expanded}
    full = call(tools, ctx, "research.record.read", record_id=original.id).data["value"]
    assert full["status"] == "superseded" and full["superseded_by"] == replacement.id
    listing = directory(selected)
    assert listing[0]["summary"] and "content" not in listing[0]
    assert listing[0]["read"]["arguments"] == {"record_id": replacement.id}


def test_expert_guidance_survives_unrelated_turns_and_refreshes_with_original_scope(tools):
    ctx = begin(tools)
    task = start(tools, ctx)
    reference = {"kind": "material", "request": {"material_id": "m-one"}}
    guidance = save_record(
        tools,
        ctx,
        targets=[{"kind": "material", "id": "m-one"}],
        source_task=task["id"],
        basis="researcher_decision",
    )
    save_record(tools, ctx, targets=[{"kind": "material", "id": "m-two"}])
    for _ in range(5):
        start(tools, ctx)
    current = start(tools, ctx)
    before = current_memory(tools.service, ctx.owner, ctx.research_id, current["id"], [reference])
    assert [entry["id"] for entry in before["entries"]] == [guidance.id]
    replacement = save_record(
        tools,
        ctx,
        targets=[{"kind": "material", "id": "m-one"}],
        supersedes=guidance.id,
        action="correct",
        basis="researcher_decision",
    )
    after = current_memory(tools.service, ctx.owner, ctx.research_id, current["id"], [reference])
    by_id = {entry["id"]: entry for entry in after["entries"]}
    assert by_id[guidance.id]["status"] == "superseded"
    assert by_id[replacement.id]["status"] == "active"
    assert before["entries"][0]["status"] == "active"


def test_same_turn_memory_refresh_preserves_original_read_snapshot(tools):
    from grammosaic.assistant.workflows.analysis_evidence import resolve

    ctx = begin(tools)
    first = call(tools, ctx, "research.memory")
    memory = HostMemoryService(tools.service)
    current = memory.read(ctx.owner, ctx.research_id)
    saved = memory.correct(
        ctx.owner,
        ctx.research_id,
        MemoryCorrection(
            operation_id=str(uuid4()),
            expected_version=current.version,
            snapshot_token=current.snapshot_token,
            discussion_target=None,
            action="note",
            text="The expert identifies a synthetic distinction.",
        ),
    )
    refreshed = call(tools, ctx, "research.memory")
    assert refreshed.result_ref != first.result_ref
    assert refreshed.data["value"]["version"] == saved.version
    assert any(
        "synthetic distinction" in entry["text"] for entry in refreshed.data["value"]["entries"]
    )
    assert resolve(ctx.results, first.result_ref + "#/data/value") == first.data["value"]
    assert first.data["value"]["entries"] == []


def test_frozen_comparison_selects_both_actual_result_records(tools):
    ctx = begin(tools)
    left = save_record(tools, ctx, targets=[{"kind": "result", "id": "left-run"}])
    right = save_record(tools, ctx, targets=[{"kind": "result", "id": "right-run"}])
    save_record(tools, ctx, targets=[{"kind": "result", "id": "unrelated-run"}])
    from grammosaic.app.research.discussion_contracts import ComparisonReference

    request = ComparisonReference.model_validate(
        {
            "kind": "comparison",
            "left": {
                "result_id": "left-run",
                "input_id": "left-input",
                "content_result_id": "left-content",
            },
            "right": {
                "result_id": "right-run",
                "input_id": "right-input",
                "content_result_id": "right-content",
            },
        }
    ).model_dump(mode="json")
    # OwnedResult sides carry the saved result, not another request wrapper.
    reference = {
        "kind": "comparison",
        "request": request,
        "left": {"id": "left-run", "plan": {}, "value": {}},
        "right": {"id": "right-run", "plan": {}, "value": {}},
    }
    memory = current_memory(tools.service, ctx.owner, ctx.research_id, None, [reference])
    assert {e["id"] for e in memory["entries"]} == {left.id, right.id}


def test_path_records_select_exact_identity_and_follow_correction_and_dependency(tools):
    ctx = begin(tools)
    dependency = save_record(tools, ctx, targets=[{"kind": "material", "id": "basis"}])
    original = save_record(tools, ctx, targets=[{"kind": "material", "id": "original"}])
    corrected = save_record(
        tools,
        ctx,
        supersedes=original.id,
        action="correct",
        targets=[{"kind": "material", "id": "original"}],
        related_record_ids=[dependency.id],
    )
    work = save_record(tools, ctx, targets=[{"kind": "code", "id": "run"}])
    analysis = save_record(tools, ctx, targets=[{"kind": "analysis", "id": "analysis"}])
    save_record(tools, ctx, targets=[{"kind": "material", "id": "unrelated"}])
    reference = {
        "kind": "research_path",
        "value": {
            "node": {"record_id": original.id},
            "nodes": [{"target": {"kind": "code", "id": "run"}}, {"analysis_id": "analysis"}],
        },
    }
    memory = current_memory(tools.service, ctx.owner, ctx.research_id, None, [reference])
    assert {e["id"] for e in memory["entries"]} == {
        original.id,
        corrected.id,
        dependency.id,
        work.id,
        analysis.id,
    }


def test_trial_and_exploration_select_frozen_materials_without_inventing_trial_identity(tools):
    from grammosaic.assistant.tasks.memory import discussion_targets

    ctx = begin(tools)
    materials = {
        key: save_record(tools, ctx, targets=[{"kind": "material", "id": key}])
        for key in ("source", "variable", "sample", "unrelated")
    }
    trial = {
        "kind": "trial",
        "value": {
            "variables": [
                {"source_material_id": "source"},
                {"measurement": {"id": "not-a-material-id"}},
            ]
        },
    }
    targets, record_ids = discussion_targets([trial])
    assert [(t.kind, t.id) for t in targets] == [("material", "source")]
    assert not record_ids
    reference = {
        "kind": "exploration",
        "request": {
            "query": {
                "variables": ["variable"],
                "sample_variables": ["sample"],
            }
        },
    }
    memory = current_memory(tools.service, ctx.owner, ctx.research_id, None, [trial, reference])
    assert {e["id"] for e in memory["entries"]} == {
        materials[key].id for key in ("source", "variable", "sample")
    }
