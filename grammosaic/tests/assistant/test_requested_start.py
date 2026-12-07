"""Strict semantic responses through actual owned start/continuation tools; no numerical work."""

# ruff: noqa: F401,F811
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from grammosaic.app.research import action_contracts as host
from grammosaic.app.storage import (
    EventRow,
    RelationshipPlanRow,
    ResearchActionRow,
    ResearchRecord,
    TaskRow,
)
from grammosaic.assistant.tasks.actions import read_user_request, recover_actions
from grammosaic.assistant.tasks.store import TaskCommand
from grammosaic.assistant.tools.handlers.actions import ActionHandoff
from grammosaic.assistant.workflows.capabilities import discoverable_tools
from grammosaic.assistant.workflows.runner import Decision, Report
from tests.fixtures.assistant.actions import (
    action_lab,
    artifact,
    call,
    choose,
    clients,
    owned,
    post,
    run_script,
    saved,
    start,
    step,
    target,
    task,
    tools,
)
from tests.fixtures.assistant.native import response as native_response
from tests.fixtures.workspace import op


def assert_no_action_continuation(o):
    # Independent reviewers can be queued when a saved plan enters the turn.
    assert all((item.get("worker") or {}).get("review") for item in o.submitted)


def semantic_worker(o, row, classification, *, before_response=None, target_id=None):
    prompts = []

    class Client:
        client = None

        async def respond(self, **kwargs):
            prompts.append(kwargs)
            if before_response:
                before_response()
            value = Decision.model_validate(
                {"step": {"kind": "start", "target": target_id, "excerpt": row["question"]}}
                if classification == "start"
                else {"step": {"kind": "answer", "text": "仅讨论，未开始分析。"}}
            )
            return native_response(value), {"source": "synthetic_strict_response"}

        async def close(self):
            pass

    o.runtime.client_factory = Client
    o.runtime._execute(o.owner, o.research["id"], row)
    final = task(o, row["id"])
    if final["status"] == "failed":
        events = o.runtime.store.events(o.owner, o.research["id"], row["id"])
        print([e["data"] for e in events if e["kind"] == "error"])
    return final, prompts


