"""History selections freeze original meaning without restoring scientific state."""

from uuid import uuid4

from grammosaic.app.storage import ResearchRecord
from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.research.activities import ActivitySourceRef, AssociateSources, associate
from grammosaic.research.activity_organization import context_summary
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_old_message_reference_keeps_original_selection_and_starts_in_its_activity(clients):
    a, _, config = clients
    study = create(a)
    rid, root = study["id"], "/api/researches/" + study["id"]
    activity = ok(a.post(root + "/activities", json=op(title="原专业讨论")))
    original_attachment = ok(
        a.post(
            root + "/references/read",
            json={
                "kind": "research_path",
                "node_id": None,
                "edge_id": None,
            },
        )
    )
    service = a.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        task = new_turn(
            session,
            record,
            owner=record.owner_id,
            question="原问题",
            resources={},
            activity_id=activity["id"],
            references=[original_attachment],
        )
        initialize_turn(
            session,
            record,
            task,
            source="user_request",
            message="只关心 fricatives。",
            operation_id=str(uuid4()),
        )
        event = task.payload["user_message_event_id"]
        session.commit()
    reference = {
        "kind": "activity",
        "activity_id": activity["id"],
        "source": {"kind": "message", "id": str(event)},
    }
    frozen = ok(a.post(root + "/references/read", json=reference))
    assert frozen["value"]["original_message"]["data"]["text"] == "只关心 fricatives。"
    assert frozen["value"]["original_references"][0]["request"] == original_attachment["request"]
    assert "value" not in frozen["value"]["original_references"][0]
    assert frozen["value"]["changes_scope"] is False
    from grammosaic.assistant.tools.dispatcher import ResearchTools

    reader = frozen["value"]["original_references"][0]["read"]
    tools = ResearchTools(service, config)
    try:
        original = tools.call(tools.begin("user_a", rid), reader["tool"], reader["arguments"])
        assert original.status == "ok", original
        assert original.data["value"]["source"]["data"]["references"][0] == original_attachment
    finally:
        tools.close()
    ok(a.post(root + "/activities", json=op(id=activity["id"], title="更新后的活动名称")))
    assert frozen["value"]["activity"]["title"] == "原专业讨论"
    after = ok(a.get(root))
    assert after == study
    runtime = a.app.state.assistant
    task = runtime.store.command(
        "user_a",
        rid,
        "start",
        StartTask(
            **op(
                expected_version=study["version"],
                question="为什么要这样解释？",
                references=[reference],
            )
        ),
    )
    assert task["references"][0]["value"]["original_message"]["event_id"] == event
    assert (
        context_summary(service, "user_a", rid, task["id"])["primary_activity_id"] == activity["id"]
    )
    assert ok(a.get(root)) == study


def test_activity_source_ownership_and_ungrouped_original_are_checked(clients):
    a, b, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    service = a.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        task = new_turn(session, record, owner=record.owner_id, question="尚未归组", resources={})
        initialize_turn(
            session,
            record,
            task,
            source="user_request",
            message="原词是什么？",
            operation_id=str(uuid4()),
        )
        event = task.payload["user_message_event_id"]
        session.commit()
    request = {
        "kind": "activity",
        "activity_id": None,
        "source": {"kind": "message", "id": str(event)},
    }
    assert (
        ok(a.post(root + "/references/read", json=request))["value"]["original_message"]["data"][
            "text"
        ]
        == "原词是什么？"
    )
    assert b.post(root + "/references/read", json=request).status_code == 404
    another = create(a)
    assert (
        a.post("/api/researches/" + another["id"] + "/references/read", json=request).status_code
        == 404
    )
    assert (
        a.post(
            root + "/references/read",
            json={**request, "source": {"kind": "message", "id": "missing"}},
        ).status_code
        == 404
    )


