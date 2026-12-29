"""Foreground replies can change or settle exactly one evidenced agreement."""

import pytest
from sqlalchemy import select

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, TaskResult
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent
from grammosaic.research import background_work, delivery
from grammosaic.storage.workspace import CodeRunRow, TaskRow
from tests.fixtures.assistant.actions import (
    action_lab as action_lab,
)
from tests.fixtures.assistant.actions import (
    call,
    start,
    task,
    tools,
)
from tests.fixtures.assistant.actions import (
    clients as clients,
)
from tests.fixtures.workspace import op


def mandate(lab, *, report=True, **options):
    text = "委托你独立查完，先把表给我" + (
        "，随后写一份研究报告。" if report else "，简单解释即可。"
    )
    source = start(lab, text, **options)
    assert lab.runtime.store.write(source["id"], 1, "progress", {}, status="running")
    registered = call(
        lab,
        source,
        "workspace.delegation.start",
        **op(
            authorization_excerpt="委托你独立查完",
            requested_outputs=["table", "report"] if report else ["table"],
        ),
    )
    assert registered.status == "ok", registered
    with lab.service.database.session() as session:
        session.add(
            CodeRunRow(
                id="counts",
                operation_id="count",
                research_id=lab.research["id"],
                payload={
                    "status": "succeeded",
                    "task_context": {"task_id": source["id"], "generation": 1},
                    "artifacts": [{"name": "samples.csv", "media_type": "text/csv", "size": 24}],
                },
            )
        )
        session.commit()
    return source


def saved(lab):
    (item,) = lab.service.get(lab.owner, lab.research["id"])["delegations"]
    return item


def test_reading_another_upload_during_background_work_keeps_the_mandate(action_lab):
    from grammosaic.research.discussion import discussion_frame
    from tests.fixtures.inquiry import save
    from tests.fixtures.knowledge import upload

    lab = action_lab
    rid = lab.research["id"]
    first, other = [
        save(lab.a, lab.root, {"kind": "question", "text": text})["id"]
        for text in ("总体比例", "分区比例")
    ]

    def table(name):
        f = upload(lab, f"group,n\n{name},1\n", name + ".csv")
        return dict(kind="upload", file_id=f["id"], sha256=f["sha256"])

    selected = table("original")
    source = mandate(lab, inquiry_id=first, references=[selected])
    before = saved(lab)
    with lab.service.database.session() as session:
        session.add(
            CodeRunRow(
                id="pending",
                operation_id="pending",
                research_id=rid,
                payload={
                    "status": "running",
                    "background": True,
                    "task_context": {"task_id": source["id"], "generation": 1},
                },
            )
        )
        session.commit()
    assert lab.runtime.store.write(
        source["id"],
        1,
        "result",
        {
            "disposition": "wait_background",
            "delivery": {
                "status": "partial",
                "items": [
                    {
                        "state": "blocked",
                        "id": "pending:pending",
                        "expected_ids": ["pending"],
                        "description": "computing",
                    }
                ],
            },
        },
        status="succeeded",
    )
    current = saved(lab)
    new = table("new")
    question = start(
        lab, "这份材料如何阅读？", inquiry_id=other, viewing=new, parent_id=source["id"]
    )
    assert question["viewing"]["file_id"] == new["file_id"]
    assert question["inquiry_id"] == other and not question.get("delegation_id")
    respond(lab, question, resolution="continue")
    assert saved(lab) == current
    assert current["request"] == before["request"] and current["task_id"] == source["id"]
    with lab.service.database.session() as session:
        study = lab.service.owned(session, lab.owner, rid)
        assert discussion_frame(session, study, source["id"], [])["focus"] == first
        assert session.get(CodeRunRow, "pending").payload["status"] == "running"
    assert task(lab, source["id"])["references"][0]["request"]["file_id"] == selected["file_id"]


