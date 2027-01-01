"""A suggestion is a draft. A research question and its judgments belong to the discussion."""

import json
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskOut
from grammosaic.research import inquiry, judgment_decisions, judgment_evolution
from grammosaic.research.discussion import DiscussionUpdate
from grammosaic.research.judgment_state import DecideJudgment
from grammosaic.research.user_messages import bound_user_message, read_user_message
from grammosaic.research.workbench.state import CreateResearch
from grammosaic.storage import workspace as db
from tests.fixtures.assistant.native import current_frame, response, tool_receipts
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def operation(**values):
    return {"operation_id": str(uuid4()), **values}


def claim(text, scope="current"):
    return dict(
        text=text,
        basis="inference",
        scope_basis=scope,
        qualification="只针对现有资料。",
        evidence_refs=[],
    )


@pytest.fixture
def study(tools):
    service = tools.service
    rid = service.command("alice", "create", CreateResearch(**operation(question="形态变化")))["id"]
    runtime = AssistantRuntime(service, tools.config)

    def start(message, **kwargs):
        version = service.get("alice", rid)["version"]
        return runtime.store.command(
            "alice",
            rid,
            "start",
            StartTask(**operation(question=message, expected_version=version, **kwargs)),
        )

    def answer(
        message, update=None, *, claims=(), steps=(), repair=None, on_read=None,
        read_judgments=None, **kwargs,
    ):
        frames = []
        task = start(message, **kwargs)
        scope = dict(mode="research", target=message, products=[], forbid=[]) if update else None

        class Client:
            requested = False

            async def respond(self, **values):
                if read_judgments and not self.requested:
                    self.requested = True
                    return response({"step": {
                        "kind": "tool", "name": "workspace.read",
                        "arguments": {"part": "judgments", "question_id": read_judgments},
                    }}, scope=scope), {}
                if read_judgments:
                    reading = list(tool_receipts(values["input"]))[-1]["data"]["judgments"]
                    assert reading["question_id"] == read_judgments
                if frames and repair is not None:
                    assert len(frames) == 1
                    assert [t["name"] for t in values["tools"]] == ["repair_direction"]
                    receipt = list(tool_receipts(values["input"]))[-1]
                    assert receipt["status"] == "reply_held"
                    frames.append(receipt)
                    patch = repair(receipt) if callable(repair) else repair
                    return {"output": [{
                        "type": "function_call", "name": "repair_direction",
                        "call_id": "link-repair", "arguments": json.dumps(patch),
                    }]}, {}
                frames.append(current_frame(values["input"]))
                assert len(frames) == 1
                if on_read:
                    on_read(frames[0])
                return response(
                    {
                        "step": {
                            "kind": "finish",
                            "text": "这是对当前问题的说明。",
                            "disposition": "answer",
                            "direction": update,
                            "next_steps": list(steps),
                            "report": {"claims": list(claims)} if claims else None,
                        }
                    },
                    scope=None if self.requested else scope,
                ), {}

            async def close(self):
                pass

        runtime.client_factory = Client
        runtime._execute("alice", rid, task)
        saved = TaskOut.model_validate(runtime.store.get("alice", rid, task["id"]))
        assert saved.status == "succeeded", saved.error
        assert len(frames) == (2 if repair is not None else 1)
        return saved, frames[0]

    try:
        yield service, rid, runtime.store, start, answer
    finally:
        runtime.close()


def test_clarify_during_pause_from_edited_advice_without_extra_steps(study):
    service, rid, store, _, answer = study
    idea = {
        "title": "检查覆盖",
        "reason": "定义可能不同。",
        "consequence": "决定是否适合比较。",
        "message": "先查共同样本和分组分布。",
        "references": [],
    }
    first, _ = answer(
        "我想研究形态变化。",
        {"action": "open", "text": "标记是否减少？"},
        origin="initial_question",
        steps=[idea],
    )
    q = first.result.direction
    assert q and q.version == 1
    text = "先别算。我关心的是仍有前缀但人称对立消失。"
    clarified, frame = answer(
        text,
        {
            "action": "clarify",
            "text": "人称对立是否消失？",
            "clarification": "有无前缀只能筛选，无法说明对立的消失。",
        },
        parent_id=first.id,
        recommendation_index=0,
    )
    selection = frame["selected_recommendation"]
    assert selection["historical_context_only"]
    assert (
        next(
            e
            for e in frame["recent_conversation"]
            if e["event_id"] == selection["suggestion_from_event"]
        )["next_steps"][0]
        == idea
    )
    assert frame["inquiry"]["focus"] == q.id
    assert clarified.result.direction.version == 2
    assert clarified.result.direction.id == q.id
    with service.database.session() as session:
        (current,) = inquiry.current_items(session, rid)
        assert current.origin.task_id == clarified.id
        row = session.get(db.TaskRow, clarified.id)
        assert current.origin.message_event_id == row.payload["user_message_event_id"]
        assert read_user_message(session, row).text == text
        assert current.content.uses == []
    again, frame = answer("只说思路。", parent_id=clarified.id)
    assert frame["inquiry"]["questions"][0]["clarification"] == current.clarification
    assert again.result.direction == clarified.result.direction
    assert len(store.list("alice", rid)) == 3


