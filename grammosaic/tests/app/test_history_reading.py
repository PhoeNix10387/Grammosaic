"""Unified history locates original words without native receipts or invented work."""

import json
from uuid import uuid4

from sqlalchemy import event as sql_event

from grammosaic.app.storage import EventRow, MemoryRow, ReportRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.session import initialize_turn, new_turn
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
    assert [item["artifact_category"] for item in catalog["items"]] == ["figure", "figure"]
    assert other.get(root + "/history/work").status_code in (403, 404)


def test_work_catalog_distinguishes_run_and_cited_table_even_with_no_analysis(clients):
    from grammosaic.app.storage import CodeRunRow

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


def test_progress_uses_frozen_run_and_explicit_interpretation(clients):
    from grammosaic.app.storage import (
        RelationshipJobRow,
        RelationshipPlanRow,
        RelationshipResultRow,
    )

    a, _, _ = clients
    rid = create(a)["id"]
    endpoint = f"/api/researches/{rid}/history/work"
    db = a.app.state.database

    def progress():
        return ok(a.get(endpoint))["analyses"]

    with db.session() as session:
        record = session.get(ResearchRecord, rid)
        record.payload = {
            **record.payload,
            "plans": [
                {
                    "id": "method",
                    "title": "社区婚姻组织",
                    "version": 1,
                    "analysis_plan_id": "frozen",
                },
            ],
        }
        session.add(
            RelationshipPlanRow(
                id="frozen",
                research_id=rid,
                revision=1,
                payload={"workspace_plan": {"id": "method", "title": "社区婚姻组织"}},
            )
        )
        session.commit()
    assert progress()[0]["status"] == "已保存方案"
    with db.session() as session:
        session.add(
            RelationshipJobRow(
                id="first",
                research_id=rid,
                plan_id="frozen",
                kind="run",
                generation=1,
                status="running",
                binding={},
                payload={"revision": 1, "created_at": "1"},
            )
        )
        session.commit()
    assert progress()[0]["status"] == "正在拟合"
    with db.session() as session:
        first = session.get(RelationshipJobRow, "first")
        binding = {"input_job_id": "input", "input_id": "frozen-id", "content_result_id": "sealed"}
        session.add(RelationshipJobRow(id="input", plan_id="frozen", research_id=rid, kind="input",
                                       status="ready", generation=1, binding={}, payload={"input_id": "frozen-id"}))
        first.payload = {**first.payload, **binding, "result_handle": "published"}
        session.add(
            RelationshipResultRow(id="published", run_id="first", payload={"generation": 1, **binding})
        )
        session.add(
            RelationshipJobRow(
                id="retry",
                research_id=rid,
                plan_id="frozen",
                kind="run",
                generation=1,
                status="failed",
                binding={},
                payload={"revision": 1, "created_at": "2"},
            )
        )
        session.commit()
    (entry,) = progress()
    assert (entry["id"], entry["status"], entry["target"]["id"]) == ("method", "结果可读", "first")
    with db.session() as session:
        session.add(
            MemoryRow(
                id="finding",
                research_id=rid,
                revision=1,
                payload={
                    "status": "active",
                    "record_type": "finding",
                    "id": "finding", "kind": "evidence", "text": "各组仍有重叠",
                    "judgment_kind": "observation",
                    "title": "各组仍有重叠",
                    "targets": [{"kind": "result", "id": "published"}],
                },
            )
        )
        session.commit()
    assert progress()[0]["status"] == "结果已有解读"
    with db.session() as session:
        finding = session.get(MemoryRow, "finding")
        finding.payload = {**finding.payload, "status": "superseded"}
        session.commit()
    assert progress()[0]["status"] == "结果可读"


