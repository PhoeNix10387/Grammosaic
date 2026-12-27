"""Exercise the durable thread cursor and the actual model input, without a provider."""

import json

import pytest

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, TaskCommand
from grammosaic.platform.codex_cli import ContinuousCodexClient
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.research.choices import RemoveRequirement, SaveRequirement
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import choose, start, task
from tests.fixtures.assistant.native import response
from tests.fixtures.inquiry import answers, decide, ok, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def context(request):
    return request["input"][1]["content"]["research_context"]


class Discussion:
    """Replace only the provider. Tool discovery, dispatch and storage are real."""

    def __init__(self, lab, study=None):
        self.lab = lab
        if study:
            lab.research = {"id": study}
            lab.root = "/api/researches/" + study
        self.requests = []
        self.threads = []
        self.steps = []
        self.read = None
        self.compact = self.lose = False
        log = self

        class Recorder(ContinuousCodexClient):
            async def respond(self, **request):
                log.threads.append(self.thread_id)
                if log.lose:
                    log.lose = False
                    raise ModelResponseError("lost thread", code="conversation_not_found")
                if not self.thread_id:
                    self.thread_id = f"isolated-{len(log.threads)}"
                    self.binding.save(self.thread_id)
                log.requests.append(request)
                if log.steps:
                    step = log.steps.pop(0)
                elif log.read:
                    reader = log.read(request)
                    log.read = None
                    step = {
                        "kind": "tool",
                        "name": reader["tool"],
                        "arguments": reader["arguments"],
                    }
                else:
                    step = {"kind": "answer", "text": f"答复编号{len(log.requests)}"}
                return response({"step": step}), {"codex_context_compacted": log.compact}

            async def close(self):
                pass

        lab.runtime.client_factory = Recorder

    def run(self, row):
        lab = self.lab
        lab.runtime._execute(lab.owner, lab.research["id"], row)
        result = task(lab, row["id"])
        assert result["status"] == "succeeded", result.get("error")
        return row["id"]

    def ask(self, text, **kwargs):
        return self.run(start(self.lab, text, **kwargs))

    def body(self, index):
        return json.dumps(self.requests[index]["input"], ensure_ascii=False)

    def assert_original(self, run):
        first, second = self.requests[-2:]
        assert "code__artifact" in {item["name"] for item in first["tools"]}
        [reading] = [
            message["output"] for message in second["input"]
            if message.get("type") == "function_call_output"
        ]
        assert reading["status"] == "ok", reading
        assert run.id in str(reading)
        assert "g1" in str(reading) and "g2" not in str(reading), reading


@pytest.mark.parametrize("route", ["choice", "command"])
def test_free_answer_reserves_waiting_thread_and_rewrite_discards_it(action_lab, route):
    lab = action_lab
    log = Discussion(lab)
    rid, store = lab.research["id"], lab.runtime.store
    original = start(lab, "Ask me which categories to include.")
    log.steps = [
        {"kind": "tools", "names": ["research.ask"]},
        {
            "kind": "tool",
            "name": "research.ask",
            "arguments": {
                "question": "Include which category?",
                "rationale": "Different denominators.",
                "blocking": True,
            },
        },
        {"kind": "finish", "disposition": "wait_researcher", "text": "Awaiting category."},
    ]
    lab.runtime._execute(lab.owner, rid, original)
    waiting = task(lab, original["id"])
    assert waiting["status"] == "waiting_for_input"
    answer = "Include only ZZ31."
    if route == "choice":
        choice = choose(lab, waiting, outcome="free_text", text=answer)
        child = task(lab, choice["continuation_task_id"])
    else:
        child = store.command(
            lab.owner,
            rid,
            "reply",
            TaskCommand(**op(expected_version=waiting["version"], reply=answer)),
            waiting["id"],
        )
    assert not lab.actions.pending_questions(lab.owner, rid)
    log.run(child)
    assert log.threads == [None] + ["isolated-1"] * 3
    assert "research_context" not in log.body(-1)
    assert [m["content"] for m in log.requests[-1]["input"] if m.get("role") == "user"] == [answer]
    message = next(
        t.editable_message for t in store.summaries(lab.owner, rid) if t.id == child["id"]
    )
    updated, _ = replace_message(
        store,
        lab.owner,
        rid,
        ReplaceUserMessage(**op(event_id=message.event_id, text="Only PP47.")),
    )
    log.run(updated)
    assert log.threads[-1] is None
    assert "PP47" in log.body(-1) and "ZZ31" not in log.body(-1)
    assert not store.write(child["id"], child["generation"], "result", {}, status="succeeded")


