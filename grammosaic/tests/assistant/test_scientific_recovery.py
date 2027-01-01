"""Recover the current research goal separately from a branch and its prior wording."""

import pytest

from grammosaic.research.objects import SaveResearchGoal
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion, context, reading
from tests.fixtures.inquiry import decide, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


@pytest.mark.parametrize("lost_thread", [False, True])
def test_corrected_goal_and_local_objection_reopen_the_original_row(
    action_lab, saved_csv, lost_thread
):
    client, service, owner, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    root = action_lab.root
    goal = "只核对独立观察的计数单位。"
    service.save_goal(owner, study, SaveResearchGoal(**op(
        expected_version=service.get(owner, study)["version"], text=goal
    )))
    row = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0])
    seed(service, study, "count", [row])
    coding, observations = [
        save(client, root, dict(kind="question", text=text))["id"]
        for text in ("编码一致吗？", "可以算作两次吗？")
    ]
    other = decide(client, root, "apply", question_id=coding, record_id="count")
    objection = dict(
        role="challenge", source=row, reason="转引相同例句。",
        impact="不能作为独立记录。", distinguish_by="核查原例句编号。",
    )
    decision = decide(
        client, root, "apply", question_id=observations, record_id="count",
        evidence_roles=[objection],
    )
    log.compact = not lost_thread
    parent = log.ask("看观察数。", inquiry_id=observations)
    action_lab.runtime.store.recover()
    log.compact = False
    log.lose = lost_thread

    def original(request):
        [answer] = reading(request)["judgments"]["answers"]
        [role] = answer["evidence_roles"]
        return role["read"]

    arguments = {"part": "judgments", "question_id": observations}
    log.steps = [{"kind": "tool", "name": "workspace.read", "arguments": arguments}]
    log.read = original
    log.ask("继续核对。", parent_id=parent)
    opening, judgments, _ = log.requests[-3:]
    if lost_thread:
        inquiry = context(opening)["inquiry"]
        state = context(opening)["research_state"]
    else:
        changes = opening["input"][1]["content"]["research_state_changes"]
        inquiry = next(c["value"] for c in changes if c["path"] == ["inquiry"])
        state = {
            c["path"][1]: c["value"] for c in changes
            if len(c["path"]) == 2 and c["path"][0] == "research_state" and "value" in c
        }
    assert inquiry["read"] == {"tool": "workspace.read", "arguments": arguments}
    assert inquiry["focus"] == observations
    [finding] = inquiry["findings"]
    assert finding["decision_id"] == decision["id"] and finding["status"] == "pending"
    assert finding["argument_roles"] == ["challenge"]
    assert other["id"] not in str(inquiry)
    assert state["question"] == goal
    assert state["goal_origin"]["actor"] == "user"
    [answer] = reading(judgments)["judgments"]["answers"]
    [role] = answer["evidence_roles"]
    assert role["distinguish_by"] == objection["distinguish_by"]
    log.assert_original(run)
