"""Withdrawing a discussion must not turn a display change into new evidence."""

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, StartTask
from grammosaic.research import inquiry
from grammosaic.research.inquiry_withdrawal import _lost_original, _reapply
from tests.fixtures.inquiry import ok, save
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def test_withdraw_reordered_rows_keeps_independent_edits_and_other_question(saved_csv):
    client, service, owner, rid, run, _ = saved_csv
    root = "/api/researches/" + rid

    def link(rows, purpose):
        target = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=rows)
        return dict(target=target, role="challenge", purpose=purpose)

    first = link([0], "原先的反例")
    pair = link([1, 0], "同时核查")
    question = dict(kind="question", text="语序是否一致？", evidence_uses=[first])
    original = save(client, root, question)
    other = save(client, root, dict(question, text="另一问题", evidence_uses=[pair]))
    store = client.app.state.assistant.store
    request = StartTask(**op(expected_version=ok(client.get(root))["version"], question="核查两行"))
    task = store.command(owner, rid, "start", request)
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    proposed = inquiry.save(
        service,
        owner,
        rid,
        inquiry.SaveInquiry(
            **op(
                subject_id=original["id"],
                expected_version=original["version"],
                content=dict(question, evidence_uses=[first, pair]),
            )
        ),
        task_context={"task_id": task["id"], "generation": task["generation"]},
    )
    # Another window removes the first row, reverses the pair and adds a separate citation.
    updated = save(
        client,
        root,
        dict(
            question,
            text="组内语序是否一致？",
            evidence_uses=[
                link([0, 1], "同时核查"),
                link([1], "研究者选定的例外"),
            ],
        ),
        proposed,
    )
    event = store.summaries(owner, rid)[0].editable_message
    replace_message(
        store, owner, rid, ReplaceUserMessage(**op(event_id=event.event_id, text="只读表"))
    )

    current = inquiry.versions(service, owner, rid, original["id"])[0]
    assert current.content.text == updated["content"]["text"]
    (survivor,) = current.content.evidence_uses
    assert survivor.model_dump(mode="json") == updated["content"]["evidence_uses"][1]
    trace = ok(client.post(root + "/evidence/trace", json=first["target"]))
    assert [u["target"]["id"] for u in trace["uses"] if u["target"]["kind"] == "inquiry"] == [
        other["id"]
    ]
    turns = ok(client.get(root + "/history/turns"))["turns"]
    (source,) = [s for t in turns for s in t["sources"] if s["ref"]["kind"] == "code"]
    assert {u["question_id"]: u["reading"]["row_indices"] for u in source["current_uses"]} == {
        original["id"]: [1],
        other["id"]: [1, 0],
    }


def test_chart_addresses_are_indivisible_in_direct_links_and_comparisons():
    def chart(marks, members, denominator):
        return dict(
            kind="code",
            id="chart",
            artifact_name="counts.view.json",
            selection_ids=marks,
            member_focus=dict(
                run_id="table",
                artifact_name="rows.csv",
                role="numerator",
                row_indices=members,
                reference_rows=denominator,
            ),
        )

    before = chart(["a", "b"], [0, 1], [0, 1, 2])
    reordered = chart(["b", "a"], [1, 0], [2, 0, 1])
    different = chart(["b", "a"], [1, 0], [2, 0, 1, 3])
    previous = dict(target=before, role="check", purpose="助手的说明")
    edited = dict(previous, target=reordered, purpose="研究者的说明")
    original = dict(previous, purpose="初始说明")
    assert _reapply([previous], [edited], [original]) == [edited]
    assert _reapply([before], [reordered, different], []) == [different]
    assert _reapply([before], [reordered, different], [before]) == [reordered, different]


def test_withdrawal_keeps_upload_selection_unless_chart_or_original_is_lost():
    target = dict(kind="code", id="chart", artifact_name="chart.view.json", selection_ids=["a"],
                  member_focus=dict(upload=dict(file_id="original", filename="data.csv",
                                                sha256="b"*64),
                                    row_indices=[1, 0], role="records"))
    assert not _lost_original(target, {"unrelated"}, {("chart", "data.csv")})
    assert _lost_original(target, {"original"}, set())
    assert _lost_original(target, set(), {("chart", "chart.view.json")})


def test_readded_link_does_not_restore_a_duplicate_with_its_old_purpose():
    target = dict(kind="code", id="run", artifact_name="data.csv", row_indices=[0])
    original = dict(target=target, role="check", purpose="旧检查")
    readded = dict(original, purpose="独立重加并修订的检查")
    assert _reapply([], [readded], [original]) == [readded]