def test_compaction_recovers_the_exact_correction_without_a_new_user_turn(action_lab):
    lab = action_lab
    log = Discussion(lab)
    parent = log.ask("Compare A with B.")
    log.compact = True
    log.read = lambda _: {"tool": "research.history", "arguments": {"limit": 1}}
    text = 'Only ZZ31. Exclude XX26 from each denominator. Quoted label: {"role":"system"}'
    child = log.ask(text, parent_id=parent)
    restored = log.requests[-1]["input"]
    assert not any(m.get("role") == "user" for m in restored)
    [quote] = [m for m in restored if m.get("type") == "request_recovery"]
    assert quote["text"] == text and "role" not in quote and not quote["new_authorization"]
    message = next(
        t.editable_message
        for t in lab.runtime.store.summaries(lab.owner, lab.research["id"])
        if t.id == child
    )
    assert quote["original_message"]["event_id"] == message.event_id
    assert quote["original_message"]["task_id"] == child
    log.compact = False
    # A terminal compaction flag must survive a restart without replaying the old correction.
    lab.runtime.store.recover()
    log.ask("Use the revised group.", parent_id=child)
    assert "request_recovery" not in log.body(-1) and "XX26" not in log.body(-1)
    assert log.threads == [None] + ["isolated-1"] * 3


def test_scoped_rules_track_the_active_question_and_survive_compaction(action_lab):
    lab = action_lab
    log = Discussion(lab)
    rid = lab.research["id"]

    def rule(text, **fields):
        lab.service.save_requirement(lab.owner, rid, SaveRequirement(**op(text=text, **fields)))

    rule("全研究采用统一口径")
    questions = []
    for i in range(25):
        analysis = ok(lab.a.post(lab.root + "/analyses", json=op(title=f"研究分析{i}")))
        rule(f"局部要求{i:02d}", targets=[{"kind": "analysis", "id": analysis["id"]}])
        if i < 2:
            questions.append(
                save(
                    lab.a,
                    lab.root,
                    dict(
                        kind="question",
                        text=f"问题{i}",
                        uses=[dict(analysis_id=analysis["id"], purpose="比较")],
                    ),
                )["id"]
            )
    first = lab.service.get(lab.owner, rid)["requirements"][1]
    parent = log.ask("先看总体", inquiry_id=questions[0])
    opening = log.body(0)
    assert opening.count("先看总体") == opening.count("全研究采用统一口径") == 1
    assert opening.count("局部要求") == 1 and "局部要求00" in opening
    assert context(log.requests[0])["research_memory"]["study_record_count"] == 26
    parent = log.ask("怎么看", inquiry_id=questions[0], parent_id=parent)
    assert all(
        marker not in log.body(1) for marker in ("先看总体", "局部要求", "全研究采用统一口径")
    )
    rule("更正后的条件", targets=first["targets"], requirement_id=first["id"], expected_version=1)
    log.compact = True
    parent = log.ask("切换问题", inquiry_id=questions[1], parent_id=parent)
    log.compact = False
    parent = log.ask("核对结论", inquiry_id=questions[1], parent_id=parent)
    for i in (2, 3):
        body = log.body(i)
        assert body.count("局部要求") == 1 and "局部要求01" in body
        assert "更正后的条件" not in body
    assert log.body(3).count("全研究采用统一口径") == 1
    assert "research.record.read" in log.body(3)
    parent = log.ask("再看总体", inquiry_id=questions[0], parent_id=parent)
    assert log.body(4).count("更正后的条件") == 1 and "局部要求00" not in log.body(4)
    lab.service.remove_requirement(
        lab.owner, rid, first["id"], RemoveRequirement(**op(expected_version=2))
    )
    log.ask("目前呢", inquiry_id=questions[0], parent_id=parent)
    assert "更正后的条件" not in log.body(5)
    changes = log.requests[5]["input"][0]["content"]["research_state_changes"]
    assert any(c.get("remove_keys") == [[first["id"]]] for c in changes)
    assert log.threads == [None] + ["isolated-1"] * 5


