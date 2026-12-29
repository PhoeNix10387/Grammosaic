"""The question owns the purpose, never the data or the producing analysis."""

from uuid import uuid4

from sqlalchemy import select

from grammosaic.storage.workspace import (
    CodeRunRow,
    CommonSampleRow,
    InquiryRevisionRow,
    ResearchRecord,
)
from tests.fixtures.inquiry import ok, save
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_question_specific_links_retain_producer_and_original(clients):
    client, other, _ = clients
    study = ok(client.post("/api/researches", json=op(question="What varies?")))
    root = "/api/researches/" + study["id"]
    database = client.app.state.database
    with database.session() as session:
        for run in ("run-a", "run-b"):
            session.add(
                CodeRunRow(
                    id=run,
                    research_id=study["id"],
                    operation_id=str(uuid4()),
                    payload={
                        "status": "succeeded",
                        "title": "Exploration",
                        "created_at": "2026-12-13T00:00:00Z",
                        "artifacts": [
                            {"name": "members.csv", "media_type": "text/csv", "size": 532},
                            {"name": "tmp/not_public.csv", "media_type": "text/csv", "size": 60},
                        ],
                    },
                )
            )
        session.commit()
    analysis, second = [
        ok(client.post(root + "/analyses", json=op(title="Same", code_run_ids=[run])))
        for run in ("run-a", "run-b")
    ]

    def graph():
        return ok(client.get(root + "/history/work"))["inquiry"]

    empty = graph()
    assert empty["interest"]["text"] == "What varies?"
    assert empty["items"] == []
    original = {"run_id": "run-a", "artifact_name": "members.csv"}
    assert empty["analyses"][0]["tables"] == [original]
    link = {
        "analysis_id": analysis["id"],
        "purpose": "Describe the distribution",
        "table": original,
    }
    q1 = save(client, root, {"kind": "question", "text": "How large?", "uses": [link]})
    q2 = save(
        client,
        root,
        {
            "kind": "question",
            "text": "Does this hold within groups?",
            "related_ids": [q1["id"]],
            "uses": [
                {**link, "purpose": "Identify comparable groups"},
                {"analysis_id": second["id"], "purpose": "Check exclusions"},
            ],
        },
    )
    assert q1["origin"]["actor"] == "user"
    assert graph()["items"] == [q1, q2]
    assert ok(client.get(root + "/history/work"))["activities"] == []
    assert ok(client.get(root))["version"] == study["version"]
    for invalid in (
        {"run_id": "run-b", "artifact_name": "members.csv"},
        {**original, "artifact_name": "absent.csv"},
        {**original, "artifact_name": "tmp/not_public.csv"},
    ):
        assert (
            client.post(
                root + "/inquiry",
                json=op(content={**q1["content"], "uses": [{**link, "table": invalid}]}),
            ).status_code
            == 400
        )
    ok(client.patch(root + "/analyses/" + analysis["id"], json=op(title="New label")))
    revised = save(client, root, {**q1["content"], "text": "How different?"}, q1)
    assert graph()["items"] == [revised, q2]
    assert graph()["items"][1]["content"]["uses"][0]["table"] == original
    assert {a["id"]: a["title"] for a in graph()["analyses"]}[analysis["id"]] == "New label"
    updated = save(client, root, {**revised["content"], "uses": []}, revised)
    assert graph()["items"] == [updated, q2]
    history = root + "/inquiry/" + q1["id"] + "/versions"
    assert ok(client.get(history)) == [updated, revised, q1]
    assert other.get(history).status_code == 404
    assert ok(client.get(root + "/analyses/" + analysis["id"])) == {
        **analysis,
        "title": "New label",
    }
    assert (
        client.post(
            root + "/inquiry",
            json=op(subject_id=q1["id"], expected_version=1, content=q1["content"]),
        ).status_code
        == 409
    )
    assert graph()["items"] == [updated, q2]
    with database.session() as session:
        assert session.get(CodeRunRow, "run-a").payload["artifacts"][0]["size"] == 532


def test_distinct_concepts_scoped_measurement_versions_and_replay(clients):
    client, _, _ = clients
    study = create(client)
    root = "/api/researches/" + study["id"]
    other = "/api/researches/" + create(client)["id"]
    ref = {"id": "X", "digest": "a" * 64}
    another = {**ref, "digest": "b" * 64}
    database = client.app.state.database
    with database.session() as session:
        session.add(
            CommonSampleRow(
                research_id=study["id"],
                ref="sample",
                members=b"not for a directory",
                basis={
                    "columns": {
                        str(i): {"definition": r, "name": "A"} for i, r in enumerate((ref, another))
                    }
                },
            )
        )
        session.commit()
    meaning = {"kind": "concept", "name": "Contact", "definition": "Shared vocabulary"}
    first = save(client, root, meaning)
    assert first["content"]["readings"] == []
    reading = {
        "measurement": ref,
        "rationale": "Borrowing can leave traces",
        "scope": "Lexical contact",
        "limitation": "Not proof of contact intensity",
    }
    body = op(content={**meaning, "definition": "Interaction", "readings": [reading]})
    second = ok(client.post(root + "/inquiry", json=body))
    assert ok(client.post(root + "/inquiry", json=body)) == second
    assert first["id"] != second["id"]
    assert client.post(other + "/inquiry", json=op(content=body["content"])).status_code == 400
    with_both = save(
        client,
        root,
        {
            **meaning,
            "readings": [
                {**reading, "scope": "Vocabulary only"},
                {**reading, "measurement": another},
            ],
        },
        first,
    )
    question = {
        "kind": "question",
        "text": "What explains this pattern?",
        "concept_ids": [first["id"], second["id"]],
    }
    q = save(client, root, question)
    assert not q["content"]["uses"]
    assert client.post(other + "/inquiry", json=op(content=question)).status_code == 400
    assert (
        client.post(
            root + "/inquiry", json=op(content={**question, "concept_ids": [q["id"]]})
        ).status_code
        == 400
    )
    assert (
        client.post(
            root + "/inquiry", json=op(subject_id=q["id"], expected_version=1, content=meaning)
        ).status_code
        == 400
    )
    assert (
        client.post(root + "/inquiry", json=op(content={**meaning, "name": "   "})).status_code
        == 422
    )
    with database.session() as session:
        from grammosaic.research.inquiry import current_items, measurement_options

        assert [i.model_dump(mode="json") for i in current_items(session, study["id"])] == [
            with_both,
            second,
            q,
        ]
        assert [
            o.measurement.model_dump()
            for o in measurement_options(session, session.get(ResearchRecord, study["id"]))
        ] == [ref, another]
        assert len(session.scalars(select(InquiryRevisionRow)).all()) == 4


