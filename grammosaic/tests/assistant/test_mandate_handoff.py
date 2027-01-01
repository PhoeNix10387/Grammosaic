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
    if how in {"stopped", "superseded"}:
        response = lab.a.post(f"{lab.root}/delegations/{actual['id']}/resume", json=op())
        assert response.status_code == 409 and "撤回或替换" in response.text
        assert saved(lab) == actual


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


@pytest.mark.parametrize("delegated", [False, True])
def test_partial_withdrawal_stops_only_selected_runs_and_suppresses_late_notices(
    action_lab, delegated,
):
    from grammosaic.assistant.tasks.code_continuation import _deliver, completed_run_reads
    from grammosaic.research.mandates import effective_limits

    lab = action_lab
    rid = lab.research["id"]
    source = mandate(lab) if delegated else start(lab, "查三组样本。")
    context = {"task_id": source["id"], "generation": 1}
    scope = saved(lab) if delegated else None
    with lab.service.database.session() as session:
        for identity in ("cancel", "late", "keep", "other"):
            run = CodeRunRow(
                id=identity, research_id=rid, operation_id=identity,
                payload={
                    "status": "running" if identity in {"cancel", "other"} else "succeeded",
                    "background": True,
                    "created_at": source["created_at"],
                    "task_context": context if identity != "other" else dict(context, generation=2),
                },
            )
            if delegated and identity == "late":
                background_work.mark(run, scope["id"])
            session.add(run)
        session.commit()
    assert lab.runtime.store.write(
        source["id"], 1, "result",
        {
            "disposition": "wait_background",
            "delivery": {
                "status": "partial",
                "items": [
                    {"id": "pending:" + i, "state": "blocked", "description": i}
                    for i in ("cancel", "late", "keep")
                ],
            },
        },
        status="succeeded",
    )
    with lab.service.database.session() as session:
        original = session.get(TaskRow, source["id"])
        runs = background_work.interruptible_runs(session, original)
        assert {item["id"] for item in runs} == {"cancel", "late", "keep"}
    question = start(lab, "停掉前两组，第三组继续。别开新计算。", parent_id=source["id"])
    change = {
        "excerpt": "停掉前两组，第三组继续。别开新计算。",
        "forbid": ["compute"],
        "requested_outputs": scope["requested_outputs"] if delegated else [],
        "stop_run_ids": ["cancel", "late"],
    }
    with pytest.raises(ValueError, match="Quote"):
        respond(lab, question, change=dict(change, excerpt="停掉全部"))
    with pytest.raises(ValueError, match="Withdraw only"):
        respond(lab, question, change=dict(change, stop_run_ids=["cancel", "other"]))
    respond(lab, question, change=change)
    lab.runtime.store.resolve_interrupted_work(question["id"], 1, "continue")
    with lab.service.database.session() as session:
        (entry,) = session.get(TaskRow, source["id"]).payload["mandate_changes"]
        event_id = session.get(TaskRow, question["id"]).payload["user_message_event_id"]
        assert entry == {
            **change, "task_id": question["id"],
            "message_event_id": event_id,
        }
        for identity in ("cancel", "late"):
            payload = session.get(CodeRunRow, identity).payload
            assert payload["status"] == ("stopped" if identity == "cancel" else "succeeded")
            assert payload["background_notice"]["message_event_id"] == event_id
        assert session.get(CodeRunRow, "other").payload["status"] == "running"
    for identity in ("late", "keep", "late"):
        _deliver(lab.runtime, lab.owner, rid, context, identity)
    (child,) = lab.submitted
    with lab.service.database.session() as session:
        recipient = session.get(TaskRow, child["id"])
        assert recipient.payload["mandate_changes"] == [entry]
        assert "compute" in effective_limits(session, recipient)
        reads = completed_run_reads(session, rid, child["id"])
        assert [read["run_id"] for read in reads] == ["keep"]
    assert lab.runtime.store.write(child["id"], 1, "progress", {}, status="running")
    work, notices = background_work.snapshot_for_task(lab.service, lab.owner, rid, child["id"], 1)
    assert {item["id"] for item in work} == {"keep"}
    assert not notices
    assert child["parent_id"] == source["id"]