def test_turn_progress_uses_committed_facts_and_preserves_claim_addresses(study):
    from sqlalchemy import select

    service, rid, store, _, answer = study
    first, _ = answer("研究语序。", {"action": "open", "text": "两项次序有什么关系？"})
    assert not first.result.discussion_only
    focus = {"action": "focus", "question_id": first.result.direction.id}
    notice = dict(claim("地图已高亮所选语言。"), basis="operation")
    read, _ = answer("再说一次。", focus, claims=[notice])
    assert read.result.discussion_only
    changed, _ = answer(
        "分别看两种次序。",
        dict(focus, judgments=[
            {"action": "apply", "finding": "claim:2", "reason": "比较两组分布。"}
        ]),
        claims=[notice, dict(claim("这两组的分布不同。"), basis="program_fact")],
    )
    assert not changed.result.discussion_only
    assert not changed.result.direction_notice
    with service.database.session() as session:
        graph = inquiry.overview(session, session.get(db.ResearchRecord, rid))
        assert [f.id for f in graph.findings] == [f"task:{changed.id}:claim:1"]
        for task in (first, read, changed):
            event = session.scalar(select(db.EventRow.payload).where(
                db.EventRow.task_id == task.id, db.EventRow.payload["kind"].as_string() == "result",
            ))
            assert event["data"]["discussion_only"] == task.result.discussion_only
    reopened = {t.id: t.result for t in store.summaries("alice", rid)}
    assert reopened[read.id].discussion_only and not reopened[changed.id].discussion_only


def test_findings_from_same_finish_can_be_revised_but_not_overwrite_an_expert(study):
    service, rid, _, _, answer = study
    opening, _ = answer(
        "我想研究接触。",
        {
            "action": "open",
            "text": "两类语言的差异是否稳定？",
            "judgments": [{"action": "apply", "finding": "claim:1", "reason": "比较样本比例。"}],
        },
        claims=[claim("总体差异很大。")],
    )
    assert not opening.result.direction_notice
    assert not opening.result.discussion_only
    qid = opening.result.direction.id
    original = f"task:{opening.id}:claim:0"
    second, frame = answer(
        "分地区后两组相反。",
        {
            "action": "focus",
            "judgments": [
                {
                    "action": "revise",
                    "previous": original,
                    "finding": "claim:1",
                    "reason": "总体掩盖了地区组成差异。",
                }
            ],
        },
        claims=[claim("样本内的方向取决于怎样分组。")],
        parent_id=opening.id,
    )
    assert frame["inquiry"]["findings"][0]["id"] == original
    assert not second.result.direction_notice
    with service.database.session() as session:
        one, two = judgment_evolution.changes(session, rid)
        assert two.decision.previous_id == one.id
        assert two.decision.resulting_record_id == f"task:{second.id}:claim:0"
    record = two.decision.resulting_record_id
    expert = judgment_decisions.save(
        service,
        "alice",
        rid,
        DecideJudgment(
            **operation(
                decision={
                    "kind": "retain",
                    "question_id": qid,
                    "previous_id": two.id,
                    "record_id": record,
                },
                reason="保留我的总体和组内比较。",
            )
        ),
    )
    dissent, frame = answer(
        "你是否有不同意见？",
        {
            "action": "focus",
            "judgments": [{"action": "challenge", "previous": record, "reason": "资料还需核查。"}],
        },
        parent_id=second.id,
    )
    assert frame["inquiry"]["findings"][0]["by"] == "user"
    assert not dissent.result.direction_notice
    refused, frame = answer(
        "请解释你的看法。",
        {
            "action": "focus",
            "judgments": [{"action": "withdraw", "previous": record, "reason": "有分歧。"}],
        },
        parent_id=dissent.id,
    )
    assert frame["inquiry"]["findings"][0]["by"] == "user"
    assert "研究者" in refused.result.direction_notice
    assert refused.result.text
    with service.database.session() as session:
        events = judgment_evolution.changes(session, rid)
        assert events[-1].decision.kind == "challenge"
        assert events[-1].decision.previous_id == expert.id
        assert len(events) == 4


def test_revisiting_question_uses_only_selected_focus_and_never_opens_all_options(study):
    service, rid, _, _, answer = study
    first, _ = answer("我关心领属。", {"action": "open", "text": "哪些语言存在领属分化？"})
    one = first.result.direction.id
    second, _ = answer(
        "另一个问题是这些语言的社会制度。",
        {"action": "branch", "text": "亲属制度有什么差异？"},
        parent_id=first.id,
    )
    two = second.result.direction.id
    third, frame = answer("先谈最初的问题。", inquiry_id=one, parent_id=second.id)
    assert third.result.direction.id == frame["inquiry"]["focus"] == one != two
    assert len(frame["inquiry"]["questions"]) == 2
    with service.database.session() as s:
        main, branch = inquiry.current_items(s, rid)
        assert branch.content.related_ids == [main.id]
    fourth, _ = answer(
        "请回到社会制度，不再计算。", {"action": "focus", "question_id": two}, parent_id=third.id
    )
    assert fourth.result.direction == second.result.direction
    last, frame = answer("现在能说什么？", parent_id=fourth.id)
    assert frame["inquiry"]["focus"] == last.result.direction.id == two
    with service.database.session() as s:
        assert len(inquiry.current_items(s, rid)) == 2


