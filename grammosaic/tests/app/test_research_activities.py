"""Common organization retains actual work without altering scientific state."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from grammosaic.app.storage import (
    ActivitySourceRow,
    EventRow,
    ReceiptRecord,
    ResearchActivityRow,
    ResearchRecord,
    TaskRow,
)
from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.assistant.tasks.store import StartTask
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def activity(client, root, title="测量与样本", **kwargs):
    return ok(client.post(root + "/activities", json=op(title=title, **kwargs)))


def turn(client, rid, *, activity_id=None, parent_id=None, references=None):
    service = client.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        task = new_turn(
            session,
            record,
            owner=record.owner_id,
            resources={},
            question="真实原问题",
            activity_id=activity_id,
            parent_id=parent_id,
            references=references,
        )
        initialize_turn(
            session,
            record,
            task,
            source="user_request",
            message="请核对原定义",
            operation_id=uuid4().hex,
        )
        identity, event = task.id, task.payload["user_message_event_id"]
        session.commit()
    return identity, event


def associate(client, root, group, refs, *, primary=True):
    return ok(
        client.post(
            root + "/activities/sources",
            json=op(
                activity_id=group["id"],
                sources=[dict(kind=k, id=i) for k, i in refs],
                primary=primary,
            ),
        )
    )


def test_hierarchy_rename_idempotence_and_scientific_state_unchanged(clients):
    a, b, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    command = op(title="资料", question="测量含义")
    parent = ok(a.post(root + "/activities", json=command))
    assert ok(a.post(root + "/activities", json=command)) == parent
    child = activity(a, root, title="定义核查", parent_id=parent["id"], question="原始编码")
    renamed = activity(a, root, title="核查测量", id=child["id"])
    assert renamed["parent_id"] == parent["id"] and renamed["question"] == "原始编码"
    assert renamed["created_at"] == child["created_at"]
    assert (
        a.post(
            root + "/activities", json=op(title="循环", id=parent["id"], parent_id=child["id"])
        ).status_code
        == 400
    )
    other = create(a)
    other_root = "/api/researches/" + other["id"]
    foreign = activity(a, other_root)
    assert (
        a.post(
            root + "/activities", json=op(title="外部父节点", parent_id=foreign["id"])
        ).status_code
        == 404
    )
    assert b.get(root + "/activities").status_code == 404
    assert ok(a.get(root)) == study
    assert len(ok(a.get(root + "/activities"))["activities"]) == 2
    assert len(ok(a.get(root + "/path"))["activities"]) == 2


def test_ungrouped_complete_sources_and_one_message_multiple_activities(clients):
    a, b, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    task, message = turn(a, study["id"])
    initial = ok(a.get(root + "/activities"))
    assert initial["activities"] == [] and initial["ungrouped_count"] == 3
    one, two = activity(a, root, "语言测量"), activity(a, root, "社会测量")
    associate(a, root, one, [("task", task)])
    associate(a, root, two, [("message", str(message))], primary=False)
    sources = ok(a.get(root + "/activities"))["sources"]
    msg = next(s for s in sources if s["ref"]["kind"] == "message")
    assert set(msg["activity_ids"]) == {one["id"], two["id"]}
    assert msg["primary_activity_id"] == one["id"]
    assert ok(a.get(msg["read"]))["data"]["text"] == "请核对原定义"
    assert b.get(msg["read"]).status_code == 404
    # No fabricated message or scientific state update accompanies association.
    assert ok(a.get(root)) == study
    items, offset = [], 0
    while True:
        page = ok(a.get(root + "/activities", params={"offset": offset, "limit": 1}))
        items += page["sources"]
        if page["next_offset"] is None:
            break
        offset = page["next_offset"]
    assert len(items) == len({json.dumps(x["ref"], sort_keys=True) for x in items}) == 3


def test_invalid_source_association_is_atomic_and_cross_study_checked(clients):
    a, _, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    group = activity(a, root)
    task, _ = turn(a, study["id"])
    other = create(a)
    foreign, _ = turn(a, other["id"])
    response = a.post(
        root + "/activities/sources",
        json=op(
            activity_id=group["id"],
            sources=[dict(kind="task", id=task), dict(kind="task", id=foreign)],
        ),
    )
    assert response.status_code == 404
    assert f"task/{foreign}" in response.text
    assert all(not s["activity_ids"] for s in ok(a.get(root + "/activities"))["sources"])


def test_working_and_numerical_plans_keep_exact_identities_and_authoritative_metadata(clients):
    from copy import deepcopy

    from grammosaic.app.storage import RelationshipPlanRow
    from grammosaic.research.activity_organization import UpdateActivity, update

    a, b, _ = clients
    study = create(a)
    rid, root = study["id"], "/api/researches/" + study["id"]
    plan = ok(a.post(root + "/plans", json=op(title="当前共同方案", question="尚未拟合")))
    frozen_method = {**deepcopy(plan), "title": "冻结时的方法", "version": 1}
    numerical = {
        "id": "numerical:exact",
        "revision": 2,
        "workspace_plan": frozen_method,
        "created_at": "2026-11-10T03:04:05+00:00",
        "specification": {"frozen": "exact numerical settings"},
    }
    independent = {
        "id": "numerical:independent",
        "revision": 1,
        "workspace_plan": None,
        "created_at": "2026-11-11T03:04:05+00:00",
    }
    service = a.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        analysis = record.payload["analyses"][0]
        record.payload = {
            **record.payload,
            "analyses": [{**analysis, "relationship_plan_ids": [numerical["id"]]}],
        }
        for payload in (numerical, independent):
            session.add(
                RelationshipPlanRow(
                    id=payload["id"], research_id=rid, revision=payload["revision"], payload=payload
                )
            )
        session.commit()
    before = ok(a.get(root))
    directory = ok(a.get(root + "/activities"))
    sources = {
        item["ref"]["id"]: item for item in directory["sources"] if item["ref"]["kind"] == "plan"
    }
    working, saved, standalone = (
        sources[key] for key in (plan["id"], numerical["id"], independent["id"])
    )
    assert working["title"] == plan["title"]
    assert working["created_at"] is None  # WorkspacePlan has no saved timestamp.
    assert working["task_id"] is None
    assert working["details"] == {
        "plan_type": "working",
        "workspace_plan_id": plan["id"],
        "analysis_id": analysis["id"],
        "version": plan["version"],
    }
    assert saved["title"] == frozen_method["title"]
    assert saved["created_at"] == numerical["created_at"]
    assert saved["details"] == {
        "plan_type": "numerical",
        "workspace_plan_id": plan["id"],
        "analysis_id": analysis["id"],
        "revision": 2,
    }
    assert standalone["title"] == "数值方案"
    assert standalone["details"]["workspace_plan_id"] is None
    assert standalone["details"]["analysis_id"] is None
    for item, original in ((working, plan), (saved, numerical), (standalone, independent)):
        assert ok(a.get(item["read"])) == original
        assert b.get(item["read"]).status_code == 404
    result = update(
        service,
        "user_a",
        rid,
        UpdateActivity(
            **op(
                title="方案比较",
                current_turn="none",
                sources=[item["ref"] for item in (working, saved)],
            )
        ),
    )
    grouped = ok(a.get(root + "/activities", params={"activity_id": result["activity"]["id"]}))
    assert {item["ref"]["id"] for item in grouped["sources"]} == {plan["id"], numerical["id"]}
    assert ok(a.get(root)) == before
    assert ok(a.get(saved["read"])) == numerical

    foreign_root = "/api/researches/" + create(a)["id"]
    foreign_group = activity(a, foreign_root)
    for item in (working, saved):
        missing = foreign_root + "/activities/sources/plan/" + item["ref"]["id"]
        response = a.get(missing)
        assert response.status_code == 404 and f"plan/{item['ref']['id']}" in response.text
        response = a.post(
            foreign_root + "/activities/sources",
            json=op(activity_id=foreign_group["id"], sources=[item["ref"]]),
        )
        assert response.status_code == 404 and f"plan/{item['ref']['id']}" in response.text
    response = a.get(root + "/activities/sources/material/" + plan["id"])
    assert response.status_code == 404 and f"material/{plan['id']}" in response.text


def test_explicit_activity_at_actual_task_entry_and_precise_attachment(clients):
    a, _, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    group = activity(a, root)
    runtime = a.app.state.assistant
    task = runtime.store.command(
        "user_a",
        study["id"],
        "start",
        StartTask(
            **op(
                expected_version=study["version"], question="核对当前资料", activity_id=group["id"]
            )
        ),
    )
    source = next(
        s
        for s in ok(a.get(root + "/activities"))["sources"]
        if s["ref"] == {"kind": "task", "id": task["id"]}
    )
    assert source["primary_activity_id"] == group["id"]


def test_frozen_attachment_associates_without_choosing_primary_or_creating_activity(
    clients, monkeypatch
):
    from tests.fixtures.measurements import definition, install_definitions

    a, _, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    group = activity(a, root)
    service = a.app.state.relationships.research
    install_definitions(service, monkeypatch, {"grambank:GB001": definition("grambank:GB001")})
    state = ok(
        a.post(root + "/bag", json={"variables": [{"id": "grambank:GB001", "sha256": "fixture"}]})
    )
    material = state["materials"][0]
    associate(a, root, group, [("material", material["id"])])
    saved_task = a.app.state.assistant.store.command(
        "user_a",
        study["id"],
        "start",
        StartTask(
            **op(
                expected_version=state["version"],
                question="核对这项材料",
                references=[dict(kind="material", material_id=material["id"])],
            )
        ),
    )
    task = saved_task["id"]
    with service.database.session() as session:
        message = session.get(TaskRow, task).payload["user_message_event_id"]
    directory = ok(a.get(root + "/activities"))
    linked = next(s for s in directory["sources"] if s["ref"] == dict(kind="task", id=task))
    assert linked["activity_ids"] == [group["id"]]
    assert linked["primary_activity_id"] is None
    pending = ok(a.get(root + "/activities", params={"ungrouped": True}))
    assert any(s["ref"] == dict(kind="message", id=str(message)) for s in pending["sources"])


def test_overview_omits_model_receipts_but_original_source_remains_readable(clients):
    a, _, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    task, message = turn(a, study["id"])
    db = a.app.state.relationships.research.database
    with db.session() as session:
        session.add(
            EventRow(
                task_id=task,
                generation=1,
                payload={
                    "kind": "model_completed",
                    "data": {"response": "large-native-payload" * 50000},
                },
            )
        )
        session.add(
            EventRow(
                task_id=task,
                generation=1,
                payload={
                    "kind": "reply",
                    "at": "2026-11-17T01:00:00+00:00",
                    "data": {"text": "资料已核对，尚未拟合"},
                },
            )
        )
        session.commit()
    directory = ok(a.get(root + "/activities"))
    assert directory["total"] == 4
    assert "large-native-payload" not in json.dumps(directory)
    original = next(s for s in directory["sources"] if s["ref"]["id"] == str(message))
    assert ok(a.get(original["read"]))["data"]["text"] == "请核对原定义"


def test_regrouping_parent_updates_inherited_work_but_preserves_explicit_links(clients):
    from grammosaic.research.activities import record_operation_sources

    a, _, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    one, two = activity(a, root, "原议题"), activity(a, root, "重新归组")
    parent, _ = turn(a, study["id"], activity_id=one["id"])
    child, message = turn(a, study["id"], parent_id=parent)
    service = a.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        record_operation_sources(
            session,
            record,
            operation_id="child-work",
            operation="inspect",
            origin={"actor": "assistant", "task_id": child},
            inputs=[],
            outputs=[],
            targets=[],
            outcome="succeeded",
        )
        session.commit()
    associate(a, root, two, [("task", parent)])
    directory = ok(a.get(root + "/activities"))
    for key in [("task", child), ("message", str(message)), ("operation", "child-work:inspect")]:
        source = next(s for s in directory["sources"] if s["ref"] == dict(kind=key[0], id=key[1]))
        assert source["primary_activity_id"] == two["id"]
    associate(a, root, one, [("operation", "child-work:inspect")])
    source = next(
        s
        for s in ok(a.get(root + "/activities"))["sources"]
        if s["ref"] == dict(kind="operation", id="child-work:inspect")
    )
    assert source["primary_activity_id"] == one["id"]


def test_research_delete_removes_organization_without_leaking_receipts(clients):
    a, _, _ = clients
    study = create(a)
    root = "/api/researches/" + study["id"]
    group = activity(a, root)
    task, _ = turn(a, study["id"])
    associate(a, root, group, [("task", task)])
    db = a.app.state.relationships.research.database
    with db.session() as session:
        session.get(TaskRow, task).status = "succeeded"
        session.commit()
    assert a.request("DELETE", root, json=op(expected_version=study["version"])).status_code == 200
    with db.session() as session:
        for model in [ResearchActivityRow, ActivitySourceRow]:
            assert session.scalar(select(func.count()).select_from(model)) == 0
        assert not session.scalar(
            select(ReceiptRecord).where(
                ReceiptRecord.result["activity"]["id"].as_string() == group["id"]
            )
        )
    assert a.get(root + "/activities").status_code == 404


@pytest.mark.parametrize("offset,limit", [(-1, 5), (0, 0), (0, 1001)])
def test_source_page_rejects_invalid_pagination(clients, offset, limit):
    a, _, _ = clients
    root = "/api/researches/" + create(a)["id"]
    assert a.get(root + "/activities", params={"offset": offset, "limit": limit}).status_code == 400


def test_review_changes_the_original_activity_only_after_replacement(clients):
    from grammosaic.app.storage import MemoryRow
    from grammosaic.research.activities import activity_readings

    client, _, _ = clients
    rid = create(client)["id"]
    root = "/api/researches/" + rid
    original = activity(client, root)
    later = activity(client, root, title="后续讨论")
    author = turn(client, rid, activity_id=original["id"])[0]
    reviewer = turn(client, rid, activity_id=later["id"])[0]
    old_id, current_id = uuid4().hex, uuid4().hex
    db = client.app.state.relationships.research.database
    with db.session() as session:
        session.add_all([
            MemoryRow(id=old_id, research_id=rid, revision=1, payload={
                "id": old_id, "kind": "evidence", "status": "superseded", "source_task": author, "text": "原解释",
            }),
            MemoryRow(id=current_id, research_id=rid, revision=2, payload={
                "id": current_id, "text": "差距的来源仍不确定", "kind": "suggestion", "status": "active", "supersedes": old_id, "source_task": reviewer,
                "title": "修订", "summary": "差距的来源仍不确定",
            }),
        ])
        task = session.get(TaskRow, reviewer)
        for disposition in ("checked", "revised"):
            task.payload = {**task.payload, "review_resolution": {
                "responses": [{"disposition": disposition}], "record_ids": [current_id],
                "summary": "两组覆盖不同",
            }}
            session.flush()
            readings = {a.id: a.reviewed_change for a in activity_readings(session, rid)}
            assert readings[later["id"]] is None
            change = readings[original["id"]]
            if disposition == "checked":
                assert change is None
            else:
                assert (change.previous, change.current, change.reason) == (
                    "原解释", "差距的来源仍不确定", "两组覆盖不同",
                )

def test_author_correction_appears_on_original_branch_without_reviewer(clients):
    from grammosaic.app.storage import MemoryRow
    from grammosaic.research.activities import activity_readings

    client, _, _ = clients
    rid = create(client)["id"]
    root = "/api/researches/" + rid
    original = activity(client, root)
    other = activity(client, root, title="其他研究问题")
    source = turn(client, rid, activity_id=original["id"])[0]
    later = turn(client, rid, activity_id=other["id"])[0]
    prior, revised = uuid4().hex, uuid4().hex
    with client.app.state.relationships.research.database.session() as session:
        session.add_all([
            MemoryRow(id=prior, research_id=rid, revision=1, payload={
                "id": prior, "kind": "evidence", "record_type": "finding", "source_task": source, "status": "active", "title": "旧读法", "text": "此前判断",
            }),
            MemoryRow(id=revised, research_id=rid, revision=2, payload={
                "id": revised, "text": "新判断", "kind": "evidence", "record_type": "finding", "source_task": later, "status": "active", "title": "依据改变",
                "supersedes": prior, "summary": "新判断",
            }),
        ])
        session.flush()
        rows = {a.id: a.reviewed_change for a in activity_readings(session, rid)}
        assert rows[other["id"]] is None
        change = rows[original["id"]]
        assert (change.record_id, change.previous_title, change.current) == (revised, "旧读法", "新判断")
        assert change.reason == ""



def test_missing_original_names_selected_source_without_loading_catalog(clients, monkeypatch):
    from grammosaic.research import activities

    a, _, _ = clients
    root = "/api/researches/" + create(a)["id"] + "/activities/sources"

    def unexpected_catalog(*args, **kwargs):
        pytest.fail("source detail must query the original directly")

    monkeypatch.setattr(activities, "_catalog", unexpected_catalog)
    for kind in ("message", "task", "operation", "plan", "job", "result", "report", "code",
                 "visualization", "transform", "material", "file", "literature"):
        response = a.get(f"{root}/{kind}/missing")
        assert response.status_code == 404
        assert f"{kind}/missing" in response.json()["detail"]
