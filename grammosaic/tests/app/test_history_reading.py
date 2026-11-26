"""Unified history locates original words without native receipts or invented work."""

import json
from uuid import uuid4

from sqlalchemy import event as sql_event

from grammosaic.app.storage import EventRow, MemoryRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_normal_history_excludes_internal_worker_replies_and_operation_records(clients):
    a, _, _ = clients
    study = create(a)
    database = a.app.state.relationships.research.database
    with database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        internal = new_turn(
            session,
            record,
            owner=record.owner_id,
            question="Internal review",
            resources={},
            origin="host_continuation",
            extra={"worker": {"purpose": "research"}},
        )
        session.add(
            EventRow(
                task_id=internal.id,
                generation=1,
                payload={
                    "kind": "result",
                    "at": "2026-11-17T01:00:00Z",
                    "data": {"text": "internal-review-only"},
                },
            )
        )
        session.add(
            MemoryRow(
                id="operation:read-only-preview",
                research_id=study["id"],
                revision=1,
                payload={
                    "record_type": "reason",
                    "title": "Operation saved",
                    "summary": "scientific-scope-original",
                    "status": "active",
                    "created_at": "2026-11-17T01:00:01Z",
                },
            )
        )
        session.commit()
    root = "/api/researches/" + study["id"]
    normal = ok(a.get(root + "/history"))
    assert not normal["sources"]
    assert not ok(a.get(root + "/history", params={"query": "internal-review-only"}))["sources"]
    result = ok(a.get(root + "/history", params={"query": "scientific-scope-original"}))
    assert result["sources"][0]["excerpt"] == "scientific-scope-original"
    assert result["sources"][0]["details"]["record_type"] == "reason"


def seed(client, research_id, *, activity_id=None):
    database = client.app.state.relationships.research.database
    with database.session() as session:
        record = session.get(ResearchRecord, research_id)
        task = new_turn(
            session,
            record,
            owner=record.owner_id,
            question="已压缩问题不含原意见",
            resources={},
            activity_id=activity_id,
        )
        initialize_turn(
            session,
            record,
            task,
            source="user_request",
            message="请检查 fricatives 的原编码。\n\n先保留全范围材料用于准备。",
            operation_id=uuid4().hex,
        )
        identity = task.id
        user_id = task.payload["user_message_event_id"]
        original = session.get(EventRow, user_id)
        original.payload = {
            **original.payload,
            "at": "2026-11-17T01:00:00+00:00",
            "data": {
                **original.payload["data"],
                "references": [{"request": {"kind": "material", "material_id": "old-material"}}],
            },
        }
        stage = EventRow(
            task_id=identity,
            generation=1,
            payload={
                "kind": "model_completed",
                "at": "2026-11-17T01:01:00+00:00",
                "data": {
                    "response": {
                        "output": [
                            {"type": "reasoning", "encrypted_content": "private-reasoning" * 1000},
                            {
                                "type": "message",
                                "role": "assistant",
                                "content": [
                                    {"type": "output_text", "text": "将核对 Algic 语系基线。"}
                                ],
                            },
                            {"type": "function_call", "arguments": "large-call" * 1000},
                        ]
                    }
                },
            },
        )
        session.add(stage)
        for kind, text, source, at in [
            ("reply", "尚未重新拟合；这是解释修订。", None, "2026-11-17T01:02:00Z"),
            ("result", "最终精简交付", None, "2026-11-17T01:03:00Z"),
            ("message", "host-only-marker", "host_continuation", "2026-11-17T01:04:00Z"),
        ]:
            session.add(
                EventRow(
                    task_id=identity,
                    generation=1,
                    payload={"kind": kind, "at": at, "data": {"text": text, "source": source}},
                )
            )
        session.add(
            MemoryRow(
                id="saved-judgment",
                research_id=research_id,
                revision=1,
                payload={
                    "title": "测量定义",
                    "summary": "只保留已核对的科学判断。",
                    "text": "独立保存的判断关键词 phonology。",
                    "status": "active",
                    "source_task": identity,
                    "created_at": "2026-11-17T01:05:00Z",
                    "content": "large-record-body" * 1000,
                },
            )
        )
        session.flush()
        stage_id = stage.id
        session.commit()
    return identity, user_id, stage_id


