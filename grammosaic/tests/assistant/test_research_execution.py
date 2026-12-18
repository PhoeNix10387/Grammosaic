"""A request is not a scientific specification. Execute only the work actually chosen."""

from grammosaic.assistant.tasks.store import TaskCommand
from tests.fixtures.assistant.actions import (
    action_lab as action_lab,
)
from tests.fixtures.assistant.actions import (
    artifact,
    no_runs,
    run_script,
    start,
    step,
)
from tests.fixtures.assistant.actions import (
    clients as clients,
)
from tests.fixtures.workspace import op


def test_missing_target_can_be_clarified_then_cancelled_without_a_run(action_lab):
    o = action_lab
    row = start(o, "按当前方案开始")
    result = run_script(
        o,
        row,
        [
            lambda: {"step": {"kind": "tools", "names": ["research.ask"]}},
            lambda: step(
                "research.ask",
                question="你希望在哪一组语言上比较哪两个特征？",
                rationale="研究中尚未选择材料和比较对象。",
                blocking=True,
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_researcher",
                    "report": {"text": "请先选择比较对象。"},
                }
            },
        ],
    )
    assert result["status"] == "waiting_for_input", [
        e["data"]
        for e in o.runtime.store.events(o.owner, o.research["id"], row["id"])
        if e["kind"] in {"error", "tool_completed", "tool_rejected", "invalid_decision"}
    ]
    assert artifact(o, row, "research.ask")["data"]["value"]["blocking"]
    assert no_runs(o)
    stopped = o.runtime.store.command(
        o.owner,
        o.research["id"],
        "stop",
        TaskCommand(**op(expected_version=result["version"])),
        result["id"],
    )
    assert stopped["status"] == "stopped" and no_runs(o)


def test_explaining_how_to_start_never_triggers_a_calculation(action_lab):
    o = action_lab
    row = start(o, "如果我准备好，是不是可以说‘现在开始拟合’？先不要做。")
    result = run_script(
        o, row, [lambda: {"step": {"kind": "answer", "text": "可以。先确定要比较的材料和问题。"}}]
    )
    assert result["status"] == "succeeded"
    assert no_runs(o) and not o.submitted


def test_open_question_uses_same_rule_before_and_after_binding(action_lab):
    from tests.fixtures.assistant.actions import call

    o = action_lab
    row = start(o, "Please ask before choosing a definition.")
    o.runtime.store.write(row["id"], row["generation"], "progress", {}, status="running")
    missing = call(o, row, "research.ask", **op(question="Which?", rationale="   "))
    assert missing.status == "error" and missing.error.code == "invalid_input"
    observed = call(
        o,
        row,
        "research.ask",
        **op(question="Which measure?", rationale="The two sources cover different units."),
    )
    assert observed.status == "ok" and observed.data["value"]["rationale"]