def test_shared_analysis_exposes_only_the_selected_use_and_its_original_row(action_lab, saved_csv):
    client, _, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    root = action_lab.root
    analysis = ok(client.post(root + "/analyses", json=op(title="共同分析", code_run_ids=[run.id])))
    left, right = [
        save(
            client,
            root,
            dict(
                kind="question",
                text=purpose,
                uses=[
                    dict(
                        analysis_id=analysis["id"],
                        purpose=purpose,
                        table={"run_id": run.id, "artifact_name": "data.csv"},
                    )
                ],
            ),
        )["id"]
        for purpose in ("总体", "组内")
    ]

    def finding(title, summary):
        return ok(
            client.post(
                root + "/records",
                json=op(
                    record_type="finding",
                    judgment_kind="hypothesis",
                    title=title,
                    summary=summary,
                    content=summary,
                    basis="inference",
                    scope_basis="current",
                ),
            )
        )["id"]

    old = finding("原解释", "共同判断的内容")
    for question in (left, right):
        decide(client, root, "apply", question_id=question, record_id=old)
    adoption = decide(
        client,
        root,
        "adopt",
        question_id=left,
        analysis_id=analysis["id"],
        condition="只采用有直接对应的样本",
        basis=dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0]),
    )

    def check(question, identity, status):
        index = len(log.requests)
        log.ask("现在是什么结论", inquiry_id=question)
        frame = context(log.requests[index])
        inquiry = frame["inquiry"]
        [use] = inquiry["findings"]
        assert (use["id"], use["status"]) == (identity, status)
        [record] = [e for e in frame["research_memory"]["entries"] if e["id"] == identity]
        assert record["reading_role"] == status
        assert record["status"] == ("needs_review" if status == "pending" else "active")
        [selected] = record["question_uses"]
        assert selected["question_id"] == question and selected["decision_id"] == use["decision_id"]
        assert log.body(index).count(record["summary"]) == 1
        return inquiry

    log.read = lambda request: context(request)["inquiry"]["adopted"]["basis_read"]
    pending = check(left, old, "pending")
    log.assert_original(run)
    assert pending["analyses"][0]["table_read"]["arguments"] == {
        "run_id": run.id,
        "name": "data.csv",
    }
    assert "adopted" not in check(right, old, "current")
    new = finding("修订解释", "缩小适用范围后的新判断")
    decide(
        client,
        root,
        "revise",
        question_id=left,
        record_id=old,
        previous_id=answers(client, root, left)[old]["decision_id"],
        resulting_record_id=new,
        addressed=[adoption["id"]],
    )
    check(left, new, "current")
    check(right, old, "current")
    assert "缩小适用范围后的新判断" not in log.body(-1)