def test_saved_shelf_definition_is_available_before_any_sample(clients, monkeypatch):
    from grammosaic.data.measurements.store import content_reference
    from tests.fixtures.measurements import definition, install_definitions

    client, _, _ = clients
    study = create(client)
    service = client.app.state.actions.research
    root = "/api/researches/" + study["id"]
    identity = "grambank:synthetic"
    measure = definition(identity)
    install_definitions(service, monkeypatch, {identity: measure})
    original = ok(
        client.post(root + "/bag", json={"variables": [{"id": identity, "sha256": "synthetic"}]})
    )
    options = ok(client.get(root + "/history/work"))["inquiry"]["measurements"]
    assert [o["measurement"] for o in options] == [content_reference(measure).model_dump()]
    assert options[0]["name"] == original["materials"][0]["name"]
    concept = save(
        client,
        root,
        {
            "kind": "concept",
            "name": "Distinction",
            "definition": "Theoretical distinction",
            "readings": [
                {
                    "measurement": options[0]["measurement"],
                    "rationale": "Records a form",
                    "scope": "Attestation",
                }
            ],
        },
    )
    assert ok(client.get(root))["materials"] == original["materials"]
    assert ok(client.get(root + "/history/work"))["inquiry"]["items"] == [concept]


def test_options_only_include_selected_and_frozen_definitions(clients, monkeypatch):
    from grammosaic.data.measurements.models import ContentReference
    from grammosaic.research.inquiry import measurement_options
    from grammosaic.research.material_versions import store_for
    from tests.fixtures.measurements import adopt_materials, definition

    client, _, _ = clients
    rid = create(client)["id"]
    measure = "grambank:synthetic"
    material, = adopt_materials(
        client, "/api/researches/" + rid, monkeypatch, [{"id": measure, "sha256": "synthetic"}]
    )
    with client.app.state.database.session() as session:
        record = session.get(ResearchRecord, rid)
        store = store_for(session)
        first = store.adoption_content(rid, ContentReference(**material["adoption"]))
        second = store.save_definition(definition(measure, name="Updated definition"))
        changed = store.adopt(
            first.model_copy(update={"measurement": second, "interpretations": []})
        )

        def readings():
            return [item.measurement for item in measurement_options(session, record)]

        # A saved variant alone does not change the selected meaning.
        assert readings() == [first.measurement]
        record.payload = {
            **record.payload, "materials": [{**material, "adoption": changed.model_dump()}],
        }
        assert readings() == [second]
        session.add(CommonSampleRow(
            research_id=rid, ref="evidence", members=b"not read by the directory",
            basis={"columns": [{"definition": first.measurement.model_dump(), "name": "Original"}]},
        ))
        session.flush()
        assert readings() == [second, first.measurement]


def test_blank_desk_uses_first_live_user_request_without_opening_a_scientific_question(clients):
    from grammosaic.assistant.tasks.session import initialize_turn, new_turn
    from grammosaic.research.inquiry import overview

    client, _, _ = clients
    study = ok(client.post("/api/researches", json=op()))
    owner = client.get("/api/auth/me").json()["id"]
    with client.app.state.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        assert overview(session, record).interest is None
        first = new_turn(session, record, owner=owner, question="请读上传的这一章。", resources={})
        initialize_turn(session, record, first, source="user_request", message=first.payload["question"],
                        operation_id=str(uuid4()))
        session.flush()
        view = overview(session, record)
        assert not (view.findings or view.items or view.analyses or view.reports)
        assert view.interest.message_event_id == first.payload["user_message_event_id"]
        first.payload = {**first.payload, "withdrawn": True}
        session.flush()
        assert overview(session, record).interest is None


def test_initial_message_and_object_versions_are_distinct_from_live_goal(clients):
    from grammosaic.research.inquiry import initial_interest
    from grammosaic.storage.workspace import EventRow, TaskRow

    client, _, _ = clients
    study = ok(client.post("/api/researches", json=op(question="First interest")))
    with client.app.state.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        record.payload = {**record.payload, "question": "Current focus"}
        task = TaskRow(
            id="initial",
            research_id=record.id,
            generation=1,
            kind="assistant",
            status="succeeded",
            version=1,
            payload={},
        )
        session.add(task)
        session.flush()
        assert initial_interest(session, record.id).text == "First interest"
        for text in ("First wording", "Edited initial question"):
            event = EventRow(
                task_id=task.id,
                generation=1,
                payload={
                    "kind": "message",
                    "data": {"source": "initial_question", "text": text, "role": "user"},
                },
            )
            session.add(event)
            session.flush()
            task.payload = {"user_message_event_id": event.id}
            session.flush()
        interest = initial_interest(session, record.id)
        assert interest.text == "Edited initial question" and interest.message_event_id == event.id