def test_reporting_an_expert_decision_never_transfers_authority_to_another_use(study):
    service, rid, _, _, answer = study
    choice = "第一题只看有直接记录的语言"
    first, _ = answer(
        choice,
        {"action": "open", "text": "总体有哪些记录？", "judgments": [
            {"action": "apply", "finding": "claim:1", "reason": "限定分母。",
             "instruction": choice},
        ]},
        claims=[dict(claim(choice), basis="researcher_decision")],
    )
    second, _ = answer(
        "能否用这个口径研究组内差异？",
        {"action": "branch", "text": "组内如何比较？", "judgments": [
            {"action": "apply", "finding": f"task:{first.id}:claim:0",
             "reason": "将第一题口径作为备选。"},
        ]}, parent_id=first.id,
    )
    with service.database.session() as session:
        graph = inquiry.overview(session, session.get(db.ResearchRecord, rid))
        (finding,) = graph.findings
        assert finding.basis == "researcher_decision"
        assert {p.question_id: p.researcher_confirmed for p in finding.positions} == {
            first.result.direction.id: True, second.result.direction.id: False,
        }


def test_choosing_an_existing_alternative_confirms_it_without_resetting_its_limits(study):
    service, rid, _, _, answer = study
    first, _ = answer(
        "有哪些解释？",
        {"action": "open", "text": "分布差异从何而来？", "judgments": [
            {"action": "apply", "finding": "claim:1", "reason": "接触解释。"},
            {"action": "apply", "finding": "claim:2", "reason": "共同来源解释。"},
        ]},
        claims=[claim("接触。"), claim("共同来源。")],
    )
    old, other = [f"task:{first.id}:claim:{i}" for i in range(2)]
    limit = "仅限有历史记录的群体。"
    narrowed, _ = answer(
        "后一种解释有什么限制？",
        {"action": "focus", "judgments": [
            {"action": "narrow", "previous": other, "reason": limit},
        ]}, parent_id=first.id,
    )
    choice = "用共同来源解释替换接触解释"
    chosen, _ = answer(
        choice,
        {"action": "focus", "judgments": [
            {"action": "revise", "previous": old, "finding": other,
             "reason": "采用第二种解释。", "instruction": choice},
        ]}, parent_id=narrowed.id,
    )
    with service.database.session() as session:
        question_id = first.result.direction.id
        study = session.get(db.ResearchRecord, rid)
        view = judgment_evolution.reading(session, study, question_id, "changes")
        uses = {a.record_id: a for a in view.answers}
        assert uses[old].status == "history" and not uses[old].researcher_confirmed
        use = uses[other]
        assert use.status == "current" and use.researcher_confirmed
        assert use.scope_limit == limit and use.scope_basis == "frozen"
        assert use.origin.task_id == narrowed.id and use.finding_origin.task_id == first.id
        assert view.changes[-1].origin.task_id == chosen.id
        assert view.changes[-1].instruction == choice