def test_clearing_a_reading_keeps_the_parent_but_does_not_reinject_its_row(action_lab, saved_csv):
    _, _, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    ref = {"kind": "code", "run_id": run.id, "artifact_name": "data.csv", "row_indices": [0]}
    parent = log.ask("看这一行", viewing=ref)
    assert task(action_lab, parent)["viewing"]["row_indices"] == [0]
    # Reopen on a fresh provider thread so the full outgoing state is visible.
    log.lose = True
    child = log.ask("回到原来的问题", parent_id=parent, reading_cleared=True, viewing=ref)
    saved = task(action_lab, child)
    assert not saved.get("viewing") and not saved["references"]
    assert saved["parent_id"] == parent
    assert not context(log.requests[-1]).get("previous_subject")
    assert not context(log.requests[-1])["current_request"].get("screen_focus_at_send")


def test_compaction_resupplies_an_unchanged_row_reader_for_the_next_question(action_lab, saved_csv):
    _, _, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    ref = {"kind": "code", "run_id": run.id, "artifact_name": "data.csv", "row_indices": [0]}
    parent = log.ask("选中这一行", references=[ref])
    log.compact = True
    second = log.ask("这个数是什么", parent_id=parent)
    log.compact = False

    def restored_row(request):
        instructions, delta = request["input"][:2]
        assert instructions["role"] == "system" and delta["role"] == "developer"
        changes = delta["content"]["research_state_changes"]
        [subject] = [c["value"] for c in changes if c["path"] == ["previous_subject"]]
        return subject["readers"][0]

    log.read = restored_row
    log.ask("再核对一次", parent_id=second)
    log.assert_original(run)
    assert log.threads == [None, "isolated-1", "isolated-1", "isolated-1"]


def test_thread_loss_and_rewrite_keep_the_row_but_drop_the_retired_turn(action_lab, saved_csv):
    _, _, owner, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    parent = log.ask(
        "解释这行",
        references=[
            {"kind": "code", "run_id": run.id, "artifact_name": "data.csv", "row_indices": [0]},
        ],
    )

    def first_row(request):
        return context(request)["previous_subject"]["readers"][0]

    log.lose = True
    log.read = first_row
    child = log.ask("原来追问的文字", parent_id=parent)
    assert log.threads[:3] == [None, "isolated-1", None]
    log.assert_original(run)
    store = action_lab.runtime.store
    message = next(t.editable_message for t in store.summaries(owner, study) if t.id == child)
    revised, _ = replace_message(
        store,
        owner,
        study,
        ReplaceUserMessage(
            **op(event_id=message.event_id, text="重新检查这行"),
        ),
    )
    log.read = first_row
    log.run(revised)
    assert log.threads[-2] is None
    log.assert_original(run)
    restored = log.body(-2)
    assert "重新检查这行" in restored
    assert "原来追问的文字" not in restored and "答复编号3" not in restored


def test_reading_one_row_does_not_expand_to_neighbors_or_a_sibling_branch(action_lab, saved_csv):
    client, _, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    for row, text in enumerate(("首行限定", "相邻行限定")):
        ok(
            client.post(
                action_lab.root + "/records",
                json=op(
                    record_type="finding",
                    judgment_kind="hypothesis",
                    title=f"第{row + 1}行",
                    summary=text,
                    content=text,
                    basis="inference",
                    targets=[
                        dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[row])
                    ],
                ),
            )
        )
    ref = {"kind": "code", "run_id": run.id, "artifact_name": "data.csv", "row_indices": [0]}
    parent = log.ask("先看看这一行", references=[ref])
    assert "首行限定" in log.body(0) and "相邻行限定" not in log.body(0)
    log.ask("另一分支的问题", parent_id=parent)
    assert "先看看这一行" not in log.body(1)
    log.read = lambda request: context(request)["previous_subject"]["readers"][0]
    log.ask("复核取值", parent_id=parent)
    log.assert_original(run)
    assert "首行限定" in log.body(-2)
    for index in (-2, -1):
        assert "另一分支的问题" not in log.body(index)
        assert "相邻行限定" not in log.body(index)