def test_method_catalog_uses_each_runs_original_working_version(clients):
    from grammosaic.app.storage import (
        RelationshipPlanRow, RelationshipRevisionRow, RelationshipJobRow, RelationshipResultRow,
    )
    a, _, _ = clients
    rid = create(a)["id"]
    with a.app.state.database.session() as db:
        study = db.get(ResearchRecord, rid)
        method = {"id": "working", "title": "Case marking", "version": 2}
        study.payload = {**study.payload, "plans": [method]}
        for n, version in enumerate([1, 2, 2], start=1):
            pid, jid, result_id = f"p{n}", f"j{n}", f"r{n}"
            frozen = {"workspace_plan": {**method, "version": version}}
            db.add(RelationshipPlanRow(id=pid, revision=1, research_id=rid, payload=frozen))
            db.flush()
            db.add(RelationshipRevisionRow(plan_id=pid, revision=1, payload=frozen))
            binding = {"input_job_id": "input-" + jid, "input_id": "content-" + jid, "content_result_id": "sealed-" + jid}
            db.add(RelationshipJobRow(id=binding["input_job_id"], plan_id=pid, research_id=rid, kind="input",
                                      status="ready", generation=1, binding={}, payload={"input_id": binding["input_id"]}))
            db.add(RelationshipJobRow(id=jid, plan_id=pid, research_id=rid, status="succeeded",
                                      kind="run", generation=1, binding={},
                                      payload={"revision": 1, "created_at": f"2026-12-0{n}",
                                               "result_handle": result_id, **binding}))
            db.flush()
            db.add(RelationshipResultRow(id=result_id, run_id=jid, payload={"generation":1, **binding}))
        db.commit()
    endpoint = f"/api/researches/{rid}/history/work"
    catalog = ok(a.get(endpoint))
    entry, = catalog["analyses"]
    assert entry["status"] == "2 份结果 · 最近一份可读"
    assert entry["target"]["result_id"] == "r3"
    assert {item["target"]["result_id"] for item in catalog["items"] if item["method_id"] == "working"} == {"r1","r2","r3"}
    with a.app.state.database.session() as db:
        study = db.get(ResearchRecord, rid)
        study.payload = {**study.payload, "plans": [{**method, "version": 3}]}
        db.commit()
    revised = ok(a.get(endpoint))
    assert revised["analyses"][0]["status"] == "已保存方案"
    assert len([i for i in revised["items"] if i["method_id"] == "working"]) == 3


def test_history_retains_distinct_delivered_readings_of_one_visualization(clients):
    from grammosaic.app.storage import VisualizationRow
    from grammosaic.research.path import PathTarget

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


def test_overview_and_focused_memory_share_original_finding_and_selected_evidence(clients):
    from grammosaic.app.storage import CodeRunRow
    from grammosaic.assistant.tasks.memory import current_memory

    client, _, _ = clients
    study = create(client)
    rid = study["id"]
    service = client.app.state.relationships.research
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


def test_background_delivery_resumes_original_turn_but_follow_up_stays_independent(clients):
    client, _, _ = clients
    study = create(client)
    path = f"/api/researches/{study['id']}/history/turns"
    parent, user, _ = seed(client, study["id"])
    with client.app.state.relationships.research.database.session() as session:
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
    client, _, _ = clients
    study = create(client)
    path = f"/api/researches/{study['id']}/history"
    task_id, user, _ = seed(client, study["id"])
    database = client.app.state.relationships.research.database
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
            }))
        session.flush()
        later = new_message.id
        session.commit()

    def editions():
        return {s["ref"]["id"]: t["id"] for t in ok(client.get(path + "/turns"))["turns"]
                for s in t["sources"] if s["ref"]["kind"] == "report"}

    assert editions() == {"earlier": f"message:{user}", "edition": f"message:{later}"}
    with database.session() as session:
        task = session.get(TaskRow, task_id)
        task.payload = {**task.payload, "withdrawn_from_generation": 2}
        session.commit()
    assert editions() == {"earlier": f"message:{user}"}
    assert ok(client.get(path + "/turns", params={"query": "另写"}))["total"] == 0
    assert client.get(f"{path}/messages/{later}").status_code == 404
    assert client.get(f"{path}/messages/{user}").status_code == 200