def test_organization_and_scoped_researcher_decisions_keep_the_original_author(study):
    service, rid, _, _, answer = study
    first, _ = answer(
        "这两项次序有联系吗？",
        {"action": "open", "text": "总体的联系如何？", "judgments": [
            {"action": "apply", "finding": "claim:1", "reason": "比较样本内计数。"},
            {"action": "apply", "finding": "claim:2", "reason": "一种可能的解释。"},
        ]},
        claims=[
            dict(claim("同侧多于异侧。", "frozen"), basis="program_fact"),
            claim("共同来源可能影响观察。"),
        ],
    )
    original = f"task:{first.id}:claim:1"
    second, _ = answer(
        "同一语系内部呢？",
        {"action": "branch", "text": "同一语系内有联系吗？", "judgments": [
            {"action": "apply", "finding": original, "reason": "检验共同来源这一解释。"},
        ]}, parent_id=first.id,
    )
    left, right = first.result.direction.id, second.result.direction.id

    def positions():
        with service.database.session() as session:
            graph = inquiry.overview(session, session.get(db.ResearchRecord, rid))
            found = {f.id: f for f in graph.findings}
            factual = found[f"task:{first.id}:claim:0"]
            assert factual.basis == "program_fact" and factual.positions[0].scope_basis == "frozen"
            item = found[original]
            assert item.basis == "inference" and item.origin.task_id == first.id
            return {p.question_id: p for p in item.positions}

    initial = positions()
    assert set(initial) == {left, right}
    assert not any(p.researcher_confirmed for p in initial.values())
    organized, frame = answer("整理一下两题的依据。", {"action": "focus"}, parent_id=second.id)
    assert positions() == initial
    assert frame["inquiry"]["findings"][0]["by"] == "assistant"
    instruction = "只在系内比较中采纳这个解释"
    accepted, _ = answer(
        instruction + "，总体问题保持原样。",
        {"action": "focus", "judgments": [
            {"action": "retain", "previous": original, "reason": "系内比较的解释。",
             "instruction": instruction},
        ]}, parent_id=organized.id,
    )
    after = positions()
    assert after[left] == initial[left] and after[right].researcher_confirmed
    assert after[right].origin.actor == "assistant" and after[right].origin.task_id == accepted.id
    denied, frame = answer(
        "前面我怎么说的？",
        {"action": "focus", "judgments": [
            {"action": "withdraw", "previous": original, "reason": "旧话不授权本轮。",
             "instruction": instruction},
        ]}, parent_id=accepted.id,
    )
    assert "本轮" in denied.result.direction_notice and positions() == after
    (use,) = frame["inquiry"]["findings"]
    assert use["by"] == "user" and use["proposed_by"] == "assistant"
    correction = "仅限有对照的语系"
    corrected, _ = answer(
        "更正系内问题，" + correction + "。",
        {"action": "focus", "judgments": [
            {"action": "narrow", "previous": original, "reason": correction,
             "instruction": correction},
        ]}, parent_id=denied.id,
    )
    narrowed = positions()
    assert narrowed[left] == initial[left] and narrowed[right].scope_limit == correction
    with service.database.session() as session:
        study = session.get(db.ResearchRecord, rid)
        view = judgment_evolution.reading(session, study, right, "changes")
        (finding,) = view.answers
        assert finding.finding_origin.task_id == first.id and finding.basis == "inference"
        assert view.changes[-1].instruction == correction
        assert view.changes[-1].origin.task_id == corrected.id
        assert view.changes[-1].origin.message_event_id
    removed, _ = answer(
        "撤回系内问题的解释。",
        {"action": "focus", "judgments": [
            {"action": "withdraw", "previous": original, "reason": "研究者撤回。",
             "instruction": "撤回系内问题的解释"},
        ]}, parent_id=corrected.id,
    )
    assert positions() == {left: initial[left]}
    refused, _ = answer(
        "回顾旧答复。",
        {"action": "focus", "judgments": [
            {"action": "apply", "finding": original, "reason": "仅需回看。"},
        ]}, parent_id=removed.id,
    )
    assert "撤回" in refused.result.direction_notice and positions() == {left: initial[left]}


def test_invalid_attachment_preserves_clarification_and_renaming_does_not_reapply_it(study):
    service, rid, _, _, answer = study
    first, _ = answer("考虑前缀。", {"action": "open", "text": "前缀是否消失？"})
    updated, _ = answer(
        "我更关心对立。",
        {
            "action": "clarify",
            "text": "对立是否消失？",
            "clarification": "不以标记有无代替对立变化。",
            "analysis": {"analysis_id": "absent", "purpose": "筛选材料。"},
            "judgments": [
                {"action": "apply", "finding": "claim:1", "reason": "描述初步观察。"},
                {"action": "apply", "finding": "claim:2", "reason": "另一项观察。"},
            ],
        },
        claims=[claim("原表只能筛选。")],
        repair={},
        parent_id=first.id,
    )
    link = updated.result.direction
    assert link.version == 2 and link.id == first.result.direction.id
    assert (
        "未关联" in updated.result.direction_notice and "未更新" in updated.result.direction_notice
    )
    with service.database.session() as s:
        (saved,) = judgment_evolution.changes(s, rid)
        assert saved.decision.record_id == f"task:{updated.id}:claim:0"
        (subject,) = inquiry.current_items(s, rid)
        assert subject.content.uses == []
    inquiry.save(
        service,
        "alice",
        rid,
        inquiry.SaveInquiry(
            **operation(
                subject_id=link.id,
                expected_version=2,
                content={"kind": "question", "text": "人称对立的消失"},
            )
        ),
    )
    later, frame = answer("这说的是哪种变化？", parent_id=updated.id)
    assert frame["inquiry"]["questions"][0]["clarification"] == subject.clarification
    assert later.result.direction.version == 3
    with service.database.session() as s:
        (q,) = inquiry.current_items(s, rid)
        assert q.clarification == subject.clarification
        last = s.query(db.InquiryRevisionRow).filter_by(research_id=rid, version=3).one()
        assert not inquiry._item(last).clarification


def test_only_failed_pointers_can_be_corrected_once_before_delivery(study):
    service, rid, store, _, answer = study

    def correct(receipt):
        assert receipt["accepted_judgment_indices"] == [1, 3]
        assert [item["index"] for item in receipt["failed_judgments"]] == [2]
        with service.database.session() as session:
            assert inquiry.current_items(session, rid) == []
            assert judgment_evolution.changes(session, rid) == []
        return {
            "judgments": [
                {"index": 1, "finding": "claim:3"},
                {"index": 2, "finding": "claim:2"},
            ],
            "analysis": {"analysis_id": "not-requested"},
        }

    task, _ = answer(
        "分别看总体、组内和例外。",
        {
            "action": "open", "text": "接触和分布有关吗？",
            "judgments": [
                {"action": "apply", "finding": f"claim:{n}", "reason": reason}
                for n, reason in [(1, "总体。"), (4, "组内。"), (3, "例外。")]
            ],
        },
        claims=[claim("总体。"), claim("组内。"), claim("例外。")], repair=correct,
    )
    assert not task.result.direction_notice
    assert task.result.direction.version == 1
    assert len(store.list("alice", rid)) == 1
    with service.database.session() as session:
        (opened,) = inquiry.current_items(session, rid)
        assert opened.content.uses == []
        changes = judgment_evolution.changes(session, rid)
        assert [c.decision.record_id for c in changes] == [
            f"task:{task.id}:claim:{n}" for n in range(3)
        ]
        assert [c.reason for c in changes] == ["总体。", "组内。", "例外。"]