def test_all_original_words_stage_messages_records_and_safe_source_read(clients):
    a, b, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    group = ok(a.post(root + "/activities", json=op(title="测量核查", question="编码是否合适")))
    task, user_id, stage_id = seed(a, study["id"], activity_id=group["id"])
    statements = []
    engine = a.app.state.relationships.research.database.engine

    def capture(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    sql_event.listen(engine, "before_cursor_execute", capture)
    try:
        page = ok(a.get(root + "/history"))
        for query, expected in [
            ("fricatives", str(user_id)),
            ("Algic", str(stage_id)),
            ("解释修订", None),
            ("phonology", "saved-judgment"),
        ]:
            result = ok(a.get(root + "/history", params={"query": query}))
            assert result["total"] == 1
            assert query in result["sources"][0]["excerpt"]
            if expected:
                assert result["sources"][0]["ref"]["id"] == expected
    finally:
        sql_event.remove(engine, "before_cursor_execute", capture)
    assert not any("workspace_task_events.payload \n" in statement for statement in statements)
    assert page["total"] == 5 and page["ungrouped_count"] == 0
    assert all(item["task_id"] == task for item in page["sources"])
    assert all(item["primary_activity_id"] == group["id"] for item in page["sources"])
    assert all(
        marker not in json.dumps(page)
        for marker in ("private-reasoning", "large-call", "large-record-body", "host-only-marker")
    )
    stage = next(item for item in page["sources"] if item["ref"]["id"] == str(stage_id))
    original = ok(a.get(stage["read"]))
    assert original["data"]["text"] == "将核对 Algic 语系基线。"
    assert "response" not in original["data"]
    assert b.get(stage["read"]).status_code == 404
    user = next(item for item in page["sources"] if item["ref"]["id"] == str(user_id))
    original_user = ok(a.get(user["read"]))
    assert original_user["data"]["references"][0]["request"]["material_id"] == "old-material"
    # Later task generations and different attachments cannot rewrite the old event.
    with a.app.state.relationships.research.database.session() as session:
        row = session.get(TaskRow, task)
        row.generation = 2
        row.payload = {**row.payload, "references": [{"new": "current-selection"}]}
        session.commit()
    assert ok(a.get(user["read"])) == original_user
    assert ok(a.get(root)) == study


def test_time_pagination_activity_queries_and_study_ownership(clients):
    a, b, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    group = ok(a.post(root + "/activities", json=op(title="原编码", question="追踪原始定义")))
    _, user_id, stage_id = seed(a, study["id"], activity_id=group["id"])
    first = ok(a.get(root + "/history", params={"limit": 1}))
    second = ok(a.get(root + "/history", params={"limit": 1, "offset": first["next_offset"]}))
    assert first["sources"][0]["ref"]["id"] == str(user_id)
    assert second["sources"][0]["ref"]["id"] == str(stage_id)
    bounded = ok(
        a.get(
            root + "/history",
            params={"after": "2026-11-17T01:00:00Z", "before": "2026-11-17T01:02:00Z"},
        )
    )
    assert bounded["total"] == 1 and bounded["sources"][0]["ref"]["id"] == str(stage_id)
    title_match = ok(a.get(root + "/history", params={"query": "追踪原始定义"}))
    assert title_match["total"] == 0
    assert any("追踪原始定义" in activity["question"] for activity in title_match["activities"])
    assert ok(a.get(root + "/history", params={"activity_id": group["id"]}))["total"] == 5
    assert a.get(root + "/history", params={"after": "bad-date"}).status_code == 400
    assert a.get(root + "/history", params={"limit": 0}).status_code == 400
    assert b.get(root + "/history").status_code == 404
    other = create(a)
    other_root = "/api/researches/" + other["id"]
    assert a.get(other_root + f"/history/messages/{user_id}").status_code == 404
    assert a.get(root + "/history", params={"activity_id": "foreign"}).status_code == 404


def test_graph_work_opens_each_saved_figure_from_its_own_activity(clients):
    from grammosaic.app.storage import CodeRunRow

    a, other, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    activity = ok(a.post(root + "/activities", json=op(title="样本比较")))
    task, _, _ = seed(a, study["id"], activity_id=activity["id"])
    with a.app.state.relationships.research.database.session() as session:
        session.add(
            CodeRunRow(
                id="figures",
                research_id=study["id"],
                operation_id=uuid4().hex,
                payload={
                    "status": "succeeded",
                    "task_context": {"task_id": task},
                    "title": "internal operation",
                    "artifacts": [
                        {"name": "observed.csv"},
                        {"name": "one.view.json", "view": {"title": "样本分布"}},
                        {"name": "two.view.json", "view": {"title": "组间差异"}},
                    ],
                },
            )
        )
        session.commit()
    catalog = ok(a.get(root + "/history/work"))
    assert [
        (item["title"], item["target"]["artifact_name"], item["activity_ids"])
        for item in catalog["items"]
    ] == [
        ("样本分布", "one.view.json", [activity["id"]]),
        ("组间差异", "two.view.json", [activity["id"]]),
    ]
    assert other.get(root + "/history/work").status_code in (403, 404)
