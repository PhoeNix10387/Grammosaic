"""Exercise real task transactions across interruption, rewrite and concurrent editing."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, TaskCommand
from grammosaic.errors import ConflictError
from grammosaic.research import inquiry, judgment_evolution
from grammosaic.research.discussion import discussion_frame
from grammosaic.research.user_messages import latest_research_user_event
from grammosaic.storage import workspace as db
from tests.fixtures.assistant.actions import action_lab, clients, start  # noqa: F401
from tests.fixtures.inquiry import decide, ok, save
from tests.fixtures.workspace import op


@pytest.fixture
def study(action_lab):  # noqa: F811
    lab = action_lab
    lab.store = lab.runtime.store
    lab.rid = lab.research["id"]
    lab.root = f"/api/researches/{lab.rid}"
    return lab


def edit(lab, text="改看整个样本"):
    with lab.store.database.session() as session:
        event = latest_research_user_event(session, lab.rid)
    return ReplaceUserMessage(**op(event_id=event, text=text))


def replace(lab, body=None):
    return replace_message(lab.store, lab.owner, lab.rid, body or edit(lab))[0]


def running(lab, message, **kwargs):
    task = start(lab, message, references=[], **kwargs)
    assert lab.store.write(task["id"], 1, "progress", {}, status="running")
    return {"task_id": task["id"], "generation": 1}


def revise(lab, previous, text, scope, **other):
    return inquiry.save(
        lab.store.service,
        lab.owner,
        lab.rid,
        inquiry.SaveInquiry(
            **op(
                subject_id=previous["id"],
                expected_version=previous["version"],
                content={**previous["content"], "text": text, **other},
            )
        ),
        task_context=scope,
    )


def read_frame(lab, task_id):
    with lab.store.database.session() as session:
        return discussion_frame(session, session.get(db.ResearchRecord, lab.rid), task_id, [])


def test_first_question_is_the_live_event_even_across_recovery(study):
    lab = study
    save(lab.a, lab.root, {"kind": "question", "text": "早先已有的材料"})
    running(lab, "旧的首问", origin="initial_question")
    revised = replace(lab)
    for _ in range(2):
        frame = read_frame(lab, revised["id"])
        assert frame["original_interest"] == "改看整个样本"
        with lab.store.database.session() as session:
            assert inquiry.initial_interest(session, lab.rid).message_event_id == (
                latest_research_user_event(session, lab.rid)
            )
        lab.store.recover()


def test_two_windows_can_replace_one_message_only_once(study):
    lab = study
    q = save(lab.a, lab.root, {"kind": "question", "text": "组内比较"})
    save(lab.a, lab.root, {"kind": "question", "text": "总体比较"})
    original = running(lab, "先看组内", inquiry_id=q["id"])
    requests = [edit(lab, f"改写 {i}") for i in range(2)]

    def submit(request):
        try:
            return replace(lab, request)
        except ConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        values = list(pool.map(submit, requests))
    (winner,) = [item for item in values if item]
    chosen = requests[values.index(winner)]
    assert replace(lab, chosen)["id"] == winner["id"]
    assert not lab.store.write(original["task_id"], 1, "result", {}, status="succeeded")
    assert read_frame(lab, winner["id"])["focus"] == q["id"]
    successor = replace(lab)
    with pytest.raises(ConflictError):
        replace(lab, chosen)
    assert [t.id for t in lab.store.summaries(lab.owner, lab.rid)] == [successor["id"]]


def test_withdrawn_inquiry_version_never_aliases_the_next_edit(study):
    lab = study
    first = save(lab.a, lab.root, {"kind": "question", "text": "形态变化"})
    context = running(lab, "改看人称")
    old = revise(lab, first, "人称对立", context)
    replace(lab)
    live = revise(lab, first, "格标记", None)
    assert live["version"] > old["version"]
    with pytest.raises(ConflictError):
        revise(lab, old, "旧窗口的更改", None)
    history = inquiry.versions(lab.store.service, lab.owner, lab.rid, first["id"])
    assert [v.content.text for v in history] == ["格标记", "形态变化"]


def test_undo_only_inherited_fields_and_dependencies_in_another_windows_edit(study):
    lab = study
    a = save(lab.a, lab.root, {"kind": "question", "text": "原问题"})
    b = save(lab.a, lab.root, {"kind": "question", "text": "组内"})
    c = save(lab.a, lab.root, {"kind": "question", "text": "独立问题"})
    context = running(lab, "改看前缀")
    draft = revise(lab, a, "待撤回的解释", context, related_ids=[b["id"]])
    branch = inquiry.save(
        lab.store.service,
        lab.owner,
        lab.rid,
        inquiry.SaveInquiry(**op(content={"kind": "question", "text": "临时分支"})),
        task_context=context,
    )
    # Another editor adds an independent relation alongside the inherited one.
    revised = revise(lab, draft, draft["content"]["text"], None, related_ids=[b["id"], c["id"]])
    revise(lab, b, "另一窗口更新的组内比较", None, related_ids=[branch["id"], c["id"]])
    replace(lab)
    with lab.store.database.session() as session:
        items = {i.id: i for i in inquiry.current_items(session, lab.rid)}
        assert items.keys() == {a["id"], b["id"], c["id"]}
        restored = items[a["id"]]
        assert restored.content.text == "原问题"
        assert restored.content.related_ids == [c["id"]]
        assert restored.version > revised["version"]
        assert items[b["id"]].content.text == "另一窗口更新的组内比较"
        assert items[b["id"]].content.related_ids == [c["id"]]


def test_withdrawn_branch_does_not_leave_an_application_under_a_missing_question(study):
    lab = study
    q = save(lab.a, lab.root, {"kind": "question", "text": "总体"})
    finding = ok(
        lab.a.post(
            lab.root + "/records",
            json=op(
                record_type="finding",
                judgment_kind="hypothesis",
                title="差异",
                summary="与谱系有关",
                content="还需核查",
                basis="inference",
            ),
        )
    )["id"]
    active = decide(lab.a, lab.root, "apply", question_id=q["id"], record_id=finding)
    context = running(lab, "另开问题")
    branch = inquiry.save(
        lab.store.service,
        lab.owner,
        lab.rid,
        inquiry.SaveInquiry(**op(content={"kind": "question", "text": "临时分支"})),
        task_context=context,
    )
    decide(lab.a, lab.root, "apply", question_id=branch["id"], record_id=finding)
    replace(lab)
    with lab.store.database.session() as session:
        assert [e.id for e in judgment_evolution.changes(session, lab.rid)] == [active["id"]]
        reading = judgment_evolution.reading(
            session, session.get(db.ResearchRecord, lab.rid), q["id"]
        )
        assert [answer.record_id for answer in reading.answers] == [finding]


@pytest.mark.parametrize(
    "point",
    [
        "borrowed",
        "resumed",
        "delivered",
        "restart_and_resume",
        "stopped",
        "interrupted",
        "background",
    ],
)
def test_edit_retires_contaminated_cursor_but_keeps_original_completed_work(
    study, point, monkeypatch
):
    from grammosaic.assistant.tasks.interjections import take_reply
    from grammosaic.assistant.tasks.surrogate_threads import ResearchThreadBinding

    lab = study
    root = save(lab.a, lab.root, {"kind": "question", "text": "原文"})
    parent = running(lab, "研究原样本", inquiry_id=root["id"])
    first = revise(lab, root, "原任务完成的核对", parent)
    thread = ResearchThreadBinding(lab.store.database, lab.owner, lab.rid, **parent, cwd=".")
    assert thread.claim() is None
    thread.save("before-edit")
    thread.lending(True)
    reply = running(lab, "改用另一口径")
    reader = ResearchThreadBinding(lab.store.database, lab.owner, lab.rid, **reply, cwd=".")
    assert reader.claim() == "before-edit"
    reader.save("before-edit", prompt_state={"addresses": {"q": "改用另一口径"}})
    current = 1
    if point != "borrowed":
        assert lab.store.write(
            reply["task_id"],
            1,
            "result",
            {
                "disposition": "answer",
                "text": "另一口径说明",
            },
            status="succeeded",
        )
        assert (
            take_reply(
                lab.store,
                lab.rid,
                parent,
                {
                    "id": reply["task_id"],
                    "generation": 1,
                },
            )["reply"]
            == "另一口径说明"
        )
        thread.lending(False)
        changed = revise(lab, first, "原任务采纳了将被替换的意见", parent)
        if point == "stopped":
            tid = parent["task_id"]
            lab.store.command(
                lab.owner,
                lab.rid,
                "stop",
                TaskCommand(
                    **op(expected_version=lab.store.get(lab.owner, lab.rid, tid)["version"])
                ),
                tid,
            )
        if point in ("restart_and_resume", "interrupted"):
            lab.store.recover()
        if point == "restart_and_resume":
            tid = parent["task_id"]
            interrupted = lab.store.get(lab.owner, lab.rid, tid)
            resumed = lab.store.command(
                lab.owner,
                lab.rid,
                "continue",
                TaskCommand(**op(expected_version=interrupted["version"])),
                tid,
            )
            current = resumed["generation"]
            assert lab.store.write(tid, current, "progress", {}, status="running")
            revise(lab, changed, "恢复后仍沿用追问的意见", {**parent, "generation": current})
        if point in ("delivered", "restart_and_resume"):
            assert lab.store.write(
                parent["task_id"],
                current,
                "result",
                {
                    "disposition": "answer",
                    "text": "基于改写前追问的结论",
                },
                status="succeeded",
            )

    owner = parent["task_id"]
    if point == "background":
        with lab.store.database.session() as session:
            row = session.get(db.TaskRow, owner)
            row.status = "succeeded"
            child = lab.actions._continue(
                session,
                lab.store.service.owned(session, lab.owner, lab.rid),
                row,
                lab.owner,
                "完成刚才追问引起的计算",
                resources=row.payload["resources"],
                continuation_reason="background_work",
            )
            session.commit()
        assert lab.store.write(child, 1, "result", {"text": "待撤回"}, status="succeeded")
    cancelled = []
    monkeypatch.setattr(
        lab.runtime, "cancel", lambda tid, *, generation=None: cancelled.append((tid, generation))
    )
    response = lab.a.post(lab.root + "/messages/replace", json=edit(lab).model_dump(mode="json"))
    assert response.status_code == 202, response.text
    replacement = response.json()
    assert (reply["task_id"], None) in cancelled
    assert [g for tid, g in cancelled if tid == owner] == (
        [1] if point in ("borrowed", "resumed") else []
    )
    if point == "background":
        assert child not in {r.id for r in lab.store.summaries(lab.owner, lab.rid)}
    if point in ("stopped", "interrupted"):
        assert lab.store.get(lab.owner, lab.rid, owner)["status"] == point
        with lab.store.database.session() as session:
            (item,) = inquiry.current_items(session, lab.rid)
            assert item.model_dump(mode="json") == first
        return
    assert replacement["interrupted_work"] == {"task_id": owner, "generation": current + 1}
    assert not lab.store.write(owner, current, "result", {"text": "迟到"}, status="succeeded")
    reader.save("late")
    thread.save("late")
    assert lab.store.write(owner, current + 1, "progress", {}, status="running")
    fresh = ResearchThreadBinding(
        lab.store.database, lab.owner, lab.rid, owner, current + 1, cwd="."
    )
    assert fresh.claim() is None and not fresh.prompt_state
    assert lab.store.get(lab.owner, lab.rid, owner).get("result") is None
    assert not any(e["kind"] == "result" for e in lab.store.events(lab.owner, lab.rid, owner))
    with lab.store.database.session() as session:
        (item,) = inquiry.current_items(session, lab.rid)
        assert item.model_dump(mode="json") == first


def test_restart_counts_paid_steps_of_withdrawn_turn_without_readmitting_text(study):
    from grammosaic.assistant.tasks.usage import ResearchUsage
    from scripts.check.assistant_cost import read_tasks

    lab = study
    old = running(lab, "撤回的请求")
    assert lab.store.write(
        old["task_id"],
        1,
        "model_completed",
        {
            "call_id": "already-counted",
            "metrics": {
                "codex_thread_id": "old",
                "codex_resumed": False,
                "codex_thread_usage": {
                    "input_tokens": 100,
                    "cached_input_tokens": 40,
                    "output_tokens": 10,
                },
            },
        },
    )
    replacement = replace(lab)
    report = ResearchUsage(lab.store.database)
    assert report.total(lab.rid) == (100, False)
    lab.store.late_audit(
        old["task_id"],
        1,
        "model_completed",
        {
            "call_id": "late-step",
            "response": {"text": "不能交付"},
            "metrics": {
                "codex_thread_id": "late",
                "codex_resumed": False,
                "codex_thread_usage": {
                    "input_tokens": 200,
                    "cached_input_tokens": 40,
                    "output_tokens": 10,
                },
            },
        },
    )
    assert report.total(lab.rid) == (300, False)
    with lab.store.database.session() as session:
        dbapi = session.connection().connection.driver_connection
        stats = read_tasks(dbapi, [])[old["task_id"] + "/1"]
        assert stats["codex_weighted_tokens"] == 300
        assert not stats.get("deliveries")
    assert [t.id for t in lab.store.summaries(lab.owner, lab.rid)] == [replacement["id"]]


def test_pause_recover_continue_and_edit_second_real_input_preserve_first_message(study):
    lab = study
    first = running(lab, "首问", origin="initial_question")
    identity = first["task_id"]
    q = inquiry.save(
        lab.store.service,
        lab.owner,
        lab.rid,
        inquiry.SaveInquiry(**op(content={"kind": "question", "text": "先前的决定"})),
        task_context=first,
    )

    def command(action, reply=""):
        version = lab.store.get(lab.owner, lab.rid, identity)["version"]
        return lab.store.command(
            lab.owner,
            lab.rid,
            action,
            TaskCommand(**op(expected_version=version, reply=reply)),
            identity,
        )

    command("stop")
    assert read_frame(lab, identity)["original_interest"] == "首问"
    resumed = command("continue")
    lab.store.recover()
    assert not lab.store.write(identity, resumed["generation"], "result", {}, status="succeeded")
    later = command("reply", "后补的原话")
    assert lab.store.write(identity, later["generation"], "progress", {}, status="running")
    revise(lab, q, "后补的修改", {"task_id": identity, "generation": later["generation"]})
    successor = replace(lab)
    assert successor["parent_id"] == identity
    assert lab.store.get(lab.owner, lab.rid, identity)["question"] == "首问"
    frame = read_frame(lab, successor["id"])
    assert frame["original_interest"] == "首问"
    assert [item["text"] for item in frame["questions"]] == ["先前的决定"]


def test_restart_between_completion_and_edit_does_not_activate_old_work(study):
    from grammosaic.assistant.tasks.code_continuation import after_turn, recover_notices
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research.code import CodeRun

    lab = study
    sent = StartTask(
        **op(
            expected_version=lab.store.service.get(lab.owner, lab.rid)["version"],
            question="保存原表后等我核对",
        )
    )
    first = lab.store.command(lab.owner, lab.rid, "start", sent)
    origin = {"task_id": first["id"], "generation": 1}
    assert lab.store.write(first["id"], 1, "progress", {}, status="running")
    run = CodeRun(
        id="completed-first",
        operation_id="operation-first",
        research_id=lab.rid,
        title="已完成的核对",
        language="python",
        code="pass",
        status="succeeded",
        background=True,
        created_at=utc_now_iso(),
    )
    with lab.store.database.session() as session:
        session.add(
            db.CodeRunRow(
                id=run.id,
                operation_id=run.operation_id,
                research_id=lab.rid,
                payload={**run.model_dump(mode="json"), "task_context": origin},
            )
        )
        session.commit()
    assert lab.store.write(
        first["id"],
        1,
        "result",
        {
            "text": "待核对",
            "disposition": "wait_background",
            "delivery": {
                "status": "partial",
                "items": [
                    {"id": "pending:" + run.id, "description": "核对", "state": "blocked"},
                ],
            },
        },
        status="succeeded",
    )
    recover_notices(lab.runtime)
    lab.store.recover()
    with lab.store.database.session() as session:
        notice = session.get(db.CodeRunRow, run.id).payload["continuation_task_id"]
        assert session.get(db.TaskRow, notice).status == "queued"
    new = replace(lab)
    with pytest.raises(ConflictError):
        lab.store.command(lab.owner, lab.rid, "start", sent)
    assert not lab.store.write(notice, 1, "result", {"text": "旧结果"}, status="succeeded")
    recover_notices(lab.runtime)
    lab.store.recover()
    after_turn(lab.runtime, lab.owner, lab.rid, first["id"], 1)
    assert not lab.submitted
    assert [task.id for task in lab.store.summaries(lab.owner, lab.rid)] == [new["id"]]
    with lab.store.database.session() as session:
        assert session.get(db.CodeRunRow, run.id) is None


def comparison(q):
    return dict(
        kind="comparison",
        name="分组敏感性",
        question_id=q["id"],
        reason="核对稳健性",
        target="语言比例",
        baseline=dict(label="总体"),
        alternatives=[dict(label="另一分组", changes={"groups": "按语系分层"})],
    )


def test_rewrite_replays_independent_comparison_edits_on_the_original_version(study):
    lab = study
    q = save(lab.a, lab.root, {"kind": "question", "text": "是否同类？"})
    initial = save(lab.a, lab.root, comparison(q))
    other = save(lab.a, lab.root, comparison(q))
    context = running(lab, "暂时调整方案")
    draft = inquiry.save(
        lab.store.service,
        lab.owner,
        lab.rid,
        inquiry.SaveInquiry(
            **op(
                subject_id=initial["id"],
                expected_version=1,
                content={
                    **comparison(q),
                    "name": "临时名称",
                    "alternatives": [
                        *comparison(q)["alternatives"],
                        {"label": "临时备选"},
                    ],
                },
            )
        ),
        task_context=context,
    )
    later = save(
        lab.a,
        lab.root,
        {
            **draft["content"],
            "alternatives": [
                {**draft["content"]["alternatives"][0], "limitation": "只有一个语系可比较"},
                draft["content"]["alternatives"][1],
                {"label": "独立备选", "changes": {"weights": "各地区等权"}},
            ],
        },
        draft,
    )
    replace(lab)
    with lab.store.database.session() as session:
        items = {i.id: i for i in inquiry.current_items(session, lab.rid)}
        assert items[other["id"]].model_dump(mode="json") == other
        current = items[initial["id"]]
        assert current.version > later["version"] and current.compared_question_version == 1
        assert current.content.name == initial["content"]["name"]
        assert [c.label for c in current.content.alternatives] == ["另一分组", "独立备选"]
        assert current.content.alternatives[0].limitation == "只有一个语系可比较"


def test_rewrite_keeps_the_version_of_the_researchers_new_comparison_question(study):
    lab = study
    first, second, third = [
        save(lab.a, lab.root, {"kind": "question", "text": text})
        for text in ("语序是否相近？", "是否同源？", "是否相邻？")
    ]
    for question in (second, third):
        save(lab.a, lab.root, {**question["content"], "text": "限定地区后再比较"}, question)
    initial = save(lab.a, lab.root, comparison(first))
    context = running(lab, "临时切换比较对象")
    draft = inquiry.save(
        lab.store.service, lab.owner, lab.rid,
        inquiry.SaveInquiry(
            **op(subject_id=initial["id"], expected_version=1, content=comparison(second))
        ),
        task_context=context,
    )
    saved = save(lab.a, lab.root, comparison(third), draft)
    assert saved["compared_question_version"] == draft["compared_question_version"] == 2
    replace(lab)
    with lab.store.database.session() as session:
        items = {i.id: i for i in inquiry.current_items(session, lab.rid)}
        assert items[initial["id"]].model_dump(mode="json") == saved


@pytest.mark.parametrize("dependency", ["question_version", "baseline", "alternative"])
def test_rewrite_cannot_orphan_an_independently_saved_comparison(study, dependency):
    from grammosaic.research import code

    lab = study
    q = save(lab.a, lab.root, {"kind": "question", "text": "是否同类？"})
    context = running(lab, "核对分组")
    plan = comparison(q)
    if dependency == "question_version":
        revise(lab, q, "限定语系后是否同类？", context)
    else:
        run = code.execute(
            lab.store.service,
            lab.owner,
            lab.rid,
            code.CodeCommand(
                **op(
                    title="对照数据",
                    language="python",
                    code="open('outputs/data.csv', 'w').write('key,n\\na,1\\nb,2\\n')",
                )
            ),
            task_context=context,
        )
        assert run.status == "succeeded", run.error
        case = plan["baseline"] if dependency == "baseline" else plan["alternatives"][0]
        case["sources"] = [dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[1])]
    saved = save(lab.a, lab.root, plan)
    response = lab.a.post(lab.root + "/messages/replace", json=edit(lab).model_dump(mode="json"))
    assert response.status_code == 409 and plan["name"] in response.text, response.text
    assert lab.store.get(lab.owner, lab.rid, context["task_id"])["status"] == "running"
    with lab.store.database.session() as session:
        items = {i.id: i for i in inquiry.current_items(session, lab.rid)}
        assert items[saved["id"]].model_dump(mode="json") == saved
        if dependency == "question_version":
            assert items[q["id"]].version == 2
        else:
            assert session.get(db.CodeRunRow, run.id)
