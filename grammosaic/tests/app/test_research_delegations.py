"""Persisted background delivery lifecycle, using only synthetic preparation data."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.research import delegations as d
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import specification
from tests.fixtures.autoresearch import outstanding as outstanding  # noqa: F401
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def saved(outstanding):
    f, actions, _, value, _ = outstanding
    with actions.database.session() as session:
        return deepcopy(d.find(session.get(ResearchRecord, f.research["id"]), value["id"]))


@pytest.mark.parametrize("resume", [False, True])
def test_background_resources_are_read_before_write_transaction(outstanding, monkeypatch, resume):
    from grammosaic.research.objects import Operation

    f, actions, _, value, submitted = outstanding
    if resume:
        with actions.database.session() as session:
            record = session.get(ResearchRecord, f.research["id"])
            d.put(record, {**value, "status": "failed"})
            session.commit()
    original = actions.tasks.resources
    reads = []

    def resources():
        with actions.database.session() as session:
            session.execute(text("PRAGMA busy_timeout=10"))
            session.execute(text("BEGIN IMMEDIATE"))
            session.commit()
        reads.append(True)
        return original()

    monkeypatch.setattr(actions.tasks, "resources", resources)
    if resume:
        d.control(
            actions.research,
            f.owner,
            f.research["id"],
            value["id"],
            Operation(**op()),
            resume=True,
        )
    else:
        d.feedback(actions.research, "preparation", f.payload["id"], 1)
    assert reads == [True]
    assert len(submitted) == 1
    assert submitted[0]["resources"] == original()


@pytest.mark.parametrize("change", [None, "title", "question", "generation", "stopped"])
def test_feedback_delivers_exact_preparation_once_after_commit(outstanding, change, monkeypatch):
    f, actions, plan, value, submitted = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        row = session.get(PreparationRow, f.payload["id"])
        if change in {"title", "question"}:
            record.payload = {
                **record.payload,
                "plans": [
                    {**p, change: "Changed"} if p["id"] == plan["id"] else p
                    for p in record.payload["plans"]
                ],
            }
        if change == "generation":
            row.generation += 1
        if change == "stopped":
            d.stop_for_job(session, actions.research, row)
        session.commit()
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    current = saved(outstanding)
    assert current["request"] == value["request"] and current["plan"] == value["plan"]
    expected = {"question": "needs_input", "generation": "waiting", "stopped": "stopped"}
    assert current["status"] == expected.get(change, "delivering")
    assert len(submitted) == (change in {None, "title"})
    if submitted:
        assert submitted[0]["background_delivery"]
        assert submitted[0]["delegation_id"] == value["id"]
    monkeypatch.setattr(
        actions.tasks,
        "resources",
        lambda: pytest.fail("Inactive feedback must not reread resources"),
    )
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    assert saved(outstanding) == current
    assert len(submitted) == (change in {None, "title"})


@pytest.mark.parametrize("status", ["failed", "stopped"])
def test_background_failure_preserves_original_reason(outstanding, status):
    f, actions, _, value, submitted = outstanding
    with actions.database.session() as session:
        row = session.get(PreparationRow, f.payload["id"])
        row.status = status
        row.payload = {**row.payload, "error": "Synthetic source unavailable"}
        session.commit()
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    current = saved(outstanding)
    assert current["status"] == status
    assert current["feedback"] == "Synthetic source unavailable"
    assert current["request"] == value["request"]
    assert current["waiting"] is None and not submitted


@pytest.mark.parametrize("status, expected", [("succeeded", "completed"), ("failed", "failed")])
def test_only_latest_delivery_task_can_finish_shared_request(outstanding, status, expected):
    f, actions, _, value, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(record, {**value, "status": "delivering", "task_id": "latest"})
        stale = SimpleNamespace(
            id="older",
            research_id=record.id,
            payload={"delegation_id": value["id"], "error": "old failure"},
        )
        d.update_from_task(session, actions.research, stale, status)
        assert d.find(record, value["id"])["status"] == "delivering"
        latest = SimpleNamespace(
            id="latest",
            research_id=record.id,
            payload={"delegation_id": value["id"], "error": "Delivery unavailable"},
        )
        d.update_from_task(session, actions.research, latest, status)
        session.commit()
    assert saved(outstanding)["status"] == expected
    if status == "failed":
        assert saved(outstanding)["feedback"] == "Delivery unavailable"


@pytest.mark.parametrize("operation", ["stop", "resume"])
def test_delegation_controls_require_research_owner(outstanding, operation):
    f, _, _, value, submitted = outstanding
    response = f.b.post(
        f"/api/researches/{f.research['id']}/delegations/{value['id']}/{operation}",
        json=op(),
    )
    assert response.status_code == 404, response.text
    assert saved(outstanding)["status"] == "waiting"
    assert not submitted


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("deliverable", ["analysis_result", "research"])
def test_run_feedback_keeps_actual_result_identity_and_original_plan(
    outstanding, changed, deliverable
):
    from grammosaic.app.storage import RelationshipJobRow
    from tests.fixtures.assistant.frozen_reviews import save_plan

    f, actions, plan, value, submitted = outstanding
    scientific = save_plan(f, specification(f.source.id))
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(
            record,
            {
                **value,
                "deliverable": deliverable,
                "waiting": {"kind": "run", "id": "original-run", "generation": 3},
            },
        )
        session.add(
            RelationshipJobRow(
                id="original-run",
                research_id=record.id,
                plan_id=scientific["id"],
                kind="run",
                status="succeeded",
                generation=3,
                binding={"delegation_id": value["id"], "plan": {"workspace_plan": plan}},
                payload={
                    "result_handle": "saved-result",
                    "input_id": "original-input",
                    "content_result_id": "original-content",
                },
            )
        )
        if changed:
            record.payload = {
                **record.payload,
                "plans": [
                    {**p, "question": "A different question"} if p["id"] == plan["id"] else p
                    for p in record.payload["plans"]
                ],
            }
        session.commit()
    d.feedback(actions.research, "run", "original-run", 3)
    current = saved(outstanding)
    assert current["result"] == {
        "kind": "result",
        "result_handle": "saved-result",
        "input_id": "original-input",
        "content_result_id": "original-content",
        "contrast_index": None,
        "family_comparison": None,
        "category_difference_selection": None,
    }
    assert current["plan"] == value["plan"] and current["request"] == value["request"]
    needs_input = changed and deliverable != "research"
    assert current["status"] == ("needs_input" if needs_input else "delivering")
    assert len(submitted) == (not needs_input)
    if changed and deliverable == "research":
        assert "本次反馈仍属于原输入" in current["feedback"]
        assert submitted[0]["input"]["plans"][0]["question"] == "A different question"
        # This fixture has no original task; only actual source continuations are background.
        assert not submitted[0]["background_delivery"]
    d.feedback(actions.research, "run", "original-run", 3)
    assert saved(outstanding) == current


def test_resume_does_not_replace_delivery_waiting_for_user_answer(outstanding):
    from sqlalchemy import select

    from grammosaic.app.storage import TaskRow

    f, actions, _, value, submitted = outstanding
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    task = submitted[0]
    assert actions.tasks.write(
        task["id"],
        task["generation"],
        "message",
        {"role": "assistant", "text": "Which coverage limitation should I explain first?"},
        status="waiting_for_input",
    )
    before = saved(outstanding)
    assert before["status"] == "needs_input" and before["task_id"] == task["id"]
    with actions.database.session() as session:
        original_ids = list(session.scalars(select(TaskRow.id)))
    response = f.a.post(
        f"/api/researches/{f.research['id']}/delegations/{value['id']}/resume",
        json=op(),
    )
    assert response.status_code == 409, response.text
    assert saved(outstanding) == before
    assert actions.tasks.get(f.owner, f.research["id"], task["id"])["status"] == "waiting_for_input"
    with actions.database.session() as session:
        assert list(session.scalars(select(TaskRow.id))) == original_ids
    assert len(submitted) == 1


@pytest.mark.parametrize("change", ["question", "title"])
def test_advance_checks_scientific_direction_before_next_stage(outstanding, change):
    from grammosaic.errors import ConflictError

    f, actions, plan, value, submitted = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        record.payload = {
            **record.payload,
            "plans": [
                {**p, change: "Changed"} if p["id"] == plan["id"] else p
                for p in record.payload["plans"]
            ],
        }
        source = session.get(PreparationRow, f.payload["id"])
        next_job = SimpleNamespace(
            kind="input", id="next-input", generation=2, binding={"saved": True}
        )
        if change == "question":
            with pytest.raises(ConflictError):
                d.advance(session, record, source, next_job)
            assert next_job.binding == {"saved": True}
            assert d.find(record, value["id"]) == value
        else:
            d.advance(session, record, source, next_job)
            current = d.find(record, value["id"])
            assert current["status"] == "waiting"
            assert current["waiting"] == {"kind": "input", "id": "next-input", "generation": 2}
            assert current["plan"] == value["plan"] and current["request"] == value["request"]
            assert next_job.binding == {"saved": True, "delegation_id": value["id"]}
    assert not submitted


def test_ordinary_research_reuses_original_delegation_through_background_feedback(outstanding):
    from grammosaic.app.storage import TaskRow

    f, actions, plan, value, submitted = outstanding
    resources = actions.tasks.resources()
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        ordinary = d.put(
            record,
            {
                **value,
                "deliverable": "research",
                "plan": None,
                "targets": [],
                "status": "active",
                "waiting": None,
            },
        )
        task_id = actions._continue(
            session,
            record,
            None,
            f.owner,
            "继续原研究",
            resources=resources,
            delegation=ordinary,
        )
        source = session.get(TaskRow, task_id)
        source.status = "running"
        job = session.get(PreparationRow, f.payload["id"])
        bound = d.begin(
            session,
            record,
            plan,
            job,
            "preparation",
            source=source,
            message=SimpleNamespace(text="仅针对覆盖的局部说明", event_id=456),
            deliverable="preparation_overview",
        )
        assert bound["id"] == value["id"] and bound["request"] == value["request"]
        assert bound["deliverable"] == "research" and bound["plan"] == plan
        assert bound["targets"] == [{"kind": "plan", "id": plan["id"]}]
        assert len(record.payload["delegations"]) == 1
        assert job.binding["delegation_id"] == value["id"]
        # Finishing the assistant turn cannot finish or unbind pending numerical work.
        source.status = "succeeded"
        d.update_from_task(session, actions.research, source, "succeeded")
        assert d.find(record, value["id"])["status"] == "waiting"
        session.commit()
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    current = saved(outstanding)
    assert current["id"] == value["id"] and current["status"] == "delivering"
    assert len(submitted) == 1 and not submitted[0]["background_delivery"]
    import json

    notification = submitted[0]["question"]
    assert "Saved background work has finished" not in notification
    completion = json.loads(notification.splitlines()[-1])
    assert completion["kind"] == "preparation" and completion["status"] == "ready"
    assert completion["read"] == {
        "tool": "analysis.job",
        "arguments": {"job_id": f.payload["id"]},
    }
    with actions.database.session() as session:
        source = session.get(TaskRow, current["task_id"])
        source.status = "succeeded"
        d.update_from_task(session, actions.research, source, "succeeded")
        session.commit()
    assert saved(outstanding)["status"] == "active"
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    assert len(submitted) == 1


@pytest.mark.parametrize(
    "disposition,expected",
    [
        ("wait_background", "waiting"),
        ("blocked", "needs_input"),
        ("answer", "active"),
        ("deliver", "active"),
    ],
)
def test_research_turn_disposition_does_not_complete_the_mandate(
    outstanding, disposition, expected
):
    f, actions, _, value, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(
            record,
            {**value, "deliverable": "research", "status": "delivering", "task_id": "current"},
        )
        row = SimpleNamespace(
            id="current",
            research_id=record.id,
            payload={
                "delegation_id": value["id"],
                "result": {"disposition": disposition, "text": "Actual current answer or obstacle"},
            },
        )
        d.update_from_task(session, actions.research, row, "succeeded")
        session.commit()
    assert saved(outstanding)["status"] == expected
    if disposition == "blocked":
        assert saved(outstanding)["feedback"] == "Actual current answer or obstacle"


@pytest.mark.parametrize("delivery", ["partial", "blocked"])
def test_partial_fixed_delivery_does_not_mark_original_request_complete(outstanding, delivery):
    f, actions, _, value, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(record, {**value, "status": "delivering", "task_id": "current"})
        row = SimpleNamespace(
            id="current",
            research_id=record.id,
            payload={
                "delegation_id": value["id"],
                "result": {
                    "delivery": {"status": delivery},
                    "text": "Original product remains unread",
                },
            },
        )
        d.update_from_task(session, actions.research, row, "succeeded")
        session.commit()
    assert saved(outstanding)["status"] == "needs_input"


@pytest.mark.parametrize("second_state", ["succeeded", "stopped", "failed", "superseded"])
def test_research_comparison_uses_one_notice_path_and_preserves_both_original_sides(
    outstanding, second_state
):
    from grammosaic.app.storage import RelationshipJobRow, TaskRow
    from grammosaic.research.background_work import deliver
    from tests.fixtures.assistant.frozen_reviews import save_plan

    f, actions, plan, value, submitted = outstanding
    scientific = save_plan(f, specification(f.source.id))
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(
            record,
            {
                **value,
                "deliverable": "research",
                "comparison_plan": deepcopy(plan),
                "waiting": {"kind": "run", "id": "right-run", "generation": 1},
            },
        )
        prepared = session.get(PreparationRow, f.payload["id"])
        prepared.payload = {
            **prepared.payload,
            "comparison_input_job_ids": ["left-input", "right-input"],
        }
        for side in ("left", "right"):
            session.add(
                RelationshipJobRow(
                    id=side + "-input",
                    research_id=record.id,
                    plan_id=scientific["id"],
                    kind="input",
                    status="ready",
                    generation=1,
                    binding={"delegation_id": value["id"]},
                    payload={"run_job_id": side + "-run"},
                )
            )
            session.add(
                RelationshipJobRow(
                    id=side + "-run",
                    research_id=record.id,
                    plan_id=scientific["id"],
                    kind="run",
                    status="succeeded" if side == "left" else "running",
                    generation=1,
                    binding={"delegation_id": value["id"]},
                    payload={
                        "result_handle": side + "-result",
                        "input_id": side + "-original-input",
                        "content_result_id": side + "-original-content",
                    },
                )
            )
        session.commit()
    d.feedback(actions.research, "run", "left-run", 1)
    assert len(submitted) == 1  # A ready side is not hidden behind the other running side.
    assert saved(outstanding)["comparison_results"] == []
    with actions.database.session() as session:
        task = session.get(TaskRow, submitted[0]["id"])
        task.status = "succeeded"
        right = session.get(RelationshipJobRow, "right-run")
        right.status = "succeeded" if second_state == "superseded" else second_state
        if second_state == "superseded":
            right.generation += 1
        session.commit()
    d.feedback(actions.research, "run", "right-run", 1)
    deliver(actions.research, f.owner, f.research["id"])
    results = saved(outstanding)["comparison_results"]
    if second_state == "succeeded":
        assert [
            (item["result_handle"], item["input_id"], item["content_result_id"]) for item in results
        ] == [
            (side + "-result", side + "-original-input", side + "-original-content")
            for side in ("left", "right")
        ]
    else:
        assert results == []
    assert len(submitted) == (1 if second_state == "superseded" else 2)


@pytest.mark.parametrize("status", ["failed", "stopped", "completed"])
@pytest.mark.parametrize("changed", [False, True])
def test_registered_research_input_can_advance_after_turn_failure(outstanding, status, changed):
    from grammosaic.errors import ConflictError

    f, actions, plan, value, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        value = d.put(record, {**value, "deliverable": "research", "status": status})
        if changed:
            record.payload = {
                **record.payload,
                "plans": [
                    {**p, "question": "Changed scientific question"}
                    if p["id"] == plan["id"] else p
                    for p in record.payload["plans"]
                ],
            }
        source = SimpleNamespace(
            kind="input", id="approved-input", generation=1,
            binding={"delegation_id": value["id"], "run_request": {"authorized": True}},
        )
        next_job = SimpleNamespace(
            kind="run", id="authorized-run", generation=1,
            binding={"plan": {"workspace_plan": plan}},
        )
        if status == "failed" and not changed:
            d.advance(session, record, source, next_job)
            assert next_job.binding["delegation_id"] == value["id"]
            assert d.find(record, value["id"])["waiting"]["id"] == "authorized-run"
        else:
            with pytest.raises(ConflictError):
                d.advance(session, record, source, next_job)
            assert "delegation_id" not in next_job.binding


@pytest.mark.parametrize("stopped", [False, True])
def test_ready_input_with_blocked_run_reports_after_host_failure(outstanding, stopped):
    from grammosaic.app.storage import RelationshipJobRow, TaskRow
    from grammosaic.research.background_work import pending
    from tests.fixtures.assistant.frozen_reviews import save_plan

    f, actions, plan, value, submitted = outstanding
    scientific = save_plan(f, specification(f.source.id))
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        host_id = actions._continue(
            session, record, None, f.owner, "Original research",
            resources=actions.tasks.resources(),
        )
        host = session.get(TaskRow, host_id)
        host.status = "failed"
        host.payload = {**host.payload, "delegation_id": value["id"], "error": "API failure"}
        d.put(record, {
            **value, "deliverable": "research", "task_id": host_id,
            "status": "stopped" if stopped else "failed",
        })
        # The input remains valid even when chaining was rejected. An intent to
        # run is not an actual running calculation and must not hide its error.
        session.add(RelationshipJobRow(
            id="ready-blocked-input", research_id=record.id, plan_id=scientific["id"],
            kind="input", status="ready", generation=1,
            binding={"delegation_id": value["id"]},
            payload={"run_requested": True, "input_id": "saved-input", "error": "Adoption changed"},
        ))
        session.flush()
        assert pending(session, record, value["id"]) == []
        session.commit()
    d.feedback(actions.research, "input", "ready-blocked-input", 1)
    assert len(submitted) == (0 if stopped else 1)
    if not stopped:
        assert "Adoption changed" in submitted[0]["question"]
        with actions.database.session() as session:
            record = session.get(ResearchRecord, f.research["id"])
            child = session.get(TaskRow, submitted[0]["id"])
            child.status = "failed"
            d.update_from_task(session, actions.research, child, "failed")
            session.commit()
        from grammosaic.research.background_work import deliver

        deliver(actions.research, f.owner, f.research["id"])
        d.feedback(actions.research, "input", "ready-blocked-input", 1)
        assert len(submitted) == 1  # No automatic retry of the same failed delivery.


@pytest.mark.parametrize("changed_input", [False, True])
def test_analysis_frame_uses_published_run_plan_not_mutable_delegation(outstanding, changed_input):
    from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow
    from grammosaic.assistant.tasks.autoresearch import frame
    from tests.fixtures.assistant.frozen_reviews import save_plan

    f, actions, plan, value, _ = outstanding
    scientific = save_plan(f, specification(f.source.id))
    original = {**plan, "id": "original-atla-plan", "objective": {"population": "atla1278"}}
    current = {**plan, "id": "new-aust-plan", "objective": {"population": "aust1307"}}
    frozen = {"workspace_plan": original}
    binding = {
        "kind": "result", "result_handle": "original-result",
        "input_id": "original-input", "content_result_id": "original-content",
    }
    with actions.database.session() as session:
        session.add(RelationshipJobRow(
            id="original-input-job", research_id=f.research["id"], plan_id=scientific["id"],
            kind="input", status="ready", generation=1,
            binding={"plan": frozen},
            payload={"input_id": "other" if changed_input else "original-input"},
        ))
        session.add(RelationshipJobRow(
            id="original-result-run", research_id=f.research["id"], plan_id=scientific["id"],
            kind="run", status="succeeded", generation=1,
            binding={"plan": frozen}, payload={
                "result_handle": "original-result", "input_job_id": "original-input-job",
                "input_id": "original-input", "content_result_id": "original-content",
            },
        ))
        session.flush()
        session.add(RelationshipResultRow(
            id="original-result", run_id="original-result-run", payload={
                "generation": 1, "input_job_id": "original-input-job",
                "input_id": "original-input", "content_result_id": "original-content",
            },
        ))
        session.commit()
    result = frame(value, {"delegations": [{**value, "plan": current, "result": binding}]},
                   service=actions.research, owner=f.owner, research_id=f.research["id"])
    if changed_input:
        assert result["existing_analyses"] == []
    else:
        assert result["existing_analyses"] == [{
            "plan_id": original["id"], "objective": original["objective"],
            "result_binding": binding,
            "read": {"tool": "analysis.result", "arguments": {"result_id": "original-result"}},
        }]


def test_new_research_plan_clears_previous_result(outstanding):
    from grammosaic.research.autoresearch import plan_saved

    f, actions, plan, value, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(record, {**value, "deliverable": "research", "result": {
            "kind": "result", "result_handle": "old-result",
            "input_id": "old-input", "content_result_id": "old-content",
        }})
        new_plan = {**plan, "id": "new-plan"}
        plan_saved(record, SimpleNamespace(payload={"delegation_id": value["id"]}), new_plan)
        assert d.find(record, value["id"])["plan"] == new_plan
        assert d.find(record, value["id"])["result"] is None


def test_late_run_does_not_attach_old_result_to_new_research_plan(outstanding):
    from grammosaic.app.storage import RelationshipJobRow
    from tests.fixtures.assistant.frozen_reviews import save_plan

    f, actions, plan, value, submitted = outstanding
    scientific = save_plan(f, specification(f.source.id))
    current = {**plan, "id": "new-plan"}
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(record, {**value, "deliverable": "research", "plan": current, "result": None})
        session.add(RelationshipJobRow(
            id="late-original-run", research_id=record.id, plan_id=scientific["id"],
            kind="run", status="succeeded", generation=1,
            binding={"delegation_id": value["id"], "plan": {"workspace_plan": plan}},
            payload={"result_handle": "old-result", "input_id": "old-input",
                     "content_result_id": "old-content"},
        ))
        session.commit()
    d.feedback(actions.research, "run", "late-original-run", 1)
    assert saved(outstanding)["plan"] == current
    assert saved(outstanding)["result"] is None
    assert len(submitted) == 1  # Original work still reports completion through its exact reader.


@pytest.mark.parametrize("worker_status", ["succeeded", "failed"])
def test_pending_run_delivery_skips_worker_rows_without_retrying_failed_notice(
    outstanding, worker_status
):
    from grammosaic.app.storage import RelationshipJobRow, TaskRow
    from grammosaic.research.background_work import deliver
    from tests.fixtures.assistant.frozen_reviews import save_plan

    f, actions, plan, value, submitted = outstanding
    scientific = save_plan(f, specification(f.source.id))
    resources = actions.tasks.resources()
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        host_id = actions._continue(
            session, record, None, f.owner, "Original research", resources=resources,
        )
        host = session.get(TaskRow, host_id)
        host.status = "succeeded"
        host.payload = {
            **host.payload, "delegation_id": value["id"],
            "result": {"disposition": "wait_background"},
        }
        d.put(record, {**value, "deliverable": "research", "task_id": host_id, "status": "waiting"})
        session.add(TaskRow(
            id="finished-review-worker", research_id=record.id, kind=host.kind,
            status=worker_status, version=1, generation=1,
            payload={"worker": {"delegation_id": value["id"], "title": "Review"}},
        ))
        session.add(RelationshipJobRow(
            id="pending-finished-run", research_id=record.id, plan_id=scientific["id"],
            kind="run", status="succeeded", generation=1,
            binding={"delegation_id": value["id"], "background_notice": {
                "delegation_id": value["id"], "generation": 1, "pending": True,
            }},
            payload={"result_handle": "finished-result", "input_id": "original-input",
                     "content_result_id": "original-content"},
        ))
        session.commit()
    deliver(actions.research, f.owner, f.research["id"])
    assert len(submitted) == 1
    assert "pending-finished-run" in submitted[0]["question"]
    with actions.database.session() as session:
        row = session.get(RelationshipJobRow, "pending-finished-run")
        assert row.binding["background_notice"]["pending"] is False
        assert row.binding["background_notice"]["delivered_task_id"] == submitted[0]["id"]
        child = session.get(TaskRow, submitted[0]["id"])
        child.status = "failed"
        d.update_from_task(session, actions.research, child, "failed")
        session.commit()
    deliver(actions.research, f.owner, f.research["id"])
    assert len(submitted) == 1
