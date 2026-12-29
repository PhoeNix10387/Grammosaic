"""Unified history locates original words without native receipts or invented work."""

import json
from uuid import uuid4

from sqlalchemy import event as sql_event

from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.storage.workspace import EventRow, MemoryRow, ReportRow, ResearchRecord, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_history_excerpt_preserves_decimal_comparisons_and_filenames():
    from grammosaic.research.history_reading import _excerpt

    sentence = "第一组 11/12（91.7%），第二组 3/10（30.0%）。"
    text = sentence + "See groups.csv for counts. Results follow."
    assert _excerpt(text, "") == sentence
    assert _excerpt(text, "30.0%") == sentence
    assert _excerpt(text, "groups.csv") == "See groups.csv for counts."

    text = "点选 26.7 个百分点。抽样频率是 0.005%。See round_languages.csv. Next result."
    assert _excerpt(text, "") == "点选 26.7 个百分点。"
    assert _excerpt(text, "0.005") == "抽样频率是 0.005%。"
    assert _excerpt(text, "round_languages.csv") == "See round_languages.csv."
    assert _excerpt(text, "next") == "Next result."


def test_normal_history_excludes_internal_worker_replies_and_operation_records(clients):
    a, _, _ = clients
    study = create(a)
    database = a.app.state.research.database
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
                    "id": "operation:read-only-preview",
                    "kind": "decision",
                    "text": "scientific-scope-original",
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
    assert not ok(a.get(root + "/history/turns", params={"query": "internal-review-only"}))["turns"]
    assert not ok(a.get(root + "/history", params={"query": "internal-review-only"}))["sources"]
    result = ok(a.get(root + "/history", params={"query": "scientific-scope-original"}))
    assert result["sources"][0]["excerpt"] == "scientific-scope-original"
    assert result["sources"][0]["details"]["record_type"] == "reason"


def seed(client, research_id, *, activity_id=None):
    database = client.app.state.research.database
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
                    "id": "saved-judgment", "kind": "evidence",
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
    engine = a.app.state.research.database.engine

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
    with a.app.state.research.database.session() as session:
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
    from grammosaic.storage.workspace import CodeRunRow

    a, other, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    activity = ok(a.post(root + "/activities", json=op(title="样本比较")))
    task, _, _ = seed(a, study["id"], activity_id=activity["id"])
    with a.app.state.research.database.session() as session:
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
    assert [item["artifact_category"] for item in catalog["items"]] == ["figure", "figure"]
    assert other.get(root + "/history/work").status_code in (403, 404)


def test_work_catalog_distinguishes_run_and_cited_table_even_with_no_analysis(clients):
    from grammosaic.storage.workspace import CodeRunRow

    client, _, _ = clients
    rid = create(client)["id"]
    table = {"kind": "code", "id": "counts", "artifact_name": "members.csv"}
    with client.app.state.database.session() as session:
        session.add(CodeRunRow(
            id="counts", research_id=rid, operation_id=uuid4().hex,
            payload={
                "status": "succeeded", "title": "记录核查",
                "artifacts": [{"name": "members.csv", "media_type": "text/csv", "size": 234}],
            },
        ))
        session.add(MemoryRow(
            id="check", research_id=rid, revision=1,
            payload={
                "id": "check", "record_type": "finding", "kind": "evidence", "status": "active",
                "title": "检查共同样本", "text": "同一组对象", "targets": [table],
            },
        ))
        session.commit()
    catalog = ok(client.get(f"/api/researches/{rid}/history/work"))
    assert {(item["artifact_category"], item["target"].get("artifact_name"))
            for item in catalog["items"]} == {("work", None), ("table", "members.csv")}
    # A file mentioned by the record is discoverable, but is not a citation.
    assert catalog["research_path"]["findings"][0]["evidence"] == []


