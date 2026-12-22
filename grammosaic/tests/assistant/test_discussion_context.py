"""Exercise the durable thread cursor and the actual model input, without a provider."""

import json

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage
from grammosaic.platform.codex_cli import ContinuousCodexClient
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.research.choices import RemoveRequirement, SaveRequirement
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, task
from tests.fixtures.assistant.native import response
from tests.fixtures.inquiry import answers, decide, ok, save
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
                if log.read:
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