def test_scientific_start_rejection_reaches_the_next_model_step(action_lab, monkeypatch):
    from grammosaic.app.preparations.review import FrozenAccessError
    from grammosaic.data.samples.frozen_review_types import PublicIssue

    o = action_lab
    target(o)
    row = start(o, "按当前方案开始。")
    issue = PublicIssue(
        code="invalid_category_selection",
        stage="design_binding",
        category="method",
        message="所选类别包含来源缺失码；请使用原定义中的实质类别。",
        unit="variable",
        reference="dplace:X",
        responsibility="researcher",
    )

    def rejected(*args):
        raise FrozenAccessError("invalid_frozen_query", status_code=422, issues=[issue])

    monkeypatch.setattr(o.actions, "start_requested", rejected)
    calls = []

    class Client:
        client = None

        async def respond(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                step = {"kind": "start", "target": None, "excerpt": row["question"]}
            else:
                feedback = json.loads(kwargs["input"][-1]["output"])
                assert feedback["status"] == "error"
                assert feedback["error"]["code"] == "invalid_input"
                assert "invalid_category_selection" in feedback["error"]["message"]
                assert issue.message in feedback["error"]["message"]
                assert "action_outcome_unknown" not in feedback["error"]["message"]
                step = {"kind": "answer", "text": issue.message}
            return native_response({"step": step}), {}

        async def close(self):
            pass

    o.runtime.client_factory = Client
    o.runtime._execute(o.owner, o.research["id"], row)
    final = task(o, row["id"])
    assert final["status"] == "succeeded", final["error"]
    assert final["result"]["text"] == issue.message
    assert len(calls) == 2 and not o.service.executor.calls
    assert_no_action_continuation(o)


@pytest.mark.parametrize("edit_second_plan", [False, True])
def test_same_turn_complete_design_save_then_start_uses_saved_receipt(
    action_lab, monkeypatch, edit_second_plan
):
    from grammosaic.app.storage import PreparationRow
    from grammosaic.research.materials import derive_scope
    from grammosaic.research.preparation_adoptions import freeze_preparation

    o = action_lab
    target(o)
    first_plan = o.workspace_plan
    target(o)
    second_plan = o.workspace_plan
    o.workspace_plan = first_plan
    monkeypatch.setattr(o.actions.research.evidence, "measurements", lambda values: None)
    # This checks the initial queue path; ready-preparation reuse has its own tests.
    for plan in (first_plan, second_plan):
        plan.update(preparation_job_id=None, analysis_plan_id=None)
        identities = {
            material["id"].removeprefix("material-"): material["measurement"]["id"]
            for material in plan["variables"]
        }
        plan["definition"] = {
            **plan["definition"],
            "y_id": identities[plan["definition"]["y_id"]],
            "terms": [
                {**term, "variable_id": identities[term["variable_id"]]}
                for term in plan["definition"]["terms"]
            ],
        }
    with o.service.database.session() as session:
        record = session.get(ResearchRecord, o.research["id"])
        record.payload = {
            **record.payload,
            "bag": [material["id"] for material in o.workspace_plan["variables"]],
            "plans": [first_plan, second_plan],
        }
        session.commit()
    row = start(o, "完善附件 A 的截距先验，然后运行 A。")
    message_event_id = o.actions.user_request(
        o.owner,
        o.research["id"],
        host.ActionContext(task_id=row["id"], generation=row["generation"]),
    ).event_id
    design = deepcopy(o.workspace_plan["definition"])
    design["intercept_prior"]["center"] = 0.25
    native_design = {
        **design,
        "y_codes": [
            {"code_id": code_id, "value": value} for code_id, value in design["y_codes"].items()
        ],
    }
    prepared = []

    def prepare(session, owner, rid, command):
        assert command.workspace_plan_id == o.workspace_plan["id"]
        prep = session.get(PreparationRow, "preparation-job")
        record = session.get(ResearchRecord, rid)
        execution, _, _ = freeze_preparation(
            session,
            record,
            prep.id,
            o.workspace_plan["variables"],
            {"scope": derive_scope(o.workspace_plan["variables"]).model_dump(mode="json")},
        )
        prep.status = "queued"
        prep.payload = {
            **prep.payload,
            "status": "queued",
            "input": {
                **prep.payload["input"],
                "execution_input": execution.model_dump(mode="json"),
            },
        }
        return prep.payload, True

    monkeypatch.setattr(o.service.preparations, "create_in_session", prepare)
    monkeypatch.setattr(o.service.preparations, "dispatch", lambda job: prepared.append(job))
    # This queue-identity check uses a synthetic preparation and does not activate
    # installed scientific assets; their readiness is exercised independently.
    monkeypatch.setattr(o.service.preparations.assets, "ready", lambda: SimpleNamespace())
    decisions = [
        lambda: {"step": {"kind": "skill", "name": "analysis", "part": "binary-design"}},
        lambda: {"step": {"kind": "tools", "names": ["workspace.plan.save"]}},
        lambda: step(
            "workspace.plan.save",
            plan_id=o.workspace_plan["id"],
            expected_version=1,
            title=o.workspace_plan["title"],
            question=o.workspace_plan["question"],
            variables=[material["id"] for material in o.workspace_plan["variables"]],
            definition=native_design,
            objective=o.workspace_plan["objective"],
            outputs=o.workspace_plan["outputs"],
        ),
    ]
    if edit_second_plan:
        decisions.append(
            lambda: step(
                "workspace.plan.save",
                plan_id=second_plan["id"],
                expected_version=1,
                title=second_plan["title"],
                question=second_plan["question"],
                variables=[material["id"] for material in second_plan["variables"]],
                definition=native_design,
                objective=second_plan["objective"],
                outputs=second_plan["outputs"],
            )
        )
    decisions.append(
        lambda: {
            "step": {
                "kind": "start",
                "target": o.workspace_plan["id"],
                "excerpt": "运行 A",
            }
        }
    )
    final = run_script(o, row, decisions)
    assert final["status"] == "stopped", final["error"]
    assert prepared, json.dumps(
        [
            event["data"]
            for event in o.runtime.store.events(o.owner, o.research["id"], row["id"])
            if event["kind"] in {"tool_completed", "decision"}
        ],
        ensure_ascii=False,
    )
    saved = artifact(o, row, "workspace.plan.save")["data"]["value"]
    saved_plan_ids = {
        value["data"]["value"]["id"]
        for value in o.runtime.store.artifacts(o.owner, o.research["id"], row["id"]).values()
        if value["tool"] == "workspace.plan.save" and value["status"] == "ok"
    }
    assert saved_plan_ids == {
        first_plan["id"],
        *([second_plan["id"]] if edit_second_plan else []),
    }
    assert len(prepared) == 1, saved
    assert saved["version"] == 2 and saved["definition"] == design
    with o.service.database.session() as session:
        prep = session.get(PreparationRow, prepared[0]["id"])
        request = prep.binding["initial_analysis"]
        assert request["workspace_plan_version"] == saved["version"]
        assert request["design"] == {
            **saved["definition"],
            "scope": derive_scope(saved["variables"]).model_dump(mode="json"),
        }
        assert request["user_message_event_id"] == message_event_id


@pytest.mark.parametrize(
    "text,classification",
    [
        ("按当前方案开始。", "start"),
        ("现在就依照这个已经保存的设计跑一遍。", "start"),
        ("当前方案可以开始吗？先解释一下。", "question"),
        ("如果按当前方案开始，会有什么风险？", "hypothesis"),
        ("等我确认编码后再开始，目前只看方案。", "hypothesis"),
        ("不要按当前方案开始。", "negative"),
        ("我撤回刚才的开始要求，现在停止。", "stop"),
        ("请分析这句例子：‘按当前方案开始’。", "none"),
        ("先将先验改为另一种，再运行。", "none"),
    ],
)
def test_saved_semantic_responses_follow_only_actual_unconditional_start(
    action_lab, text, classification
):
    o = action_lab
    target(o)
    row = start(o, text)
    frozen = deepcopy(row["input"])
    final, prompts = semantic_worker(o, row, classification)
    raw = json.loads(prompts[0]["input"][1]["content"])
    assert "text" not in raw["current_request"]
    assert prompts[0]["input"][2] == {"role": "user", "content": text}
    assert final["input"] == frozen
    assert len(o.service.executor.calls) == (1 if classification == "start" else 0)
    if classification == "start":
        assert len(prompts) == 1  # No second model decision/authorization question.
        assert final["status"] == "stopped" and final["result"] is None
        assert_no_action_continuation(o)
        with o.service.database.session() as session:
            receipt = next(
                value.payload
                for value in session.scalars(
                    select(ResearchActionRow).where(
                        ResearchActionRow.research_id == o.research["id"]
                    )
                )
                if value.kind == "receipt" and value.payload["action"] == "start"
            )
            delegation = next(
                value
                for value in session.get(ResearchRecord, o.research["id"]).payload["delegations"]
                if value["source_task_id"] == row["id"]
            )
            assert delegation["status"] == "waiting"
            assert delegation["waiting"]["id"] == receipt["job"]["id"]
            assert delegation["request"] == text
            assert receipt["continuation_task_id"] is None
            event = session.get(EventRow, receipt["user_message_event_id"])
            assert event.task_id == row["id"]
            assert event.payload["data"]["text"] == text
        assert receipt["job"]["kind"] == "run" and receipt["job"]["status"] == "queued"
        assert receipt["job"]["input_job_id"] == "input-job"
        assert not o.runtime.store.write(row["id"], row["generation"], "result", {})
    else:
        assert final["status"] == "succeeded", final["error"]
        assert_no_action_continuation(o)


def test_native_start_hands_off_exact_attached_frozen_input(action_lab, monkeypatch):
    o = action_lab
    row = start(
        o,
        "请使用所附的冻结输入立即拟合。",
        references=[{"kind": "input", "input_job_id": "input-job", "input_id": o.input_id}],
    )
    monkeypatch.setattr(
        o.service, "start_in_session", lambda *args, **kwargs: pytest.fail("Rebuilt frozen input")
    )
    final, prompts = semantic_worker(o, row, "start")
    assert final["status"] == "stopped" and final["result"] is None
    assert final["generation"] == row["generation"] + 1
    assert len(prompts) == len(o.service.executor.calls) == 1
    with o.service.database.session() as session:
        receipt = next(
            receipt.payload
            for receipt in session.scalars(
                select(ResearchActionRow).where(ResearchActionRow.research_id == o.research["id"])
            )
            if receipt.kind == "receipt"
        )
    assert receipt["job"]["kind"] == "run"
    assert receipt["job"]["input_job_id"] == "input-job"
    assert receipt["job"]["input_id"] == o.input_id


def test_native_named_start_keeps_original_plan_target_after_title_edit(action_lab):
    o = action_lab
    target(o)
    row = start(o, "请拟合原名为 Explicit saved plan 的设计。", references=[])

    def rename():
        with o.service.database.session() as session:
            record = session.get(ResearchRecord, o.research["id"])
            plan = o.service.research.plan_from_record(record, o.workspace_plan["id"])
            o.service.research.replace_plan(
                record, {**plan, "title": "新标题", "version": plan["version"] + 1}
            )
            session.commit()

    final, prompts = semantic_worker(
        o, row, "start", before_response=rename, target_id=o.workspace_plan["id"]
    )
    assert final["status"] == "stopped" and final["result"] is None
    assert len(prompts) == len(o.service.executor.calls) == 1


@pytest.mark.parametrize("origin", ["initial_question", "user"])
def test_latest_start_requires_target_and_host_continuation_cannot_authorize(action_lab, origin):
    from grammosaic.app.research.contracts import CreateResearch
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements

    o = action_lab
    o.research = o.service.research.command(
        o.owner, "create", CreateResearch(**op(question="新问题"))
    )
    row = start(o, "按当前方案开始。", origin=origin)
    final, prompts = semantic_worker(o, row, "start")
    assert final["status"] == "waiting_for_input"
    assert len(prompts) == 1
    surface = {tool["name"]: tool for tool in prompts[0]["tools"]}
    methods = str(prompts[0]["input"])
    assert all(family in methods for family in ("Bernoulli", "Gaussian", "ordinal"))
    assert "no saved target" in surface["start"]["description"]
    assert final["result"]["disposition"] == "wait_researcher"
    (question,) = o.actions.pending_questions(o.owner, o.research["id"], task_id=row["id"])
    assert question.blocking and question.question == final["result"]["question"]
    assert "希望通过这项分析了解什么" in question.question
    assert not o.service.executor.calls
    tool, ctx = tools(o, row)
    try:
        driver = ResearchAgent(tool, ctx, TaskRequirements(allowed_tools=[]))
        assert "start" not in {f["name"] for f in driver.native_surface()[0]}
    finally:
        tool.close()


def test_status_then_stop_uses_owned_job_generation_not_model_fields(action_lab):
    o = action_lab
    target(o)
    row = start(o, "按当前方案开始。")
    finished, _ = semantic_worker(o, row, "start")
    assert finished["status"] == "stopped"
    assert_no_action_continuation(o)
    with o.service.database.session() as session:
        receipt = next(
            value.payload
            for value in session.scalars(
                select(ResearchActionRow).where(ResearchActionRow.research_id == o.research["id"])
            )
            if value.kind == "receipt" and value.payload["action"] == "start"
        )
    stop = start(o, "停止当前这次分析，保留原结果。")
    decisions = [
        lambda: {"step": {"kind": "tools", "names": ["analysis.job", "analysis.stop_job"]}},
        lambda: step("analysis.job", job_id=receipt["job"]["id"]),
        lambda: step("analysis.stop_job", job_id=receipt["job"]["id"]),
        lambda: {"step": {"kind": "answer", "text": "已停止，原结果保留。"}},
    ]
    final = run_script(o, stop, decisions)
    assert final["status"] == "succeeded", o.runtime.store.events(
        o.owner, o.research["id"], stop["id"]
    )
    stopped = artifact(o, stop, "analysis.stop_job")
    assert stopped["data"]["value"]["status"] == "stopped"
    assert stopped["input"]["expected_generation"] == receipt["job"]["generation"]
