import pytest

from grammosaic.app.research.user_messages import research_user_inputs_since
from grammosaic.assistant.tasks.branches import branch_question, visible_task_ids
from grammosaic.assistant.tasks.session import HistoryRead, read_history, recent_history
from grammosaic.assistant.tasks.store import StartTask, TaskCommand
from grammosaic.errors import ConflictError, NotFoundError
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_edits_keep_each_timeline_and_its_history_on_retry(clients):
    a, _, _ = clients
    study = create(a)
    store = a.app.state.assistant.store
    rid = study["id"]

    def start(question, **kwargs):
        req = StartTask(**op(expected_version=study["version"], question=question, **kwargs))
        result = store.command("user_a", rid, "start", req)
        assert store.command("user_a", rid, "start", req)["id"] == result["id"]
        return result

    def messages(task):
        page = read_history(
            store.service,
            "user_a",
            rid,
            HistoryRead(include_later=True),
            current_task_id=task["id"],
        )
        return [e["text"] for e in page["items"] if e["kind"] == "message"]

    first = start("first", origin="initial_question")
    original = start("original", parent_id=first["id"])
    suffix = start("old suffix", parent_id=original["id"])
    edited = start("edited", edit_of_task_id=original["id"])
    followup = start("new suffix", parent_id=edited["id"])
    nested = start("nested", edit_of_task_id=followup["id"])
    assert edited["parent_id"] == first["id"]
    assert edited["branch_id"] == edited["id"] == followup["branch_id"]
    assert nested["parent_id"] == edited["id"]
    assert messages(suffix) == ["first", "original", "old suffix"]
    assert messages(followup) == ["first", "edited", "new suffix"]
    assert messages(nested) == ["first", "edited", "nested"]
    recent = recent_history(store.service, "user_a", rid, nested["id"])
    assert [e["text"] for e in recent if e["kind"] == "message"] == ["first", "edited"]
    with pytest.raises((NotFoundError, ConflictError)):
        start("misdirected", branch_id=edited["branch_id"], parent_id=suffix["id"])
    overwrite_first = start(
        "different initial question", branch_id=nested["id"], edit_of_task_id=first["id"]
    )
    assert overwrite_first["parent_id"] is None
    assert messages(overwrite_first) == ["different initial question"]
    with store.database.session() as session:
        assert branch_question(session, rid, overwrite_first["id"]) == "different initial question"
        assert branch_question(session, rid, original["id"]) is None
        assert [
            m["text"]
            for m in research_user_inputs_since(
                session,
                rid,
                0,
                current_task_id=followup["id"],
            )
        ] == ["edited", "new suffix"]
        from grammosaic.assistant.tasks.session import new_turn

        research = store.service.owned(session, "user_a", rid)
        background = new_turn(
            session,
            research,
            owner="user_a",
            question="Delivery",
            resources={},
            parent_id=followup["id"],
            origin="host_continuation",
        )
        assert background.payload["branch_id"] == edited["id"]
        assert background.id in visible_task_ids(session, rid, edited["id"])
        assert background.id not in visible_task_ids(session, rid, original["id"])
    presented = {row["id"]: row for row in store.list("user_a", rid)}
    assert presented[edited["id"]]["edit_of_task_id"] == original["id"]
    assert presented[first["id"]]["branch_id"] is None


def test_editing_a_clarification_retains_only_earlier_generations(clients):
    from grammosaic.assistant.tools.dispatcher import ResearchTools

    a, _, config = clients
    study = create(a)
    store = a.app.state.assistant.store
    rid = study["id"]

    def start(question, **kwargs):
        return store.command(
            "user_a",
            rid,
            "start",
            StartTask(
                **op(
                    expected_version=study["version"],
                    question=question,
                    **kwargs,
                )
            ),
        )

    first = start("request")
    with store.database.session() as session:
        row = store.owned(session, "user_a", rid, first["id"])
        row.status = "waiting_for_input"
        store.event(session, row, "result", {"question": "clarification needed"})
        session.commit()
    other = start("intervening discussion")
    with store.database.session() as session:
        # Previously stored tasks have no materialized first message event ID.
        row = store.owned(session, "user_a", rid, other["id"])
        row.payload = {k: v for k, v in row.payload.items() if k != "first_message_event_id"}
        session.commit()
    store.command(
        "user_a",
        rid,
        "reply",
        TaskCommand(
            **op(
                expected_version=first["version"],
                reply="obsolete clarification",
            )
        ),
        first["id"],
    )
    event = [
        e
        for e in store.events("user_a", rid, first["id"])
        if e["kind"] == "message" and e["generation"] == 2
    ][0]
    with pytest.raises(ConflictError):
        start("ambiguous", edit_of_task_id=first["id"])
    edited = start(
        "corrected clarification", edit_of_task_id=first["id"], edit_of_event_id=event["id"]
    )
    assert edited["edit_of_generation"] == 2
    assert edited["parent_id"] == other["id"]
    summaries = {row["id"]: row for row in store.list("user_a", rid)}
    assert summaries[other["id"]]["first_message_event_id"] == other["first_message_event_id"]
    assert store.get("user_a", rid, other["id"])["first_message_event_id"] == other["first_message_event_id"]
    with store.database.session() as session:
        row = store.owned(session, "user_a", rid, other["id"])
        row.status = "succeeded"
        late = {"next_steps": [{"title": "later suggestion", "reason": "old reason", "message": "old step"}]}
        row.payload = {**row.payload, "result": late}
        store.event(session, row, "result", late)
        session.commit()
    with pytest.raises(ConflictError):
        start("continue a later suggestion", branch_id=edited["id"], parent_id=other["id"], recommendation_index=0)
    history = read_history(
        store.service, "user_a", rid, HistoryRead(include_later=True), current_task_id=edited["id"]
    )
    assert [e["text"] for e in history["items"] if e["kind"] == "message"] == [
        "request",
        "intervening discussion",
        "corrected clarification",
    ]
    assert [e["reply"]["question"] for e in history["items"] if e["kind"] == "result"] == [
        "clarification needed",
    ]
    tools = ResearchTools(store.service, config)
    ctx = tools.begin("user_a", rid)
    ctx.task_id = edited["id"]
    for args in ({}, {"task_id": first["id"]}):
        result = tools.call(ctx, "research.history", {**args, "include_later": True})
        assert result.status == "ok"
        listed = [item.get("text") for item in result.data["value"]["items"]]
        assert "request" in listed and "clarification needed" in listed
        assert "obsolete clarification" not in listed
    reedited = start("twice edited", edit_of_task_id=edited["id"])
    kept = read_history(
        store.service, "user_a", rid, HistoryRead(include_later=True), current_task_id=reedited["id"]
    )
    assert [e["text"] for e in kept["items"] if e["kind"] == "message"] == [
        "request", "intervening discussion", "twice edited",
    ]