def test_repaired_claim_cannot_displace_an_accepted_link(study):
    service, rid, _, _, answer = study
    saved, _ = answer(
        "这两项观察的范围分别是什么？",
        {
            "action": "open", "text": "原样本的分布如何？",
            "judgments": [
                {"action": "apply", "finding": "claim:4", "reason": "另一项观察。"},
                {"action": "apply", "finding": "claim:1", "reason": "保留原来的范围。"},
            ],
        },
        claims=[claim("仅适用于原样本。")],
        repair={"judgments": [{"index": 1, "finding": "claim:1"}]},
    )
    assert "第 1 项" in saved.result.direction_notice
    with service.database.session() as session:
        (change,) = judgment_evolution.changes(session, rid)
        assert change.reason == "保留原来的范围。"
    _, frame = answer("继续讨论。", parent_id=saved.id)
    (finding,) = frame["inquiry"]["findings"]
    assert finding["id"] == f"task:{saved.id}:claim:0"


def test_link_repair_rechecks_question_version_before_delivery(study):
    service, rid, _, _, answer = study
    first, _ = answer("讨论接触。", {"action": "open", "text": "如何比较接触强度？"})
    qid = first.result.direction.id

    def concurrent_edit(receipt):
        assert receipt["accepted_judgment_indices"] == [1]
        inquiry.save(
            service, "alice", rid,
            inquiry.SaveInquiry(**operation(
                subject_id=qid, expected_version=1,
                content={"kind": "question", "text": "先确定接触时期。"},
            )),
        )
        return {"judgments": [{"index": 2, "finding": "claim:2"}]}

    saved, _ = answer(
        "谈谈这两个结果。",
        {
            "action": "focus", "question_id": qid,
            "judgments": [
                {"action": "apply", "finding": "claim:1", "reason": "总体。"},
                {"action": "apply", "finding": "claim:3", "reason": "组内。"},
            ],
        },
        claims=[claim("总体。"), claim("组内。")], repair=concurrent_edit, parent_id=first.id,
    )
    assert "新版本" in saved.result.direction_notice and saved.result.text
    with service.database.session() as session:
        (question,) = inquiry.current_items(session, rid)
        assert question.version == 2 and question.content.text == "先确定接触时期。"
        assert not judgment_evolution.changes(session, rid)


@pytest.mark.parametrize("concurrent", [False, True])
def test_shared_finding_revision_from_a_visible_directory_without_focus(study, concurrent):
    service, rid, _, _, answer = study
    table, _ = answer("先数语言。", claims=[claim("全部记录中的比例。", scope="frozen")])
    original = f"task:{table.id}:claim:0"
    first, _ = answer(
        "记下总体比例。", {"action": "open", "text": "总体占多少？", "judgments": [
            {"action": "apply", "finding": original, "reason": "以全部记录为准。"},
        ]},
    )
    one = first.result.direction.id
    second, _ = answer(
        "分布也留着。", {"action": "open", "text": "分布如何？", "judgments": [
            {"action": "apply", "finding": original, "reason": "同一份资料。"},
        ]},
    )
    two = second.result.direction.id

    def expert_changes_first_use(frame):
        entry = next(i for i in frame["research_memory"]["entries"] if i["id"] == original)
        use = next(u for u in entry["question_uses"] if u["question_id"] == one)
        judgment_decisions.save(
            service, "alice", rid, DecideJudgment(**operation(
                decision={
                    "kind": "retain", "question_id": one, "record_id": original,
                    "previous_id": use["decision_id"],
                },
                reason="保留全部语言作为参照。",
            )),
        )

    changed, frame = answer(
        "只改第一个问题的分母。",
        {"action": "clarify", "question_id": one, "text": "有明确分类的占多少？",
         "clarification": "分母限于分类明确的语言。", "judgments": [
             {"action": "revise", "previous": original, "finding": "claim:1",
              "reason": "计数范围变化。"},
         ]}, claims=[claim("明确分类中的比例。", scope="frozen")],
        parent_id=table.id,
        on_read=expert_changes_first_use if concurrent else None,
    )
    assert not frame["inquiry"].get("focus")
    entry = next(i for i in frame["research_memory"]["entries"] if i["id"] == original)
    assert {use["question_id"] for use in entry["question_uses"]} == {one, two}
    with service.database.session() as session:
        study_row = session.get(db.ResearchRecord, rid)
        (new,) = judgment_evolution.reading(session, study_row, one).answers
        (same,) = judgment_evolution.reading(session, study_row, two).answers
        assert same.record_id == original and same.status == "current"
        if concurrent:
            assert "判断已变" in changed.result.direction_notice
            assert new.record_id == original
            assert judgment_evolution.changes(session, rid)[-1].origin.actor == "user"
        else:
            assert not changed.result.direction_notice
            assert new.record_id == f"task:{changed.id}:claim:0" and new.status == "current"