def respond(lab, question, resolution="continue", change=None, disposition="answer"):
    store = lab.runtime.store
    assert store.write(question["id"], 1, "progress", {}, status="running")
    live = task(lab, question["id"])
    agent_tools, ctx = tools(lab, live)
    ctx.research = lab.service.get(lab.owner, lab.research["id"])
    try:
        agent = ResearchAgent(agent_tools, ctx)
        agent.interrupted_work = live.get("interrupted_work")
        step = dict(
            kind="finish",
            disposition=disposition,
            interrupted_work_disposition=resolution,
            text="按社会统计，分母是有记录的社会数。",
            delivery_change=change,
        )
        reply = agent.apply(Decision.model_validate({"step": step}))
        assert store.write(
            live["id"],
            1,
            "result",
            TaskResult.model_validate(reply).model_dump(),
            status="succeeded",
        )
    finally:
        agent_tools.close()


def test_ask_about_denominator_then_settle_without_losing_the_original_table(action_lab):
    lab = action_lab
    original = mandate(lab, report=False)
    clarification = start(lab, "分母是什么？")
    respond(lab, clarification)
    assert lab.runtime.store.live(original["id"], 1)
    assert saved(lab)["requested_outputs"] == ["table"]
    assert delivery.read(lab.service, lab.owner, lab.research["id"]) is None
    last = start(lab, "这张表已经够用了，直接告诉我结论。", parent_id=original["id"])
    respond(lab, last, resolution="fulfilled")
    assert saved(lab)["status"] == "completed"
    assert saved(lab)["delivered_reply"] == {"task_id": last["id"], "generation": 1}
    outcome = delivery.read(lab.service, lab.owner, lab.research["id"])
    assert outcome.artifacts[0].target.artifact_name == "samples.csv"
    assert outcome.task_id == last["id"]
    assert task(lab, original["id"])["work_resolution"]["by"]["task_id"] == last["id"]
    assert not lab.runtime.store.write(
        original["id"], 1, "result", {"text": "late"}, status="succeeded"
    )
    lab.runtime.store.resolve_interrupted_work(last["id"], 1, "fulfilled")
    assert outcome == delivery.read(lab.service, lab.owner, lab.research["id"])


@pytest.mark.parametrize("how", ["fulfilled", "continue", "superseded", "stopped"])
def test_new_words_bind_only_the_linked_work(action_lab, how):
    lab = action_lab
    original = mandate(lab)
    previous = saved(lab)
    text = {
        "stopped": "请停下。",
        "superseded": "先别做这项了，改研究别的。",
        "continue": "不用报告了，表里的数继续核对。",
        "fulfilled": "不用报告了，保留刚才的表，到这里就好。",
    }[how]
    question = start(lab, text)
    narrowed = how in {"fulfilled", "continue"}
    change = {"excerpt": "不用报告了", "requested_outputs": ["table"]} if narrowed else None
    respond(lab, question, resolution=how, change=change)
    actual = saved(lab)
    assert actual["request"] == previous["request"]
    assert actual["message_event_id"] == previous["message_event_id"]
    assert actual["status"] == {"fulfilled": "completed", "continue": previous["status"]}.get(
        how, "stopped"
    )
    if narrowed:
        assert actual["requested_outputs"] == ["table"]
        assert actual["change_source"]["excerpt"] == "不用报告了"
        assert actual["change_source"]["message_event_id"] > actual["message_event_id"]
    assert bool(actual.get("delivered_reply")) == (how == "fulfilled")
    assert lab.runtime.store.live(original["id"], 1) == (how == "continue")
    if how == "continue":
        lab.runtime.store.resolve_interrupted_work(question["id"], 1, "continue")
        assert saved(lab) == actual
    if how == "continue":
        assert lab.runtime.store.write(
            original["id"],
            1,
            "result",
            {
                "text": "已按新范围核查。",
                "delivery": {"status": "complete", "items": []},
                "disposition": "deliver",
            },
            status="succeeded",
        )
        assert saved(lab)["delivered_reply"]["task_id"] == original["id"]
    else:
        assert not lab.runtime.store.write(
            original["id"], 1, "result", {"text": "late"}, status="succeeded"
        )