def test_reorganization_between_reading_and_send_does_not_move_original_message(clients):
    a, _, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    first = ok(a.post(root + "/activities", json=op(title="原议题")))
    second = ok(a.post(root + "/activities", json=op(title="另项议题")))
    service = a.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        task = new_turn(
            session,
            record,
            owner=record.owner_id,
            question="旧话",
            resources={},
            activity_id=first["id"],
        )
        initialize_turn(
            session,
            record,
            task,
            source="user_request",
            message="这个范围只是备选",
            operation_id=str(uuid4()),
        )
        event = task.payload["user_message_event_id"]
        session.commit()
    associate(
        service,
        "user_a",
        study["id"],
        AssociateSources(
            operation_id=str(uuid4()),
            activity_id=second["id"],
            sources=[ActivitySourceRef(kind="message", id=str(event))],
        ),
    )
    frozen = ok(
        a.post(
            root + "/references/read",
            json={
                "kind": "activity",
                "activity_id": first["id"],
                "source": {"kind": "message", "id": str(event)},
            },
        )
    )
    assert frozen["value"]["original_message"]["data"]["text"] == "这个范围只是备选"
    assert frozen["value"]["activity"]["id"] == first["id"]


def test_plan_discussion_keeps_working_and_numerical_sources_distinct_after_edit(clients):
    from grammosaic.app.storage import RelationshipPlanRow
    from grammosaic.research.activities import read_source

    a, _, _ = clients
    study = create(a)
    rid, root = study["id"], "/api/researches/" + study["id"]
    plan = ok(a.post(root + "/plans", json=op(title="原共同方案")))
    numerical = {
        "id": "saved-numerical-plan",
        "revision": 1,
        "workspace_plan": plan,
        "created_at": "2026-11-10T01:00:00+00:00",
        "specification": {"original": True},
    }
    service = a.app.state.relationships.research
    with service.database.session() as session:
        session.add(
            RelationshipPlanRow(id=numerical["id"], research_id=rid, revision=1, payload=numerical)
        )
        session.commit()
    group = ok(a.post(root + "/activities", json=op(title="共同方法与冻结规格")))
    refs = [dict(kind="plan", id=item["id"]) for item in (plan, numerical)]
    associate(
        service,
        "user_a",
        rid,
        AssociateSources(**op(activity_id=group["id"], sources=refs)),
    )
    attachments = [
        ok(
            a.post(
                root + "/references/read",
                json=dict(kind="activity", activity_id=group["id"], source=ref),
            )
        )
        for ref in refs
    ]
    assert [item["value"]["source_ref"] for item in attachments] == refs
    assert all(item["value"]["changes_scope"] is False for item in attachments)
    with service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        task = new_turn(
            session,
            record,
            owner=record.owner_id,
            question="比较两份确切方案",
            resources={},
            references=attachments,
            activity_id=group["id"],
        )
        initialize_turn(
            session,
            record,
            task,
            source="user_request",
            message="请保留冻结规格的含义。",
            operation_id=str(uuid4()),
        )
        event = task.payload["user_message_event_id"]
        session.commit()
    changed = ok(
        a.patch(
            root + "/plans/" + plan["id"],
            json=op(title="后来的共同方案", expected_version=plan["version"]),
        )
    )
    before_discussion = ok(a.get(root))
    original = read_source(service, "user_a", rid, "message", str(event))
    assert original["data"]["references"] == attachments
    assert all(item["value"]["source_title"] == "原共同方案" for item in attachments)
    assert read_source(service, "user_a", rid, "plan", plan["id"]) == changed
    assert read_source(service, "user_a", rid, "plan", numerical["id"]) == numerical
    discussion = ok(
        a.post(
            root + "/references/read",
            json=dict(
                kind="activity", activity_id=group["id"], source=dict(kind="message", id=str(event))
            ),
        )
    )
    assert [
        item["request"]["source"] for item in discussion["value"]["original_references"]
    ] == refs
    assert discussion["value"]["original_message"]["data"]["text"] == "请保留冻结规格的含义。"
    assert ok(a.get(root)) == before_discussion
