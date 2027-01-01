"""A second window can rewrite the study while the first locates an original."""

from grammosaic.research import judgment_decisions
from grammosaic.storage.workspace import EventRow, ResearchRecord, TaskRow
from tests.fixtures.inquiry import answers, ok, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def test_recheck_originals_after_preflight(saved_csv, monkeypatch):
    client, service, _, study, run, _ = saved_csv
    root = "/api/researches/" + study
    question = save(client, root, dict(kind="question", text="两处记载是否独立？"))["id"]
    seed(service, study, "claim", [])
    with service.database.session() as session:
        session.add(TaskRow(
            id="reply", research_id=study, kind="discussion", status="succeeded",
            version=1, generation=1, payload={"result": {"text": "两处记载"}},
        ))
        session.flush()
        event = EventRow(
            task_id="reply", generation=1, payload={"kind": "message", "data": {"text": "出处"}},
        )
        session.add(event)
        session.flush()
        message_id = event.id
        session.commit()

    original = judgment_decisions.read_original

    def submit(source, intervene):
        def interleave(*args):
            result = original(*args)
            with service.database.session() as session:
                intervene(session)
                session.commit()
            return result

        monkeypatch.setattr(judgment_decisions, "read_original", interleave)
        return client.post(root + "/judgments", json=op(
            decision=dict(
                kind="apply", question_id=question, record_id="claim",
                evidence_roles=[dict(source=source, role="support", reason="同一条目")],
            ),
            reason="核对出处",
        ))

    def remove_message(session):
        session.get(EventRow, message_id).payload = {"kind": "withdrawn"}

    def remove_answer(session):
        task = session.get(TaskRow, "reply")
        task.payload = {**task.payload, "withdrawn": True}

    def revise(session, reason):
        study_row = session.get(ResearchRecord, study)
        study_row.version += 1
        service.revision(session, study_row, reason)

    assert submit(dict(kind="message", id=str(message_id)), remove_message).status_code == 404
    assert submit(dict(kind="task", id="reply"), remove_answer).status_code == 409
    table = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0])
    assert submit(table, lambda s: revise(s, "replace_user_message")).status_code == 409
    assert not answers(client, root, question)
    ok(submit(table, lambda s: revise(s, "rename")))
    assert answers(client, root, question)["claim"]["status"] == "current"
