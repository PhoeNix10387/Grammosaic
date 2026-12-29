"""Delayed results retain the original mandate and later applicable qualifications."""

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage
from grammosaic.research.task_history import HistoryRead, read_history
from grammosaic.storage.workspace import ResearchRecord, TaskRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import task
from tests.fixtures.assistant.discussion import Discussion, context
from tests.fixtures.inquiry import save
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def _background(log, source):
    lab = log.lab
    with lab.runtime.store.database.session() as session:
        research = session.get(ResearchRecord, lab.research["id"])
        original = session.get(TaskRow, source)
        identity = lab.actions._continue(
            session, research, original, lab.owner, "A frozen run completed.",
            resources=lab.runtime.store.resources(), continuation_reason="background_work",
        )
        session.commit()
    return log.run(task(lab, identity))


def _read(lab, current, link):
    assert link["tool"] == "research.history"
    return read_history(
        lab.service, lab.owner, lab.research["id"], HistoryRead(**link["arguments"]),
        current_task_id=current,
    )


def test_late_result_recovers_same_question_correction_after_cursor_was_taken(action_lab):
    lab = action_lab
    log = Discussion(lab)
    first, other = [
        save(lab.a, lab.root, dict(kind="question", text=t))["id"]
        for t in ("哪些记录可以比较？", "另一个独立的问题")
    ]
    original = log.ask("使用原先的分母", inquiry_id=first)
    followup = log.ask("改为仅计有明确材料的条目", parent_id=original)
    log.ask("另一问题不能挪到这里", parent_id=original, inquiry_id=other)
    log.ask("同题的分类也要复核", inquiry_id=first)
    log.ask("把最新的一句撤回", parent_id=followup)
    rid, store = lab.research["id"], lab.runtime.store
    message = next(
        t.editable_message for t in store.summaries(lab.owner, rid) if t.editable_message
    )
    replacement, _ = replace_message(
        store, lab.owner, rid,
        ReplaceUserMessage(**op(event_id=message.event_id, text="只对照已有结果")),
    )
    log.run(replacement)
    resumed = _background(log, original)
    assert log.threads[-1] is None
    frame = context(log.requests[-1])
    current = frame["current_request"]
    items = current["later_researcher_remarks"]["messages"]
    assert [r["text"] for r in items] == [
        "改为仅计有明确材料的条目", "同题的分类也要复核", "只对照已有结果"
    ]
    assert frame["delegated_request"]["text"] == "使用原先的分母"
    assert current["original_message"] is None
    assert "另一问题不能挪到这里" not in log.body(-1)
    assert "把最新的一句撤回" not in log.body(-1)
    for item in items:
        assert "references" not in item
        assert _read(lab, resumed, item["read"])["items"][0]["text"] == item["text"]
    with store.database.session() as session:
        assert "later_remarks" not in session.get(TaskRow, resumed).payload["session_context"]


def test_unassigned_background_scope_only_follows_visible_reply_chain(action_lab):
    lab = action_lab
    log = Discussion(lab)
    original = log.ask("按旧标准")
    branch = log.ask("请改为只看本地使用", parent_id=original)
    log.ask("同一个要求", parent_id=branch)
    log.ask("平行分析无关")
    resumed = _background(log, original)
    first = context(log.requests[-1])["current_request"]["later_researcher_remarks"]
    assert [r["text"] for r in first["messages"]] == ["请改为只看本地使用", "同一个要求"]
    log.ask("同一个要求", parent_id=resumed)
    _background(log, resumed)
    second = context(log.requests[-1])["current_request"]["later_researcher_remarks"]
    assert [r["text"] for r in second["messages"]] == [
        "请改为只看本地使用", "同一个要求", "同一个要求"
    ]
    assert len({r["event_id"] for r in second["messages"]}) == 3


def test_long_intervening_dialogue_is_bounded_and_paged_by_actual_event(action_lab):
    lab = action_lab
    log = Discussion(lab)
    question = save(lab.a, lab.root, dict(kind="question", text="分母"))["id"]
    original = log.ask("先看原表。", inquiry_id=question)
    later = original
    words = [str(i) + "核对" * 265 for i in range(10)]
    for word in words:
        later = log.ask(word, parent_id=later)
    resumed = _background(log, original)
    remarks = context(log.requests[-1])["current_request"]["later_researcher_remarks"]
    assert remarks["omitted"] == 2
    messages = remarks["messages"]
    assert [r["excerpt"][0] for r in messages] == list("01456789")
    assert sum(len(r["excerpt"]) for r in messages) <= 2000
    log.ask("这条不应出现在已经开始的接续中", inquiry_id=question)
    history = _read(lab, resumed, remarks["read_more"])
    assert [r["text"] for r in history["items"]] == words[2:4]
    assert all(r["historical_context_only"] for r in history["items"])
    full = {"tool": "research.history", "arguments": {"followups_only": True}}
    assert [r["text"] for r in _read(lab, resumed, full)["items"]] == words