def test_history_tracks_each_execution_and_keeps_originals_on_analysis_edits(clients):
    from tests.fixtures.analysis_runs import executed
    from tests.fixtures.workspace import op

    a, _, _ = clients
    root = "/api/researches/" + create(a)["id"]
    target = root + "/history/work"
    assert not ok(a.get(target))["runs"]
    analysis, earlier = executed(a, root)
    analysis, newer = executed(a, root, "重新计算", analysis=analysis, status="running")
    another, failed = executed(a, root, "另一次分析", status="failed")
    progress = {s["id"]: s for s in ok(a.get(target))["runs"]}
    assert set(progress) == {earlier["id"], newer["id"], failed["id"]}
    for item, owner in [(earlier, analysis), (newer, analysis), (failed, another)]:
        row = progress[item["id"]]
        assert row["analysis_id"] == owner["id"]
        assert (row["status"], row["title"]) == (item["status"], item["title"])
        assert row["target"]["kind"] == "code" and row["target"]["id"] == item["id"]
    ok(a.patch(root + "/analyses/" + analysis["id"], json=op(title="新标题")))
    assert progress == {s["id"]: s for s in ok(a.get(target))["runs"]}


def test_direct_literature_answer_lists_only_its_delivered_locations_without_a_run(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    root = "/api/researches/" + rid + "/history/work"
    task_id, _, _ = seed(client, rid)
    link = dict(kind="passage", id="result:chapter", pointer="/data/items/0")

    def reading(i):
        return dict(kind="evidence", id=link["id"], location=dict(link, pointer=f"/data/items/{i}"))

    with client.app.state.database.session() as session:
        task = session.get(TaskRow, task_id)
        task.status = "succeeded"
        task.payload = {**task.payload, "result": {
            "text": "[定义](A) [实例](B) [同一原件](C) `[没有引用](D)`",
            "inline_links": {"A": reading(0), "B": reading(1), "C": reading(0), "D": reading(2)},
            "sources": [{"result_ref": link["id"], "chapter": {"title": "语法性"}}],
        }}
        session.commit()
    catalog = ok(client.get(root))
    assert not catalog["runs"]
    citations = [i for i in catalog["items"] if i["target"]["kind"] == "evidence"]
    assert [i["title"] for i in citations] == ["语法性　定义", "语法性　实例"]
    assert [i["target"]["location"]["pointer"] for i in citations] == [
        "/data/items/0", "/data/items/1",
    ]
    with client.app.state.database.session() as session:
        task = session.get(TaskRow, task_id)
        task.payload = {**task.payload, "withdrawn_from_generation": task.generation}
        session.commit()
    assert not any(i["target"]["kind"] == "evidence" for i in ok(client.get(root))["items"])


def test_history_retains_distinct_delivered_readings_of_one_visualization(clients):
    from grammosaic.research.path import PathTarget
    from grammosaic.storage.workspace import VisualizationRow
    from tests.fixtures.analysis_runs import executed

    a, _, _ = clients
    study = create(a)
    rid = study["id"]
    root = "/api/researches/" + rid
    activity = ok(a.post(root + "/activities", json=op(title="样本覆盖")))
    task_id, _, _ = seed(a, rid, activity_id=activity["id"])
    with a.app.state.database.session() as session:
        task = session.get(TaskRow, task_id)
        readings = [
            {"label": label, "target": {"kind": "visualization", "id": "sample",
             "visualization_reading": {"kind": "visualization", "visualization_id": "sample",
                                      "reading": mode, "object_keys": ["original-language"]}}}
            for mode, label in [("map", "地图"), ("phylogeny", "谱系")]
        ]
        task.payload = {**task.payload, "visualization_delivery": {
            "generation": task.generation, "items": readings,
        }}
        session.add(VisualizationRow(id="sample", research_id=rid, operation_id=uuid4().hex,
                                     payload={"title": "共同样本"}))
        session.commit()
    items = ok(a.get(root + "/history/work"))["items"]
    assert [(item["title"], item["target"]["visualization_reading"]["reading"]) for item in items] == [
        ("地图", "map"), ("谱系", "phylogeny")]
    assert all(item["activity_ids"] == [activity["id"]] for item in items)
    assert all(item["target"]["visualization_reading"]["object_keys"] == ["original-language"] for item in items)
    turn, = ok(a.get(root + "/history/turns", params={"query": "谱系"}))["turns"]
    expected = [PathTarget.model_validate(saved["target"]) for saved in readings]
    assert [PathTarget.model_validate(view["target"]) for view in turn["views"]] == expected
    assert [PathTarget.model_validate(item["target"]) for item in items] == expected
    assert [(s["ref"]["kind"], s["ref"]["id"]) for s in turn["sources"]
            if s["ref"]["kind"] == "visualization"] == [("visualization", "sample")]

    # A shared view can precede later runs. Its activities do not own those runs.
    analysis, run = executed(a, root)
    mixed = ok(a.get(root + "/history/work"))
    assert [(r["id"], r["analysis_id"]) for r in mixed["runs"]] == [(run["id"], analysis["id"])]
    assert [
        x["activity_ids"] for x in mixed["items"] if x["target"]["kind"] == "visualization"
    ] == [[activity["id"]], [activity["id"]]]


def test_overview_and_focused_memory_share_original_finding_and_selected_evidence(clients):
    from grammosaic.assistant.tasks.memory import current_memory
    from grammosaic.storage.workspace import CodeRunRow

    client, _, _ = clients
    study = create(client)
    rid = study["id"]
    service = client.app.state.research
    chart = {"kind": "code", "id": "proportions", "artifact_name": "comparison.view.json"}
    selected = {**chart, "selection_ids": ["group-A"]}
    with service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        owner = record.owner_id
        record.payload = {**record.payload, "question": "Which group has the larger proportion?"}
        session.add(
            CodeRunRow(
                id="proportions",
                research_id=rid,
                operation_id=uuid4().hex,
                payload={
                    "status": "succeeded",
                    "title": "Group comparison",
                    "artifacts": [
                        {"name": chart["artifact_name"], "view": {"title": "两组比例"}},
                        {"name": "other.view.json", "view": {"title": "同一运行里的无关图"}},
                    ],
                },
            )
        )
        for revision, (identity, extra) in enumerate(
            [
                ("old", {}),
                (
                    "current",
                    {
                        "supersedes": "old",
                        "cited_locations": [chart, selected],
                        "qualification": "只适用于有记录的语言。",
                    },
                ),
                ("pending", {"status": "needs_review", "cited_locations": [chart]}),
            ],
            start=1,
        ):
            session.add(
                MemoryRow(
                    id=identity,
                    research_id=rid,
                    revision=revision,
                    payload={
                        "id": identity,
                        "record_type": "finding",
                        "kind": "evidence",
                        "status": "active",
                        "title": identity,
                        "text": "有可比记录的语言",
                        "targets": [chart],
                        **extra,
                    },
                )
            )
        session.commit()
    path = ok(client.get(f"/api/researches/{rid}/history/work"))["research_path"]
    assert path["question"] == "Which group has the larger proportion?"
    (finding,) = path["findings"]
    assert (finding["id"], finding["activity_ids"], finding["qualification"]) == (
        "current",
        [],
        "只适用于有记录的语言。",
    )
    assert [e["title"] for e in finding["evidence"]] == ["两组比例", "两组比例"]
    assert [e["target"] for e in finding["evidence"]] == [chart, selected]
    ref = {
        "kind": "code",
        "request": {
            "kind": "code",
            "run_id": chart["id"],
            "artifact_name": chart["artifact_name"],
            "selection_ids": ["group-A"],
        },
    }
    frame = current_memory(service, owner, rid, None, [ref])
    (current,) = (item for item in frame["entries"] if item["reading_role"] == "current")
    assert current["id"] == finding["id"]
    assert current["qualification"] == finding["qualification"]
    assert current["evidence_objects"] == [e["target"] for e in finding["evidence"]]


def test_turns_search_includes_whole_exchange_not_private_model_payloads(clients):
    client, other, _ = clients
    study = create(client)
    root = "/api/researches/" + study["id"] + "/history"
    _, user, stage = seed(client, study["id"])
    path = root + "/turns"
    for query, hit in [("algic", f"message:{stage}"), ("phonology", "saved-judgment")]:
        result = ok(client.get(path, params={"query": query, "limit": 1}))
        assert result["total"] == 1
        turn, = result["turns"]
        assert turn["id"] == f"message:{user}" and turn["matches"] == [hit]
        assert [s["details"]["event_kind"] for s in turn["sources"]] == [
            "message", "model_completed", "reply", "result",
        ]
        assert turn["notes"][0]["record_id"] == "saved-judgment"
        if query == "phonology":
            assert query in turn["notes"][0]["excerpt"]
        assert turn["notes"][0]["text"] == "只保留已核对的科学判断。"
        assert all(value not in str(turn) for value in (
            "已压缩问题", "private-reasoning", "large-call", "large-record-body", "host-only-marker"
        ))
        assert "fricatives" in ok(client.get(turn["sources"][0]["read"]))["data"]["text"]
    dates = dict(after="2026-11-17T01:00:00Z", before="2026-11-17T01:02:00Z")
    assert ok(client.get(path, params=dates))["turns"][0]["matches"] == [f"message:{stage}"]
    assert not ok(client.get(path, params={**dates, "query": "phonology"}))["turns"]
    assert client.get(path, params={"after": "bad"}).status_code == 400
    assert other.get(path).status_code == 404


def test_outcome_preserves_what_is_missing_and_later_interruption(clients):
    client, _, _ = clients
    study = create(client)
    path = f"/api/researches/{study['id']}/history/turns"
    database = client.app.state.research.database
    with database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        question = "已上传。请回查修订行。最后再比较。"
        parent = new_turn(session, record, owner=record.owner_id, question=question, resources={})
        initialize_turn(session, record, parent, source="user_request", message=question,
                        operation_id=uuid4().hex)
        message = session.get(EventRow, parent.payload["user_message_event_id"])
        message.payload = {**message.payload, "at": "2026-11-17T01:00:00Z"}
        parent.payload = {**parent.payload, "created_at": "2026-11-17T01:00:00Z"}
        parent.status = "succeeded"
        reply = EventRow(task_id=parent.id, generation=1, payload={
            "kind": "result", "at": "2026-11-17T01:07:00Z",
            "data": {
                "text": "修订行已经找到。", "disposition": "deliver",
                "delivery": {"status": "partial", "items": [
                    {"id": "x", "description": "回查修订行", "state": "fulfilled"},
                    {"id": "y", "description": "比较两轮的计数", "state": "missing"},
                    {"id": "pending:z", "description": "internal-reference", "state": "blocked"},
                ]},
            },
        })
        session.add(reply)
        session.flush()
        reply_id, parent_id = reply.id, parent.id
        session.commit()
    turn, = ok(client.get(path))["turns"]
    assert turn["sources"][0]["excerpt"] == "已上传。请回查修订行。"
    assert "internal-reference" not in str(turn)
    assert turn["outcome"] == {
        "status": "partial", "outstanding": ["比较两轮的计数"], "reply_id": str(reply_id)
    }

    with database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        reply = session.get(EventRow, reply_id)
        reply.payload = {**reply.payload, "data": {
            "text": "数据正在处理。", "disposition": "wait_background",
        }}
        continuation = new_turn(
            session,
            record,
            owner=record.owner_id,
            question="继续",
            resources={},
            origin="host_continuation",
            parent_id=parent_id,
            extra={
                "session_context": {"continuation_from": {"task_id": parent_id, "generation": 1}}
            },
        )
        continuation.status = "failed"
        continuation.payload = {**continuation.payload, "created_at": "2026-11-17T01:08:00Z"}
        session.commit()
    continued, = ok(client.get(path))["turns"]
    assert continued["id"] == turn["id"]
    assert continued["outcome"] == {"status": "interrupted", "reply_id": str(reply_id)}


def test_background_delivery_resumes_original_turn_but_follow_up_stays_independent(clients):
    client, _, _ = clients
    study = create(client)
    path = f"/api/researches/{study['id']}/history/turns"
    parent, user, _ = seed(client, study["id"])
    with client.app.state.research.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        follow = new_turn(session, record, owner=record.owner_id, question="为什么？",
                          resources={}, parent_id=parent)
        initialize_turn(session, record, follow, source="user_request", message="为什么？",
                        operation_id=uuid4().hex)
        follow_id = follow.payload["user_message_event_id"]
        resumed = new_turn(
            session, record, owner=record.owner_id, question="后台交付", resources={},
            origin="host_continuation", parent_id=follow.id,
            extra={"session_context": {"continuation_from": {"task_id": parent}}},
        )
        session.add(EventRow(task_id=resumed.id, generation=1, payload={
            "kind": "result", "at": "2026-11-17T01:07:00Z", "data": {"text": "来自原计算的结果"},
        }))
        session.commit()
    page = ok(client.get(path, params={"limit": 1}))
    assert page["total"] == 2 and page["next_offset"] == 1
    assert page["turns"][0]["id"] == f"message:{follow_id}"
    previous, = ok(client.get(path, params={"offset": 1}))["turns"]
    assert previous["id"] == f"message:{user}"
    assert previous["sources"][-1]["excerpt"] == "来自原计算的结果"
    assert len(page["turns"][0]["sources"]) == 1


def test_turns_bind_the_report_to_its_generation_and_omit_replaced_messages_and_drafts(clients):
    from grammosaic.research.delivery import research_deliveries

    client, _, _ = clients
    study = create(client)
    path = f"/api/researches/{study['id']}/history"
    task_id, user, _ = seed(client, study["id"])
    database = client.app.state.research.database
    with database.session() as session:
        task = session.get(TaskRow, task_id)
        task.generation = 2
        new_message = EventRow(task_id=task.id, generation=2, payload={
            "at": "2026-11-18T01:00:00Z", "kind": "message",
            "data": {"text": "请另写一份", "source": "user_request"},
        })
        session.add(new_message)
        for identity, publication, generation in [
            ("earlier", "published", 1), ("edition", "published", 2), ("draft", "draft", 2),
        ]:
            session.add(ReportRow(id=identity, research_id=study["id"], payload={
                "title": identity, "source_task_id": task.id, "source_task_generation": generation,
                "publication": publication, "created_at": "2026-11-18T02:00:00Z",
                "edition": {
                    "work_id": "paper", "number": generation,
                    "delivered_at": f"2026-11-18T0{2 + generation}:00:00Z",
                },
            }))
        session.flush()
        later = new_message.id
        session.commit()

    def editions():
        return {s["ref"]["id"]: t["id"] for t in ok(client.get(path + "/turns"))["turns"]
                for s in t["sources"] if s["ref"]["kind"] == "report"}

    assert editions() == {"earlier": f"message:{user}", "edition": f"message:{later}"}
    reports = {
        s["ref"]["id"]: s for t in ok(client.get(path + "/turns"))["turns"]
        for s in t["sources"] if s["ref"]["kind"] == "report"
    }
    with database.session() as session:
        delivered = research_deliveries(session, session.get(ResearchRecord, study["id"]))
        products = {item.target.id: item for item in delivered.by_task[task_id]
                    if item.target.kind == "report"}
    assert products.keys() == reports.keys()
    for identity, number in (("earlier", 1), ("edition", 2)):
        source = reports[identity]
        assert source["edition"]["work_id"] == "paper"
        assert source["edition"]["number"] == number
        assert products[identity].edition.model_dump() == source["edition"]
        assert source["created_at"] == source["edition"]["delivered_at"]
    with database.session() as session:
        task = session.get(TaskRow, task_id)
        task.payload = {**task.payload, "withdrawn_from_generation": 2}
        session.commit()
    assert editions() == {"earlier": f"message:{user}"}
    assert ok(client.get(path + "/turns", params={"query": "另写"}))["total"] == 0
    assert client.get(f"{path}/messages/{later}").status_code == 404
    assert client.get(f"{path}/messages/{user}").status_code == 200