@pytest.mark.parametrize("concurrent", [False, True])
def test_explicit_judgment_read_can_retain_outside_focus(study, concurrent):
    service, rid, _, _, answer = study
    first, _ = answer(
        "入选语言有偏差吗？",
        {"action": "open", "text": "资料覆盖如何？", "judgments": [
            {"action": "apply", "finding": "claim:1", "reason": "按语言统计。"},
        ]}, claims=[claim("两组缺失比例接近。")],
    )
    qid = first.result.direction.id
    record = f"task:{first.id}:claim:0"
    other, _ = answer("澳大利亚呢？", {"action": "open", "text": "当地有对照吗？"})
    with service.database.session() as s:
        previous, = judgment_evolution.changes(s, rid)

    def after_read(frame):
        assert frame["inquiry"]["focus"] == other.result.direction.id
        from grammosaic.assistant.tasks.discussion_scope import visible_direction
        assert record not in visible_direction(frame)["decisions"].get(qid, {})
        if concurrent:
            judgment_decisions.save(service, "alice", rid, DecideJudgment(**operation(
                decision={"kind": "retain", "question_id": qid, "record_id": record,
                          "previous_id": previous.id},
                reason="研究者刚核实了分母。",
            )))

    reply, _ = answer(
        "回到覆盖问题，核对两组的分母。",
        {"action": "focus", "question_id": qid, "judgments": [
            {"action": "retain", "previous": record, "reason": "分母均限于已有分组的语言。"},
        ]}, parent_id=other.id, read_judgments=qid, on_read=after_read,
    )
    with service.database.session() as s:
        _, latest = judgment_evolution.changes(s, rid)
    assert latest.decision.previous_id == previous.id
    if concurrent:
        assert "判断已变" in reply.result.direction_notice
        assert latest.origin.actor == "user"
    else:
        assert not reply.result.direction_notice
        assert latest.reason == "分母均限于已有分组的语言。"


def test_visible_direction_excludes_a_past_use_and_an_unseen_question():
    from grammosaic.assistant.tasks.discussion_scope import visible_direction

    frame = {
        "inquiry": {"questions": [{"id": q, "version": 2} for q in ("one", "two", "three")]},
        "research_memory": {"entries": [{
            "id": "shared",
            "question_uses": [
                {"question_id": "one", "status": "current", "decision_id": "active"},
                {"question_id": "two", "status": "history", "decision_id": "old"},
            ],
        }]},
    }
    assert visible_direction(frame)["decisions"] == {"one": {"shared": "active"}}


def test_narrow_limits_one_use_without_clearing_a_separate_objection(study):
    service, rid, _, _, answer = study
    first, _ = answer(
        "比较主要生计。",
        {"action": "open", "text": "农业居首吗？", "judgments": [
            {"action": "apply", "finding": "claim:1", "reason": "居首。"},
        ]},
        claims=[claim("农业居首的社会中观察到了差异。")],
    )
    one = first.result.direction.id
    original = f"task:{first.id}:claim:0"
    second, _ = answer(
        "另一个问题也使用这条观察。",
        {"action": "branch", "text": "语系构成如何？", "judgments": [
            {"action": "apply", "finding": original, "reason": "总体背景。"},
        ]}, parent_id=first.id,
    )
    two = second.result.direction.id
    disputed, _ = answer(
        "请保留对配对的疑问。", {"action": "focus", "judgments": [
            {"action": "challenge", "previous": original, "reason": "部分语言可能有重复配对。"}
        ]}, inquiry_id=one, parent_id=second.id,
    )
    limit = "只作农业居首的参照，不能说明贡献是否过半。"
    narrowed, _ = answer(
        "关注贡献过半，边界档单列。",
        {"action": "clarify", "text": "农业是否贡献过半？", "clarification": "改用贡献比例。",
         "judgments": [
             {"action": "narrow", "previous": original, "reason": limit},
             {"action": "apply", "finding": "claim:1", "reason": "贡献比例。"},
         ]},
        claims=[claim("按过半口径得到另一项差异。")], parent_id=disputed.id,
    )
    assert narrowed.result.direction.version == 2 and not narrowed.result.direction_notice
    next_turn, frame = answer(
        "继续保留先前参照。",
        {"action": "focus", "judgments": [
            {"action": "retain", "previous": original, "reason": "保留作比较。"}
        ]}, parent_id=narrowed.id,
    )
    assert not next_turn.result.direction_notice
    old = next(f for f in frame["inquiry"]["findings"] if f["id"] == original)
    assert old["scope_limit"] == limit
    with service.database.session() as session:
        research = session.get(db.ResearchRecord, rid)
        view = judgment_evolution.reading(session, research, one, "changes")
        current = {a.record_id: a for a in view.answers}
        assert len(current) == 2
        assert current[original].scope_limit == limit
        assert current[original].scope_basis == "frozen"
        assert [c.kind for c in current[original].causes] == ["objection"]
        assert current[f"task:{narrowed.id}:claim:0"].status == "current"
        (other,) = judgment_evolution.reading(session, research, two).answers
        assert other.record_id == original and other.scope_basis == "current"
        assert other.status == "current" and not other.scope_limit


