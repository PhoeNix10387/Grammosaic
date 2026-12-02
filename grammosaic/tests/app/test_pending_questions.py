"""Pending discussion reads use the same original-context validity as replies."""

import pytest

from grammosaic.app.storage import ResearchRecord, TaskRow
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.requested_analysis import context, task
from tests.fixtures.requested_analysis import requested as requested  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def publish(o):
    original = task(o)
    root = f"/api/researches/{o.research['id']}/actions"
    response = o.a.post(
        root + "/questions",
        json=op(
            context=context(original).model_dump(),
            question="哪些居住类别需要单列？",
            gaps=["需要专家确认定义"],
        ),
    )
    assert response.status_code == 200, response.text
    return root, original, response.json()


def test_pending_question_removed_after_original_reply(requested):
    o = requested
    root, original, question = publish(o)
    response = o.a.get(root + "/questions")
    assert response.status_code == 200, response.text
    assert response.json() == [question]
    assert question["origin"]["task_id"] == original["id"]
    reply = o.a.post(root + "/choices", json=op(question_id=question["id"], outcome="defer"))
    assert reply.status_code == 200, reply.text
    assert o.a.get(root + "/questions").json() == []


def test_pending_questions_check_research_ownership(requested):
    root, _, _ = publish(requested)
    assert requested.b.get(root + "/questions").status_code == 404
    assert requested.a.get("/api/researches/missing/actions/questions").status_code == 404


@pytest.mark.parametrize("invalid", ["stopped", "failed", "stale", "generation", "evidence"])
def test_pending_questions_follow_current_context_and_reject_ended_scope(requested, invalid):
    o = requested
    root, original, question = publish(o)
    with o.service.database.session() as session:
        row = session.get(TaskRow, original["id"])
        if invalid == "generation":
            row.generation += 1
        elif invalid == "evidence":
            research = session.get(ResearchRecord, o.research["id"])
            research.payload = {**research.payload, "evidence": "changed-evidence"}
        else:
            row.status = invalid
        session.commit()
    response = o.a.get(root + "/questions")
    assert response.status_code == 200, response.text
    if invalid in {"failed", "generation", "evidence"}:
        # An unanswered expert question survives a failed attempt or generation
        # advance or unrelated workspace selection edit.
        assert response.json() == [question]
        reply = o.a.post(root + "/choices", json=op(question_id=question["id"], outcome="defer"))
        assert reply.status_code == 200, reply.text
        assert o.a.get(root + "/questions").json() == []
        return
    assert response.json() == []
    reply = o.a.post(root + "/choices", json=op(question_id=question["id"], outcome="defer"))
    assert reply.status_code == 409, reply.text