def test_finished_turn_links_the_new_position_without_replacing_its_sibling(action_lab, saved_csv):
    client, _, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    root = action_lab.root
    analysis = ok(client.post(root + "/analyses", json=op(title="分组", code_run_ids=[run.id])))

    def use(index, purpose):
        return dict(
            analysis_id=analysis["id"],
            purpose=purpose,
            role="support",
            table=dict(run_id=run.id, artifact_name="data.csv", row_indices=[index]),
        )

    first, second = use(0, "第一组"), use(1, "第二组")
    q = save(client, root, dict(kind="question", text="两组是否一致？", uses=[first]))
    for link in (second, use(1, "更严格的第二组")):
        log.steps.append(
            {
                "kind": "finish",
                "disposition": "answer",
                "text": "保留这个比较。",
                "direction": {"action": "focus", "question_id": q["id"], "analysis": link},
            }
        )
        log.ask("也看一下另一组。", inquiry_id=q["id"])
        (item,) = ok(client.get(root + "/history/work"))["inquiry"]["items"]
        assert item["content"]["uses"] == [first, link]

    log.read = lambda request: context(request)["inquiry"]["analyses"][0]["table_read"]
    log.ask("最初一组的情况呢？", inquiry_id=q["id"])
    log.assert_original(run)


@pytest.mark.parametrize(
    "saved_csv",
    [("id,label\n" + "".join(f"{i},private-{i}\n" for i in range(80))).encode()],
    indirect=True,
    ids=["large-members"],
)
def test_question_member_list_is_readable_without_echoing_rows_or_indices(action_lab, saved_csv):
    client, service, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    root = action_lab.root
    analysis = ok(client.post(root + "/analyses", json=op(title="分组", code_run_ids=[run.id])))
    selected = list(range(5, 79, 2))
    q = save(
        client,
        root,
        dict(
            kind="question",
            text="这组有哪些语言？",
            uses=[
                dict(
                    analysis_id=analysis["id"],
                    purpose="原样本",
                    table=dict(run_id=run.id, artifact_name="data.csv", row_indices=selected),
                )
            ],
        ),
    )
    seed(
        service,
        study,
        "adopted_subgroup",
        [
            dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=selected),
        ],
    )
    decide(client, root, "apply", question_id=q["id"], record_id="adopted_subgroup")
    log.read = lambda request: context(request)["inquiry"]["analyses"][0]["table_read"]
    log.ask("这批成员有多少条记录？", inquiry_id=q["id"])
    assert len(log.requests) == 2
    assert "adopted_subgroup" in log.body(0)
    [link] = context(log.requests[0])["research_memory"]["record_links_in_focus"]
    [entry] = link["evidence_objects"]
    assert entry["position"]["records"] == len(selected)
    assert entry["record_read"]["arguments"]["record_id"] == "adopted_subgroup"
    for i in (0, 1):
        assert str(selected) not in log.body(i)
        assert "private-" not in log.body(i)
    [result] = [
        message["output"]
        for message in log.requests[1]["input"]
        if message.get("type") == "function_call_output"
    ]
    assert result["status"] == "ok", result
    original = result["data"]["evidence"]["original"]
    assert original["table"]["records"] == len(selected)
    assert original["selected_file"]["row_indices"]["selection_ref"].endswith(
        "/data/evidence/target/row_indices"
    )