@pytest.mark.parametrize("handoff", ["retry", "restart", "unsent", "supplement"])
def test_clarification_retains_exact_input_across_attempts(study, handoff):
    from grammosaic.research import judgment_evolution, pairing_authority
    from grammosaic.research.evidence_trace import read_trace
    from grammosaic.research.objects import RecordTarget

    service, rid, store, start, _ = study
    question = inquiry.save(
        service, "alice", rid,
        inquiry.SaveInquiry(**operation(content={"kind": "question", "text": "农业居首吗？"})),
    )
    qid = question["id"]
    task = start("改为农业贡献过半。", origin="initial_question")
    tid = task["id"]
    with service.database.session() as session:
        initial = read_user_message(session, session.get(db.TaskRow, tid))
    if handoff == "supplement":
        assert store.write(tid, 1, "result", {"text": "边界档呢？"}, status="waiting_for_input")
        task = store.command(
            "alice", rid, "reply",
            TaskCommand(**operation(
                expected_version=store.get("alice", rid, tid)["version"],
                reply="46–55% 单列为边界档。",
            )), tid,
        )
    with service.database.session() as session:
        original = read_user_message(session, session.get(db.TaskRow, tid))
    if handoff == "unsent":
        assert store.recover() == [("alice", rid, tid)]
        resumed = store.get("alice", rid, tid)
    else:
        if handoff == "restart":
            assert store.write(tid, task["generation"], "model_started", {"call_id": "sent"})
            assert store.recover() == []
        else:
            assert store.write(
                tid, task["generation"], "error", {"message": "中断"}, status="failed"
            )
        version = store.get("alice", rid, tid)["version"]
        resumed = store.command(
            "alice", rid, "continue", TaskCommand(**operation(expected_version=version)), tid,
        )
    assert resumed["delegated_request"]["event_id"] == original.event_id
    with service.database.session() as session:
        verified = bound_user_message(session, session.get(db.TaskRow, tid))
        assert (verified.event_id, verified.text) == (original.event_id, original.text)
        # A free-text clarification cannot adopt a pairing choice, even on retry.
        assert not pairing_authority.current_decisions(judgment_evolution.changes(session, rid))
        assert inquiry.initial_interest(session, rid).message_event_id == initial.event_id
    update = DiscussionUpdate(
        action="clarify", text="贡献是否过半？", clarification="使用贡献比例。",
        judgments=[{"action": "apply", "finding": "claim:1", "reason": "重新分组。"}],
    )
    assert store.write(
        tid, resumed["generation"], "result",
        {"text": "新口径。", "claims": [claim("按新口径比较。")]},
        status="succeeded", reply_direction=(update, {"focus": qid, "versions": {qid: 1}}),
    )
    with service.database.session() as session:
        (question,) = inquiry.current_items(session, rid)
        (change,) = judgment_evolution.changes(session, rid)
        assert question.version == 2 and change.origin == question.origin
        assert change.origin.message_event_id == original.event_id
        assert change.origin.task_id == tid
    trace = read_trace(service, "alice", rid, RecordTarget(kind="task", id=tid))
    assert [x.target.id for x in trace.inputs if x.target.kind == "message"] == [
        str(original.event_id)
    ]


@pytest.mark.parametrize("kind", ["revise", "coexist"])
def test_replacement_and_alternative_require_a_distinct_finding(study, kind):
    service, rid, _, _, answer = study
    first, _ = answer(
        "先看分布。",
        {"action": "open", "text": "存在差异吗？", "judgments": [
            {"action": "apply", "finding": "claim:1", "reason": "总体。"},
        ]},
        claims=[claim("总体有差异。")],
    )
    original = f"task:{first.id}:claim:0"
    task, _ = answer(
        "重新判断。",
        {"action": "focus", "judgments": [
            {"action": kind, "previous": original, "reason": "有其他可能。"},
            {"action": "apply", "finding": "claim:1", "reason": "另有发现。"},
        ]},
        claims=[claim("另有发现。")], parent_id=first.id,
        repair={"judgments": [{"index": 1, "finding": original}]},
    )
    assert "另一条" in task.result.direction_notice
    with service.database.session() as session:
        a, b = judgment_evolution.changes(session, rid)
        assert a.decision.record_id == original
        assert b.decision.record_id == f"task:{task.id}:claim:0"


