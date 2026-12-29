"""Live organization accompanies actual turns without becoming scientific memory."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.context import worker_context
from grammosaic.assistant.tasks.memory import current_memory
from grammosaic.assistant.tasks.session import SessionPrompt, initialize_turn, new_turn
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.errors import NotFoundError
from grammosaic.research import activities
from grammosaic.research.activity_organization import context_summary
from grammosaic.research.choices import SaveRequirement
from grammosaic.research.records import SaveResearchRecord, save
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def turn(tools, ctx, *, parent_id=None):
    with tools.service.database.session() as session:
        research = session.get(ResearchRecord, ctx.research_id)
        task = new_turn(
            session,
            research,
            owner=ctx.owner,
            question="Check the measurement",
            resources={},
            parent_id=parent_id,
        )
        initialize_turn(
            session,
            research,
            task,
            source="host_continuation" if parent_id else "user_request",
            message="Continue the original work" if parent_id else "Check the measurement",
            operation_id=None if parent_id else str(uuid4()),
        )
        task.status = "running"
        session.commit()
        return task.id


def activity(tools, ctx, title, *, parent_id=None):
    return activities.save(
        tools.service,
        ctx.owner,
        ctx.research_id,
        activities.SaveActivity(operation_id=str(uuid4()), title=title, parent_id=parent_id),
    )


def associate(tools, ctx, value, kind, identity):
    return activities.associate(
        tools.service,
        ctx.owner,
        ctx.research_id,
        activities.AssociateSources(
            operation_id=str(uuid4()),
            activity_id=value.id,
            sources=[activities.ActivitySourceRef(kind=kind, id=identity)],
        ),
    )


def record(tools, ctx, task_id, summary, **changes):
    return save(
        tools.service,
        ctx.owner,
        ctx.research_id,
        SaveResearchRecord(
            operation_id=str(uuid4()),
            record_type="reason",
            title="Measurement scope",
            summary=summary,
            content="The exact scientific reasoning remains in this record.",
            basis="inference",
            targets=[{"kind": "task", "id": task_id}],
            **changes,
        ),
    )


def test_turn_activity_summary_reads_owned_guidance_versions(tools):
    ctx = begin(tools)
    task_id = turn(tools, ctx)
    value = activity(tools, ctx, "Measurement work")
    associate(tools, ctx, value, "task", task_id)

    def summary():
        current = context_summary(
            tools.service, ctx.owner, ctx.research_id, task_id, turn_records_only=True
        )
        full = context_summary(tools.service, ctx.owner, ctx.research_id, task_id)
        for entry in full["activities"]:
            entry.pop("source_counts", None)
        assert current == full
        return [entry["id"] for entry in current["activities"][0]["key_records"]]

    assert summary() == []
    research = tools.service.save_requirement(
        ctx.owner,
        ctx.research_id,
        SaveRequirement(operation_id=str(uuid4()), text="Check the current measure"),
    )
    requirement = research["requirements"][-1]
    identity = f"requirement:{requirement['id']}"
    associate(tools, ctx, value, "record", f"{identity}:1")
    assert summary() == [f"{identity}:1"]
    tools.service.save_requirement(
        ctx.owner,
        ctx.research_id,
        SaveRequirement(
            operation_id=str(uuid4()),
            text="Use the revised measure",
            requirement_id=requirement["id"],
            expected_version=1,
        ),
    )
    associate(tools, ctx, value, "record", f"{identity}:2")
    assert summary() == [f"{identity}:1", f"{identity}:2"]
    with pytest.raises(NotFoundError):
        context_summary(tools.service, "bob", ctx.research_id, task_id, turn_records_only=True)


def test_activity_records_refresh_science_across_turns_and_keep_explicit_objects(tools):
    ctx = begin(tools)
    original_task = turn(tools, ctx)
    another_task = turn(tools, ctx)
    original = record(tools, ctx, original_task, "Original interpretation")
    other = record(tools, ctx, another_task, "Other topic interpretation")
    tools.service.save_requirement(
        ctx.owner,
        ctx.research_id,
        SaveRequirement(operation_id=str(uuid4()), text="Do not equate coverage with association"),
    )
    # Organizational references identify original records, even after correction.
    organization = {
        "current_activity_ids": ["work"],
        "primary_activity_id": "work",
        "activities": [
            {"id": "purpose", "key_records": [{"id": original.id}]},
            {"id": "work", "parent_id": "purpose", "key_records": []},
            {"id": "other", "key_records": [{"id": other.id}]},
        ],
    }
    current_task = turn(tools, ctx)
    memory = current_memory(
        tools.service,
        ctx.owner,
        ctx.research_id,
        current_task,
        [],
        activity_context=organization,
    )
    assert original.id in {entry["id"] for entry in memory["entries"]}
    assert other.id not in {entry["id"] for entry in memory["entries"]}
    assert any(
        entry.get("summary") == "Do not equate coverage with association"
        for entry in memory["entries"]
    )
    corrected = record(
        tools,
        ctx,
        original_task,
        "Coverage alone establishes no association",
        action="correct",
        supersedes=original.id,
    )
    refreshed = current_memory(
        tools.service,
        ctx.owner,
        ctx.research_id,
        current_task,
        [{"kind": "research_path", "value": {"node": {"record_id": other.id}}}],
        activity_context=organization,
    )
    entries = {entry["id"]: entry for entry in refreshed["entries"]}
    assert entries[corrected.id]["summary"] == corrected.summary
    assert entries[original.id]["status"] == "superseded"
    assert "summary" not in entries[original.id]
    assert entries[other.id]["summary"] == other.summary
    assert "activities" not in refreshed


def test_live_activity_directory_appends_delta_and_survives_stage_handoff():
    organization = {
        "current_activity_ids": ["work"],
        "primary_activity_id": "work",
        "activities": [{"id": "work", "title": "Original grouping", "key_records": []}],
        "ungrouped_count": 1,
        "read": {"overview": "workspace.activity.read"},
    }
    frame = {"research_activities": organization, "research_memory": {"entries": []}}
    prompt = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: []))
    prompt.messages("Research guidance", [], [])
    opaque = {"type": "reasoning", "encrypted_content": "Keep opaque reasoning exactly"}
    call = {
        "type": "function_call",
        "call_id": "read",
        "name": "research__memory",
        "arguments": "{}",
    }
    prompt.extend([opaque, call])
    prompt.append_output("read", {"status": "ok", "data": {"value": "Original observation"}})
    organization["activities"][0]["title"] = "Current grouping"
    organization["ungrouped_count"] = 0
    updated = prompt.messages("Research guidance", [], [])
    assert current_frame(updated)["research_activities"] == organization
    assert updated[2:-1] == [
        opaque,
        call,
        {
            "type": "function_call_output",
            "call_id": "read",
            "output": json.dumps({"status": "ok", "data": {"value": "Original observation"}}),
        },
    ]
    assert "Original grouping" in updated[1]["content"]
    assert "Original grouping" not in updated[-1]["content"]
    assert sum("research_activities" in message.get("content", "") for message in updated) == 2
    # A delivered stage starts another reading segment of the same activity.
    prompt.handoff(0, [], "actual-task", 2)
    rebased = prompt.messages("Research guidance", [], [])
    assert current_frame(rebased)["research_activities"] == organization
    assert current_frame(rebased)["completed_work"]["task_id"] == "actual-task"
    assert "research_activities" not in current_frame(rebased)["completed_work"]
    assert rebased[2:] == updated[2:-1]
    frame.pop("research_activities")
    removed = prompt.messages("Research guidance", [], [])
    assert "research_activities" not in current_frame(removed)


def test_bounded_workers_and_independent_review_do_not_receive_author_organization():
    ctx = SimpleNamespace(research={"requirements": [], "notes": "Author's preferred answer"})
    scope = {
        "title": "Independent reading",
        "question": "What does the evidence support?",
        "rationale": "Read independently",
        "expected_output": "Concerns",
        "allow_computation": False,
    }
    for extra in ({}, {"purpose": "readability"}, {"review": {"facts": [], "subject": "report"}}):
        frame = worker_context(
            ctx,
            {"worker": {**scope, **extra}},
            "ignored",
            None,
            {},
            [],
        )
        assert {"research_activities", "activity_context_note", "memory_reader"}.isdisjoint(frame)
        assert "Author's preferred answer" not in json.dumps(frame)


def test_activity_update_patches_record_membership_without_echoing_the_directory():
    records = [
        {"id": str(index), "read": {"tool": "research.record.read", "record_id": str(index)}}
        for index in range(25)
    ]
    organization = {
        "activities": [
            {"id": "work", "title": "Current work", "key_records": records},
            {"id": "retired", "title": "Retired work"},
        ],
    }
    prompt = SessionPrompt(
        {"research_activities": organization}, [], SimpleNamespace(catalogue=lambda: [])
    )
    prompt.messages("Research guidance", [], [])
    new_record = {"id": "new", "read": {"tool": "research.record.read", "record_id": "new"}}
    records[2:] = records[3:] + [new_record]
    custom_record = {"id": "custom", "read": {"tool": "workspace.activity.source", "id": "custom"}}
    records.append(custom_record)
    organization["activities"][0]["title"] = "Updated work"
    organization["activities"][1] = {"id": "added", "title": "Additional work"}
    messages = prompt.messages("Research guidance", [], [])
    update = json.loads(messages[-1]["content"])["object_updates"]["research_activities"]
    delta = update["directory_updates"]["activities"]
    assert delta["upsert"] == [{"id": "added", "title": "Additional work"}]
    assert delta["remove"] == [["retired"]]
    assert delta["entry_updates"] == [
        {
            "key": ["work"],
            "changes": {
                "replace": {"title": "Updated work"},
                "remove": [],
                "directory_updates": {
                    "key_records": {
                        "key_fields": ["id"],
                        "upsert": [{"id": "new"}, custom_record],
                        "remove": [["2"]],
                    }
                },
            },
        }
    ]
    reading = current_frame(messages)
    assert "research.record.read(record_id=entry.id)" in reading["context_update_protocol"]
    assert reading["research_activities"]["activities"][0]["key_records"] == [
        *({"id": item["id"]} for item in records[:-1]),
        custom_record,
    ]


@pytest.mark.parametrize("background", [False, True])
def test_runner_refreshes_actual_activity_without_latest_discussion(tools, background):
    ctx = begin(tools)
    parent = turn(tools, ctx)
    original = activity(tools, ctx, "Original measurement work")
    associate(tools, ctx, original, "task", parent)
    judgment = record(tools, ctx, parent, "The original measurement meaning remains applicable")
    associate(tools, ctx, original, "record", judgment.id)
    current = turn(tools, ctx, parent_id=parent) if background else parent
    # This later foreground activity is unrelated to the still-running child.
    latest = turn(tools, ctx)
    other = activity(tools, ctx, "Later unrelated question")
    associate(tools, ctx, other, "task", latest)
    ctx.task_id, ctx.task_generation = current, 1
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["research.memory"]))
    observed = []

    class Client:
        async def respond(self, **kwargs):
            messages = kwargs["input"]
            frame = current_frame(messages)
            observed.append(deepcopy(frame))
            organization = frame["research_activities"]
            assert organization["primary_activity_id"] == original.id
            assert organization["current_activity_ids"] == [original.id]
            assert (
                sum("research_activities" in message.get("content", "") for message in messages)
                == (2 if len(observed) == 2 else 1)
            )
            by_id = {entry["id"]: entry for entry in organization["activities"]}
            assert [entry["id"] for entry in by_id[original.id]["key_records"]] == [judgment.id]
            assert "summary" not in by_id[original.id]["key_records"][0]
            memory = {entry["id"]: entry for entry in frame["research_memory"]["entries"]}
            assert memory[judgment.id]["summary"] == judgment.summary
            assert judgment.summary not in json.dumps(organization)
            if len(observed) == 1:
                assert by_id[original.id]["title"] == original.title
                activities.save(
                    tools.service,
                    ctx.owner,
                    ctx.research_id,
                    activities.SaveActivity(
                        operation_id=str(uuid4()),
                        id=original.id,
                        title="Clarified measurement work",
                    ),
                )
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "memory",
                            "name": "research__memory",
                            "arguments": "{}",
                        }
                    ]
                }, {}
            if len(observed) == 2:
                assert by_id[original.id]["title"] == "Clarified measurement work"
                assert "Original measurement work" in messages[1]["content"]
                assert "activities" not in frame["research_memory"]
                activities.save(
                    tools.service,
                    ctx.owner,
                    ctx.research_id,
                    activities.SaveActivity(
                        operation_id=str(uuid4()),
                        id=original.id,
                        title="Resolved measurement question",
                    ),
                )
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "stage",
                            "name": "finish",
                            "arguments": json.dumps(
                                {"disposition": "continue", "text": "Scope checked."}
                            ),
                        }
                    ]
                }, {}
            assert len(observed) == 3
            assert by_id[original.id]["title"] == "Resolved measurement question"
            assert frame["completed_work"]["task_id"] == current
            assert "research_activities" not in frame["completed_work"]
            return response({"step": {"kind": "answer", "text": "Original work checked."}}), {}

    result = asyncio.run(
        agent.run(
            Client(),
            {
                "memory_reader": "research.memory",
                "current_request": {
                    "source": "host_continuation" if background else "actual_user_message",
                    "text": "Continue original work",
                },
            },
        )
    )
    assert result["text"] == "Original work checked."
    assert len(observed) == 3