def test_forbidding_new_computation_preserves_existing_runs_and_requested_outputs(action_lab):
    from grammosaic.research.mandates import effective_limits

    lab = action_lab
    source = mandate(lab)
    rid = lab.research["id"]
    with lab.service.database.session() as session:
        session.add(CodeRunRow(
            id="admitted", operation_id="admitted", research_id=rid,
            payload={
                "background": True, "status": "running",
                "task_context": {"task_id": source["id"], "generation": 1},
            },
        ))
        session.commit()
    question = start(lab, "已有计算继续，但不要再开新计算。", parent_id=source["id"])
    respond(lab, question, change={
        "excerpt": "不要再开新计算", "forbid": ["compute"],
        "requested_outputs": saved(lab)["requested_outputs"],
    })
    with lab.service.database.session() as session:
        original = session.get(TaskRow, source["id"])
        assert "compute" in effective_limits(session, original)
        assert session.get(CodeRunRow, "admitted").payload["status"] == "running"
        assert saved(lab)["requested_outputs"] == ["table", "report"]


@pytest.mark.parametrize("delegated", [False, True])
def test_code_stop_is_bound_to_current_work_but_researcher_can_stop_other_runs(
    action_lab, delegated,
):
    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research import code

    lab = action_lab
    rid = lab.research["id"]
    source = mandate(lab) if delegated else start(lab, "检查数据并计算。")
    if not delegated:
        assert lab.runtime.store.write(source["id"], 1, "progress", {}, status="running")
    context = {"task_id": source["id"], "generation": 1}
    if delegated:
        context["delegation_id"] = saved(lab)["id"]
    with lab.service.database.session() as session:
        for identity in ("ours", "other", "handed-off"):
            run = code.CodeRun(
                id=identity, research_id=rid, operation_id=identity, status="queued",
                title="Test", code="pass", language="python", background=True,
                created_at=utc_now_iso(),
            )
            session.add(CodeRunRow(
                id=identity, research_id=rid, operation_id=identity,
                payload={
                    **run.model_dump(mode="json"),
                    "task_context": context if identity != "other" else {
                        "task_id": source["id"], "generation": 2,
                    },
                    **({"delivery_context": {"task_id": "elsewhere", "generation": 1}}
                       if identity == "handed-off" else {}),
                },
            ))
        session.commit()
    for identity in ("other", "handed-off"):
        denied = call(lab, source, "code.stop", run_id=identity)
        assert denied.error.code == "invalid_authorization", denied
        assert code.read_run(lab.service, lab.owner, rid, identity).status == "queued"
    question = start(lab, "停下原计算。", parent_id=source["id"])
    assert lab.runtime.store.write(question["id"], 1, "progress", {}, status="running")
    denied = call(lab, question, "code.stop", run_id="ours")
    assert denied.error.code == "invalid_authorization", denied
    assert code.read_run(lab.service, lab.owner, rid, "ours").status == "queued"
    assert lab.runtime.store.write(question["id"], 1, "result", {}, status="succeeded")
    stopped = call(lab, source, "code.stop", run_id="ours")
    assert stopped.status == "ok", stopped
    assert code.read_run(lab.service, lab.owner, rid, "ours").status == "stopped"
    assert code.stop(lab.service, lab.owner, rid, "other").status == "stopped"


@pytest.mark.parametrize("route", ["follow_up", "reply"])
def test_only_the_follow_up_taking_over_a_paused_mandate_inherits_its_changes(action_lab, route):
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.errors import InvalidAuthorizationError
    from grammosaic.research.mandates import check_operation, current_changes
    from tests.fixtures.inquiry import ok
    from tests.fixtures.research_archives import packed, send

    lab = action_lab
    store = lab.runtime.store
    archive = packed(("main.py", b"print(1)"))
    project = ok(send(lab.a, lab.research["id"], archive))["project"]
    source = mandate(lab)
    quote = "不要再开新计算"
    question = start(lab, quote, parent_id=source["id"])
    respond(lab, question, change={
        "excerpt": quote, "forbid": ["compute"], "requested_outputs": ["table", "report"],
    })
    assert store.write(
        source["id"], 1, "result", {"question": "请说明范围。"}, status="waiting_for_input",
    )
    if route == "follow_up":
        reply = start(lab, "请继续按原范围。", parent_id=source["id"])
    else:
        reply = store.command(
            lab.owner, lab.research["id"], "reply",
            TaskCommand(**op(expected_version=task(lab, source["id"])["version"],
                             reply="请继续按原范围。")),
            task_id=source["id"],
        )

    def check_owner(answer):
        assert saved(lab)["task_id"] == answer["id"]
        assert store.write(answer["id"], answer["generation"], "progress", {}, status="running")
        with pytest.raises(ToolFailure) as denied:
            call(
                lab, answer, "code.execute", title="Attempt a new project run",
                language="python", project={
                    "project_id": project["id"], "revision": project["revision"],
                    "argv": ["python", "main.py"],
                },
            )
        assert denied.value.code == "invalid_authorization"
        with lab.service.database.session() as session:
            owner = session.get(TaskRow, answer["id"])
            (change,) = current_changes(session, owner)
            assert change["task_id"] == question["id"]
            original = session.get(TaskRow, question["id"])
            assert change["message_event_id"] == original.payload["user_message_event_id"]
            with pytest.raises(InvalidAuthorizationError, match="compute"):
                check_operation(session, owner, {"compute"})
            return owner.payload["user_message_event_id"]

    event = check_owner(reply)
    edit = ReplaceUserMessage(**op(event_id=event, text="按原范围，只看现有结果。"))
    revised, _ = replace_message(store, lab.owner, lab.research["id"], edit)
    assert replace_message(store, lab.owner, lab.research["id"], edit)[0]["id"] == revised["id"]
    check_owner(revised)
    independent = start(lab, "另做一次独立试算。", parent_id=source["id"])
    assert not independent.get("delegation_id")
    assert store.write(independent["id"], 1, "progress", {}, status="running")
    assert store.write(independent["id"], 1, "request_scope", {
        "mode": "trial", "target": "独立试算", "products": [], "forbid": [],
    })
    with lab.service.database.session() as session:
        separate = session.get(TaskRow, independent["id"])
        check_operation(session, separate, {"compute"})
        with pytest.raises(InvalidAuthorizationError, match="edit"):
            check_operation(session, separate, {"edit"})
    check_owner(revised)