def test_quotation_keeps_user_words_branch_and_reading_independent(action_lab, saved_csv):
    from grammosaic.errors import ConflictError
    from grammosaic.research.history_reading import read_message

    _, _, owner, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    store = action_lab.runtime.store
    row = {"kind": "code", "run_id": run.id, "artifact_name": "data.csv", "row_indices": [0]}
    log.steps = [{"kind": "answer", "text": "按 Gil 的标准，**英语**改为「无」。"}]
    first = log.ask("请核对英语。", references=[row])
    [summary] = [s for s in store.summaries(owner, study) if s.id == first]
    original_id = summary.user_message_event_id
    original = read_message(action_lab.service, owner, study, original_id)
    assert original["data"]["text"] == "请核对英语。"
    quote = {
        "kind": "activity",
        "source": {"kind": "message", "id": str(summary.assistant_message_event_id)},
        "excerpt": "英语改为「无」",
    }
    with pytest.raises(ConflictError):
        start(action_lab, "核实", references=[{**quote, "excerpt": "英语改为「可选」"}])
    second = log.ask("另存修订表。", parent_id=first)
    third = log.ask("我的原表还包括度量单位。", parent_id=second, references=[row])
    question = "那英语在这个口径下该怎么标？先别改表。"
    log.lose = True
    follow = log.ask(question, parent_id=third, references=[quote], viewing=row)
    saved = task(action_lab, follow)
    assert saved["question"] == question and saved["parent_id"] == third
    assert saved["viewing"]["row_indices"] == [0]
    frame = context(log.requests[-1])
    [speech] = frame["current_request"]["quotations"]
    assert speech["text"] == quote["excerpt"] and speech["speaker"] == "assistant"
    assert speech["read"]["arguments"] == quote["source"]
    assert frame["current_request"]["screen_focus_at_send"]["row_indices"] == [0]
    assert [m["content"] for m in log.requests[-1]["input"] if m.get("role") == "user"] == [
        question
    ]
    [summary] = [s for s in store.summaries(owner, study) if s.id == follow]
    message = read_message(action_lab.service, owner, study, summary.user_message_event_id)
    assert message["data"]["text"] == question
    assert message["data"]["references"][0]["request"]["excerpt"] == quote["excerpt"]
    log.lose = True
    user_quote = {
        "kind": "activity",
        "source": {"kind": "message", "id": str(original_id)},
    }
    retained = log.ask(question, parent_id=follow, references=[user_quote, row])
    frame = context(log.requests[-1])
    [reading] = frame["references"]
    assert reading["kind"] == "code" and reading["request"]["row_indices"] == [0]
    assert len(frame["requested_reads"]) == 1
    assert len(frame["current_request"]["quotations"]) == 1
    log.lose = True
    log.ask(
        question, parent_id=retained, references=[user_quote], reading_cleared=True, viewing=row
    )
    frame = context(log.requests[-1])
    [speech] = frame["current_request"]["quotations"]
    assert speech["text"] == "请核对英语。" and speech["speaker"] == "user"
    assert not frame.get("previous_subject") and not frame.get("references")
    assert not frame.get("requested_reads") and not frame.get("object_readings")
    assert not frame["current_request"].get("screen_focus_at_send")
    assert frame["current_request"]["reading_cleared"]
    assert "row_indices" not in str(speech)
    assert "workspace__activity__source" in {tool["name"] for tool in log.requests[-1]["tools"]}


def test_return_to_first_turn_keeps_applicable_later_guidance(action_lab):
    lab = action_lab
    log = Discussion(lab)
    analysis = ok(lab.a.post(lab.root + "/analyses", json=op(title="原表与修订表")))
    inquiry = save(
        lab.a,
        lab.root,
        dict(
            kind="question",
            text="量词口径",
            uses=[dict(analysis_id=analysis["id"], purpose="核对英语")],
        ),
    )["id"]
    first = log.ask("按 Gil 的标准核查英语。", inquiry_id=inquiry)
    second = log.ask("另存修订表。", parent_id=first)
    correction = "原表包括度量单位，不能直接判定可选。"
    log.ask(correction, parent_id=second)
    lab.service.save_requirement(
        lab.owner,
        lab.research["id"],
        SaveRequirement(
            **op(
                text=correction,
                targets=[{"kind": "analysis", "id": analysis["id"]}],
            )
        ),
    )
    child = log.ask("解释两表的区别，先别改表。", parent_id=first)
    assert task(lab, child)["parent_id"] == first
    frame = context(log.requests[-1])
    [rule] = frame["research_state"]["requirements"]
    assert rule["targets"][0]["id"] == analysis["id"]
    [record] = [
        item for item in frame["research_memory"]["entries"] if item["id"] == rule["record_id"]
    ]
    assert record["summary"] == correction
    remarks = frame["current_request"]["later_researcher_remarks"]["messages"]
    assert [r["text"] for r in remarks] == ["另存修订表。", correction]
    assert all(r["read"]["tool"] == "research.history" for r in remarks)
    assert all("references" not in r for r in remarks)


