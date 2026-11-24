"""Independent review sees the researcher's request with its original provenance."""

import pytest


from grammosaic.app.storage import TaskRow
from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tasks.context import bounded_worker_context
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.handlers.workers import ReviewRequest
from grammosaic.assistant.tools.types import Invocation
from grammosaic.research import delegations
from grammosaic.research.choices import SaveRequirement
from grammosaic.research.objects import Operation
from grammosaic.research.reading import current_requirements
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


def test_guidance_reference_only_compacts_exact_current_guidance():
    guidance = [{"id": "guidance", "version": 2, "text": "Compare actual behavior."}]
    facts = {"expert_guidance": [dict(guidance[0])], "nodes": {"scope": "saved input"}}
    projected = reviewers.guidance_reference(facts, guidance)
    assert "expert_guidance" not in projected
    assert projected["expert_guidance_from"] == (
        "Use top-level expert_guidance; it contains exactly the same "
        "guidance and versions as this context."
    )
    assert projected["nodes"] == facts["nodes"]
    assert facts["expert_guidance"] == guidance
    for different in (
        [{**guidance[0], "version": 1}],
        [{**guidance[0], "text": "Compare norms."}],
        [],
        [*guidance, {"id": "targeted", "version": 1, "text": "Check source."}],
    ):
        original = {"expert_guidance": different, "nodes": {}}
        assert reviewers.guidance_reference(original, guidance) is original
    missing = {"nodes": {}}
    assert reviewers.guidance_reference(missing, guidance) is missing


def test_review_guidance_projection_rechecks_refreshed_guidance_without_mutation():
    original = [{"id": "guidance", "version": 1, "text": "Use observations."}]
    current = [{"id": "guidance", "version": 2, "text": "Use direct observations."}]
    frame = {
        "review_stage": "independent",
        "expert_guidance": original,
        "scientific_facts": {"expert_guidance": original, "nodes": {}},
    }
    initial = reviewers.compact_guidance(frame)
    assert "expert_guidance_from" in initial["scientific_facts"]
    assert "current_author_basis" not in initial
    frame["expert_guidance"] = current
    frame["current_author_basis"] = {"expert_guidance": current, "reviewed_nodes": {}}
    refreshed = reviewers.compact_guidance(frame)
    assert refreshed["scientific_facts"]["expert_guidance"] == original
    assert "expert_guidance_from" in refreshed["current_author_basis"]
    assert frame["scientific_facts"]["expert_guidance"] == original
    assert frame["current_author_basis"]["expert_guidance"] == current


@pytest.fixture
def case(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    actions = client.app.state.actions
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: None)
    monkeypatch.setattr(actions.runtime, "cancel", lambda *args: None)
    owner = client.get("/api/auth/me").json()["id"]
    return actions, owner, research["id"]


def user_task(case, text):
    actions, owner, research_id = case
    current = actions.research.get(owner, research_id)
    return actions.tasks.command(
        owner,
        research_id,
        "start",
        StartTask(**op(expected_version=current["version"], question=text)),
    )


def background_turn(case, source=None, delegation=None):
    actions, owner, research_id = case
    resources = actions.tasks.resources()
    with actions.database.session() as session:
        research = actions.research.owned(session, owner, research_id)
        source = session.get(TaskRow, source["id"]) if source else None
        identity = actions._continue(
            session,
            research,
            source,
            owner,
            "Host notice: a saved result is ready.",
            resources=resources,
            delegation=delegation,
            continuation_reason="background_work",
        )
        session.commit()
    return actions.tasks.get(owner, research_id, identity)


@pytest.mark.parametrize("origin", ["user_action", "user_message"])
def test_review_receives_current_original_delegation_after_background_resume(case, origin):
    actions, owner, research_id = case
    service = actions.research
    older = delegations.start_research(
        service,
        owner,
        research_id,
        delegations.StartResearchDelegation(**op(request="Earlier materials-only request.")),
    )["delegations"][0]
    delegations.control(service, owner, research_id, older["id"], Operation(**op()))

    request = "定居流动方式与语法领属区分有关吗？请完成研究和中文报告。"
    source_context = None
    if origin == "user_message":
        task = user_task(case, request)
        assert actions.tasks.write(
            task["id"], task["generation"], "progress", {"text": "Read request"}, status="running"
        )
        source_context = {"task_id": task["id"], "generation": task["generation"]}
    current = delegations.start_research(
        service,
        owner,
        research_id,
        delegations.StartResearchDelegation(
            **op(request="Author summary outside initial review." if source_context else request)
        ),
        task_context=source_context,
    )["delegations"][-1]
    assert current["origin"] == origin
    assert (current["message_event_id"] is not None) == (origin == "user_message")
    source = actions.tasks.get(owner, research_id, current["task_id"])
    resumed = background_turn(case, source, current)
    assert resumed["id"] != source["id"]
    guidance = service.save_requirement(
        owner, research_id, SaveRequirement(**op(text="Distinguish norms from behavior."))
    )["requirements"]

    ctx = Invocation(owner, research_id, resumed["input"], task_id=resumed["id"], task_generation=1)
    reviewer = reviewers.refresh(
        actions.runtime,
        ctx,
        request=ReviewRequest(
            **op(question="Is the analysis sufficient?", rationale="The author favors one result.")
        ),
    )[0]
    child = actions.tasks.get(owner, research_id, reviewer["id"])
    revised = service.save_requirement(
        owner,
        research_id,
        SaveRequirement(
            **op(
                requirement_id=guidance[0]["id"],
                expected_version=guidance[0]["version"],
                text="Keep norms and behavior distinct in the comparisons.",
            )
        ),
    )["requirements"][0]
    frame = bounded_worker_context(
        Invocation(owner, research_id, service.get(owner, research_id)), child
    )
    facts = frame["scientific_facts"]
    assert facts["goal"] == ""
    assert facts["research_intent"] == {
        "source": "research_delegation",
        "delegation_id": current["id"],
        "text": request,
        "origin": origin,
        "deliverable": "research",
        "source_task_id": source["id"],
        "message_event_id": current["message_event_id"],
    }
    assert facts["expert_guidance"][0]["version"] == guidance[0]["version"]
    assert frame["expert_guidance"] == current_requirements([revised])
    assert "Earlier materials-only request." not in str(frame)
    assert "Host notice" not in str(frame)
    assert "The author favors one result." not in str(frame)
    assert child["worker"]["review"]["reasoning"]["consultation"] == "The author favors one result."


def test_review_reads_only_exact_bound_input_without_a_delegation(case):
    actions, owner, research_id = case
    user_task(case, "An unrelated earlier question.")
    text = "  Compare the linguistic distinction with actual observations.\n"
    source = user_task(case, text)
    with actions.database.session() as session:
        event_id = session.get(TaskRow, source["id"]).payload["user_message_event_id"]
    ctx = Invocation(owner, research_id, source["input"], task_id=source["id"])
    expected = {
        "source": "actual_user_message",
        "text": text,
        "source_task_id": source["id"],
        "message_event_id": event_id,
        "generation": source["generation"],
    }
    assert reviewers.snapshot(actions.runtime, ctx)["facts"]["research_intent"] == expected
    resumed = background_turn(case, source)
    host_only = background_turn(case)

    for task, intent in ((resumed, expected), (host_only, None)):
        ctx = Invocation(owner, research_id, task["input"], task_id=task["id"])
        facts = reviewers.snapshot(actions.runtime, ctx)["facts"]
        assert facts["goal"] == ""
        assert facts["research_intent"] == intent