def test_late_reply_is_not_permission_to_overwrite_a_new_question(study):
    service, rid, store, start, answer = study
    first, _ = answer("考虑语言接触。", {"action": "open", "text": "哪些语言接触较多？"})
    qid = first.result.direction.id
    pending = start("先只谈目的。", parent_id=first.id)
    update = DiscussionUpdate(action="clarify", text="旧表述", clarification="旧理解")
    seen = {"focus": qid, "versions": {qid: 1}}

    def complete(gen):
        return store.write(
            pending["id"],
            gen,
            "result",
            {"text": "讨论内容。", "disposition": "answer"},
            status="succeeded",
            reply_direction=(update, seen),
        )

    assert not complete(99)
    inquiry.save(
        service,
        "alice",
        rid,
        inquiry.SaveInquiry(
            **operation(
                subject_id=qid,
                expected_version=1,
                content={"kind": "question", "text": "如何辨认接触时期？"},
            )
        ),
    )
    assert complete(1)
    assert not complete(1)
    result = store.get("alice", rid, pending["id"])["result"]
    assert "新版本" in result["direction_notice"] and result["text"] == "讨论内容。"
    with service.database.session() as s:
        (current,) = inquiry.current_items(s, rid)
        assert current.version == 2 and current.content.text == "如何辨认接触时期？"


def test_save_record_offers_only_work_targets_and_keeps_original_message_citations():
    from typing import get_args

    from grammosaic.assistant.tools.handlers.records import SaveAssistantJudgment
    from grammosaic.research.objects import RecordKind, RecordTarget

    schema = SaveAssistantJudgment.model_json_schema()
    for name in ("targets", "motivates"):
        reference = schema["properties"][name]["items"]["$ref"].split("/")[-1]
        assert schema["$defs"][reference]["properties"]["kind"]["enum"] == list(
            get_args(RecordKind)
        )
    original = RecordTarget(kind="message", id="251")
    note = SaveAssistantJudgment(
        **operation(
            record_type="finding",
            title="两组",
            summary="两组比例有差异。",
            content="只描述这份资料。",
            basis="inference",
            evidence_refs=["E2#/data/value/items/0/text"],
            targets=[{"kind": "analysis", "id": "work"}],
        )
    )
    assert original.kind == "message" and note.targets[0].kind == "analysis"
    assert note.evidence_refs == ["E2#/data/value/items/0/text"]


def test_branch_reassessment_and_new_application_have_separate_scopes(study):
    service, rid, _, _, answer = study
    first, _ = answer(
        "先看总体。",
        {
            "action": "open",
            "text": "总体比较？",
            "judgments": [{"action": "apply", "finding": "claim:1", "reason": "合并计算。"}],
        },
        claims=[claim("总体差 46 个百分点。", "frozen")],
    )
    previous = f"task:{first.id}:claim:0"
    second, _ = answer(
        "保留总体，我还想单独比较地区内部。",
        {
            "action": "branch",
            "question_id": first.result.direction.id,
            "text": "各地区内是否相同？",
            "judgments": [
                {"action": "retain", "previous": previous, "reason": "总体仍可用来参照。"},
                {"action": "apply", "finding": "claim:1", "reason": "同一地区内另作比较。"},
            ],
        },
        parent_id=first.id,
        claims=[claim("组内的趋势不同。")],
    )
    assert not second.result.direction_notice
    branch = second.result.direction.id
    with service.database.session() as s:
        original, retained, new = judgment_evolution.changes(s, rid)
        assert original.decision.question_id == retained.decision.question_id != branch
        assert retained.decision.previous_id == original.id
        assert new.decision.question_id == branch
        assert new.decision.record_id == f"task:{second.id}:claim:0"
    _, frame = answer("只说刚才的分组。", parent_id=second.id)
    assert [x["id"] for x in frame["inquiry"]["findings"]] == [new.decision.record_id]


def test_unread_parent_does_not_erase_new_branch_applications(study):
    service, rid, _, _, answer = study
    first, _ = answer(
        "先对照两组。",
        {
            "action": "open",
            "text": "总体如何？",
            "judgments": [{"action": "apply", "finding": "claim:1", "reason": "全部观测。"}],
        },
        claims=[claim("总体有差异。", "frozen")],
    )
    other, _ = answer(
        "再按类别拆开。", {"action": "branch", "text": "细分后呢？"}, parent_id=first.id
    )
    last, frame = answer(
        "保留原比较，另看各语系内的反例。",
        {
            "action": "branch",
            "question_id": first.result.direction.id,
            "text": "语系内也有差异吗？",
            "judgments": [
                {
                    "action": "retain",
                    "previous": f"task:{first.id}:claim:0",
                    "reason": "原描述仍可用。",
                },
                {"action": "apply", "finding": "claim:1", "reason": "直接比较。"},
                {"action": "apply", "finding": "claim:2", "reason": "反例。"},
            ],
        },
        parent_id=other.id,
        claims=[claim("组内并不一致。"), claim("两个语系方向相反。")],
    )
    assert frame["inquiry"]["focus"] == other.result.direction.id
    assert "未更新原问题" in last.result.direction_notice
    with service.database.session() as s:
        original, *applied = judgment_evolution.changes(s, rid)
        assert original.decision.question_id == first.result.direction.id
        assert [(a.decision.question_id, a.decision.record_id) for a in applied] == [
            (last.result.direction.id, f"task:{last.id}:claim:{i}") for i in range(2)
        ]