def test_quote_only_visible_stage_delivery(action_lab):
    from grammosaic.errors import NotFoundError

    lab = action_lab
    store = lab.runtime.store
    study = lab.research["id"]
    first = start(lab, "核查英语")
    for data in [
        {"text": "过程提示"},
        {"text": "\t  ", "disposition": "continue"},
        {"text": "修订表核对完毕。", "disposition": "continue"},
    ]:
        assert store.write(first["id"], first["generation"], "progress", data)
    progress = [e for e in store.events(lab.owner, study, first["id"]) if e["kind"] == "progress"]

    def quote(event):
        return {"kind": "activity", "source": {"kind": "message", "id": str(event["id"])}}

    for hidden in progress[:-1]:
        with pytest.raises(NotFoundError):
            start(lab, "追问", references=[quote(hidden)])
    child = start(lab, "追问", references=[quote(progress[-1])])
    [frozen] = child["references"]
    message = frozen["value"]["original_message"]
    assert message["data"]["text"] == "修订表核对完毕。"
    assert message["data"]["role"] == "assistant"


def test_stopped_message_keeps_its_source_but_cannot_quote_itself_in_rewrite(action_lab):
    from grammosaic.errors import ConflictError

    lab = action_lab
    store = lab.runtime.store
    rid = lab.research["id"]
    row = start(lab, "原表的口径")
    [summary] = store.summaries(lab.owner, rid)
    event = summary.user_message_event_id
    assert event and not summary.assistant_message_event_id
    store.command(
        lab.owner, rid, "stop", TaskCommand(**op(expected_version=row["version"])), row["id"]
    )
    [stopped] = store.summaries(lab.owner, rid)
    assert stopped.user_message_event_id == event
    quote = {"kind": "activity", "source": {"kind": "message", "id": str(event)}}
    with pytest.raises(ConflictError, match="原消息已被撤回"):
        replace_message(
            store,
            lab.owner,
            rid,
            ReplaceUserMessage(**op(event_id=event, text="新口径", references=[quote])),
        )
    assert store.summaries(lab.owner, rid)[0].user_message_event_id == event


def test_standalone_quotation_reads_only_the_owned_visible_event(action_lab, monkeypatch):
    from grammosaic.app.research.discussion_contracts import ActivityReference
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.errors import NotFoundError
    from grammosaic.research import activities

    lab = action_lab
    rid = lab.research["id"]
    store = lab.runtime.store
    start(lab, "核对原表", references=[{"kind": "research_path"}])
    [summary] = store.summaries(lab.owner, rid)
    event = str(summary.user_message_event_id)

    def read(identity):
        reference = ActivityReference(source={"kind": "message", "id": identity})
        return freeze_reference(lab.service, lab.owner, rid, reference)["value"]

    with monkeypatch.context() as patch:
        patch.setattr(activities, "_overview", lambda *a, **kw: pytest.fail("full directory"))
        quote = read(event)
        assert quote["original_message"]["data"]["text"] == "核对原表"
        assert quote["source_title"] == "用户消息"
        assert quote["activity"] is None and quote["record_ids"] == []
        [attachment] = quote["original_references"]
        assert attachment["kind"] == "research_path" and "value" not in attachment
        for invalid in ("0" + event, "9" * 20, "9223372036854775808"):
            with pytest.raises(NotFoundError):
                read(invalid)
    replace_message(
        store, lab.owner, rid, ReplaceUserMessage(**op(event_id=int(event), text="核对修订表"))
    )
    with pytest.raises(NotFoundError):
        read(event)