def test_local_question_cannot_quote_the_original_or_drop_a_report(action_lab):
    lab = action_lab
    source = mandate(lab)
    question = start(lab, "这张表按什么计数？")
    with pytest.raises(ValueError, match="Quote"):
        respond(
            lab,
            question,
            resolution="fulfilled",
            change={"excerpt": "先把表给我", "requested_outputs": ["table"]},
        )
    assert lab.runtime.store.live(source["id"], 1)
    assert saved(lab)["requested_outputs"] == ["table", "report"]
    assert not saved(lab).get("change_source")
    with pytest.raises(ValueError, match="saved final report"):
        respond(lab, question, resolution="fulfilled")


def test_narrowing_cancels_only_the_unneeded_calculation_and_survives_restart(action_lab):
    lab = action_lab
    source = mandate(lab)
    rid = lab.research["id"]
    with lab.service.database.session() as session:
        for identity, owner in (("old", source["id"]), ("unrelated", "other")):
            session.add(
                CodeRunRow(
                    id=identity,
                    research_id=rid,
                    operation_id=identity,
                    payload={
                        "status": "queued",
                        "background": True,
                        "task_context": {
                            "task_id": owner,
                            "generation": 1,
                        },
                    },
                )
            )
        session.commit()
    assert lab.runtime.store.write(
        source["id"],
        1,
        "result",
        {
            "disposition": "wait_background",
            "delivery": {
                "status": "partial",
                "items": [
                    {
                        "state": "blocked",
                        "id": "pending:old",
                        "expected_ids": ["old"],
                        "description": "waiting",
                    }
                ],
            },
        },
        status="succeeded",
    )
    question = start(lab, "不要报告了。只看表就好。", parent_id=source["id"])
    respond(
        lab,
        question,
        resolution="fulfilled",
        change={"excerpt": "不要报告了。只看表就好。", "requested_outputs": ["table"]},
    )
    with lab.service.database.session() as session:
        assert session.get(CodeRunRow, "old").payload["status"] == "stopped"
        assert session.get(CodeRunRow, "unrelated").payload["status"] == "queued"
    background_work.deliver(lab.service, lab.owner, rid)
    assert saved(lab)["status"] == "completed"
    assert not lab.submitted


def test_rewriting_the_fulfilling_reply_restores_the_earlier_agreement(action_lab):
    lab = action_lab
    store = lab.runtime.store
    source = mandate(lab)
    rid = lab.research["id"]
    question = start(lab, "不用报告了，只保留表。")
    respond(
        lab,
        question,
        resolution="fulfilled",
        change={"excerpt": "不用报告了", "requested_outputs": ["table"]},
    )
    assert saved(lab)["status"] == "completed"
    event_id = saved(lab)["change_source"]["message_event_id"]
    next_turn, _ = replace_message(
        store,
        lab.owner,
        rid,
        ReplaceUserMessage(**op(event_id=event_id, text="继续写报告，解释分母。")),
    )
    previous = saved(lab)
    assert previous["requested_outputs"] == ["table", "report"]
    assert previous["status"] != "completed" and not previous.get("change_source")
    assert not previous.get("delivered_reply")
    assert not previous.get("delivered_artifacts")
    assert delivery.read(lab.service, lab.owner, rid) is None
    assert next_turn["interrupted_work"] == {"task_id": source["id"], "generation": 2}
    assert not store.write(question["id"], 1, "result", {"text": "late"}, status="succeeded")
    with lab.service.database.session() as session:
        assert session.get(CodeRunRow, "counts").payload["status"] == "succeeded"
        assert session.scalar(select(TaskRow).where(TaskRow.id == question["id"])).payload[
            "withdrawn"
        ]