def test_editing_the_restriction_itself_drops_only_the_withdrawn_change(action_lab):
    from grammosaic.research.mandates import effective_limits

    lab = action_lab
    source = mandate(lab)
    for excerpt, effect in (("不要修改文件", "edit"), ("不要再开新计算", "compute")):
        question = start(lab, excerpt, parent_id=source["id"])
        respond(lab, question, change={
            "excerpt": excerpt, "forbid": [effect], "requested_outputs": ["table", "report"],
        })
    event = saved(lab)["change_source"]["message_event_id"]
    replace_message(
        lab.runtime.store, lab.owner, lab.research["id"],
        ReplaceUserMessage(**op(event_id=event, text="仍可计算。")),
    )
    with lab.service.database.session() as session:
        limits = effective_limits(session, session.get(TaskRow, source["id"]))
        assert "edit" in limits and "compute" not in limits


def test_successive_amendments_on_one_task_preserve_each_restriction_once(action_lab):
    from grammosaic.research.delegations import apply_change
    from grammosaic.research.mandates import effective_limits
    from grammosaic.research.user_messages import preserve_user_request, record_user_message

    lab = action_lab
    source = mandate(lab)
    with lab.service.database.session() as session:
        owner = session.get(TaskRow, source["id"])
        study = lab.service.owned(session, lab.owner, lab.research["id"])
        for restriction, excerpt in (("compute", "不再计算"), ("edit", "不要再修改文件")):
            preserve_user_request(session, owner)
            owner.generation += 1
            record_user_message(session, study, owner, operation_id=restriction, text=excerpt)
            result = {"delivery_change": {
                "excerpt": excerpt, "forbid": [restriction],
                "requested_outputs": ["table", "report"],
            }}
            for _ in range(2):
                apply_change(session, lab.service, study, owner, owner, result)
        session.commit()
    with lab.service.database.session() as session:
        owner = session.get(TaskRow, source["id"])
        first, second = owner.payload["mandate_changes"]
        assert first["message_event_id"] < second["message_event_id"]
        assert {"compute", "edit"} <= effective_limits(session, owner)


def test_ordinary_interruption_keeps_table_and_drops_report_only(action_lab):
    from grammosaic.research.mandates import operating_scope

    lab = action_lab
    source = start(lab, "把两边不同的条目列成一张有名称和语序的表，然后再写一份报告。")
    store = lab.runtime.store
    assert store.write(source["id"], 1, "progress", {}, status="running")
    assert store.write(source["id"], 1, "request_scope", {
        "mode": "research", "target": "语序差异", "products": ["table", "report"], "forbid": [],
    })
    quote = "报告不用写了，只保留对照表。"
    question = start(lab, quote, parent_id=source["id"])
    change = {"excerpt": quote, "requested_outputs": ["table"], "forbid": ["report"]}
    with pytest.raises(ValueError, match="report"):
        respond(lab, question, resolution="fulfilled")
    with pytest.raises(ValueError, match="table"):
        respond(lab, question, change=change, resolution="fulfilled")
    respond(lab, question, change=change)
    with lab.service.database.session() as session:
        row = session.get(TaskRow, source["id"])
        assert row.payload["operation_scope"]["products"] == ["table", "report"]
        assert row.status == "running"
        assert operating_scope(session, row) == {
            "mode": "research", "target": "语序差异", "products": ["table"],
            "latest_change": quote, "unavailable": ["delegate", "report", "report_suggestion"],
        }