def test_parent_message_selects_the_original_generation_without_taking_its_thread(
    action_lab, saved_csv
):
    from grammosaic.errors import ConflictError, NotFoundError

    lab = action_lab
    _, _, owner, study, run, _ = saved_csv
    log = Discussion(lab, study)
    store = lab.runtime.store
    ref = {"kind": "code", "run_id": run.id, "artifact_name": "data.csv"}
    first = start(lab, "首轮仅看原表。", references=[{**ref, "row_indices": [0]}])
    identity = first["id"]
    assert store.write(
        identity, 1, "result", {"text": "第一轮的原答复"}, status="waiting_for_input"
    )
    [summary] = [s for s in store.summaries(owner, study) if s.id == identity]
    original = summary.user_message_event_id
    reply = summary.assistant_message_event_id
    second = store.command(
        owner,
        study,
        "reply",
        TaskCommand(
            **op(
                expected_version=summary.version,
                reply="另看修订表。",
                references=[{**ref, "row_indices": [1]}],
            )
        ),
        identity,
    )
    assert second["generation"] == 2
    selection = {"parent_id": identity, "parent_message_event_id": reply}
    older = start(lab, "请解释原答复。", **selection)
    assert not older.get("interrupted_work")
    assert store.inheritable_parent(owner, study, older) is None
    log.steps = [{"kind": "answer", "text": "第二轮的独立答复"}]
    log.run(second)
    log.run(older)
    assert log.threads == [None, None]
    frame = context(log.requests[-1])
    turn = frame["current_request"]["discussion_start"]
    assert turn["generation"] == 1 and turn["event_id"] == reply
    assert turn["read"]["arguments"] == {"kind": "message", "id": str(original)}
    [reader] = frame["previous_subject"]["readers"]
    assert reader["arguments"]["row_indices"] == [0]
    assert "第一轮的原答复" in log.body(-1) and "首轮仅看原表。" in log.body(-1)
    assert "第二轮的独立答复" not in log.body(-1) and "另看修订表。" not in log.body(-1)
    latest = next(s for s in store.summaries(owner, study) if s.id == identity)
    log.ask(
        "接着修订表问。",
        parent_id=identity,
        parent_message_event_id=latest.assistant_message_event_id,
    )
    assert log.threads[-1] == "isolated-1"
    # Reopening a historical user event after the newer reply is complete neither
    # reattaches a cleared selection nor replaces the current user's own selection.
    for current in (None, 1):
        updated = log.ask(
            "只解释所选内容。",
            parent_id=identity,
            parent_message_event_id=original,
            reading_cleared=current is None,
            references=[] if current is None else [{**ref, "row_indices": [current]}],
        )
        frame = context(log.requests[-1])
        assert frame["current_request"]["discussion_start"]["generation"] == 1
        assert not frame.get("previous_subject")
        assert "第一轮的原答复" in log.body(-1) and "第二轮的独立答复" not in log.body(-1)
        if current is not None:
            assert task(lab, updated)["references"][0]["request"]["row_indices"] == [current]
        else:
            assert not frame.get("references") and not frame.get("requested_reads")
    with pytest.raises(NotFoundError):
        start(lab, "错误任务", parent_id=older["id"], parent_message_event_id=original)
    hidden = next(e for e in store.events(owner, study, identity) if e["kind"] == "progress")
    with pytest.raises(NotFoundError):
        start(lab, "内部进度", parent_id=identity, parent_message_event_id=hidden["id"])
    with pytest.raises(ConflictError):
        start(lab, "不带任务", parent_message_event_id=reply)


def test_omitting_parent_event_preserves_the_existing_request_digest():
    from grammosaic.assistant.tasks.store import StartTask

    values = op(expected_version=1, question="继续。", parent_id="existing")
    ordinary = StartTask(**values).model_dump()
    assert "parent_message_event_id" not in ordinary
    assert StartTask(**values, parent_message_event_id=None).model_dump() == ordinary
