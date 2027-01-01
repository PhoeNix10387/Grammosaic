"""A committed answer survives losing the response and the pending queue entry."""

import pytest

from grammosaic.assistant.tasks.store import TaskCommand
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import context, post, start, task
from tests.fixtures.assistant.native import current_frame, response, user_text
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.mark.parametrize("outcome", ["select", "free_text"])
def test_choice_survives_restart_before_dispatch(action_lab, outcome):
    lab = action_lab
    store, rid = lab.runtime.store, lab.research["id"]
    source = start(lab, "Ask which category to read.")
    question = post(lab, "/questions", op(
        context=context(source).model_dump(), question="Which category?",
        options=[dict(id="one", label="Only G1", action="read", reason="Align the sample",
                      consequence="Read G1 only", gaps=["Membership remains uncertain"])],
    ))
    assert store.write(
        source["id"], source["generation"], "result", {}, status="waiting_for_input"
    )
    answer = {"option_id": "one"} if outcome == "select" else {"text": "Only G2"}
    command = op(question_id=question["id"], outcome=outcome, **answer)
    receipt = post(lab, "/choices", command)
    child = receipt["continuation_task_id"]
    assert lab.submitted.pop()["id"] == child

    ready = store.recover()
    assert post(lab, "/choices", command) == receipt
    assert not lab.submitted and not lab.actions.pending_questions(lab.owner, rid)
    row = task(lab, child)
    if outcome == "select":
        # A structured choice has no new verbatim request to resend automatically.
        assert not ready and row["status"] == "interrupted"
        row = store.command(
            lab.owner, rid, "continue", TaskCommand(**op(expected_version=row["version"])), child
        )
    else:
        assert ready == [(lab.owner, rid, child)]

    calls = []

    class Client:
        client = None

        async def respond(self, **request):
            calls.append(request["input"])
            return response({"step": {"kind": "answer", "text": "Understood."}}), {}

        async def close(self):
            pass

    lab.runtime.client_factory = Client
    lab.runtime._execute(lab.owner, rid, row)
    assert task(lab, child)["status"] == "succeeded"
    assert store.recover() == []
    [call] = calls
    if outcome == "select":
        assert "Only G1" in user_text(call)
    else:
        request = current_frame(call)["delegated_request"]
        assert request["task_id"] == child and request["text"] == answer["text"]
    events = store.events(lab.owner, rid, child)
    assert sum(e["kind"] == "result" for e in events) == 1
    assert sum(e["kind"] == "message" and e["data"]["source"] == "user_request"
               for e in events) == int(outcome == "free_text")
