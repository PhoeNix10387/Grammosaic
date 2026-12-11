"""Original saved result delivery through the production worker, with an inert model."""

# ruff: noqa: F401,F811
import json

import pytest

from grammosaic.app.research.user_messages import read_user_message
from grammosaic.app.storage import RelationshipJobRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.memory import snapshot
from grammosaic.assistant.tasks.store import TaskCommand
from grammosaic.assistant.workflows.result_reading import located_facts
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.modeling.methods import additive_service
from grammosaic.modeling.methods.category_probabilities import produce_category_probabilities
from grammosaic.research.delegations import begin, feedback
from tests.fixtures.assistant.actions import (
    action_lab,
    artifact,
    clients,
    finish,
    owned,
    run_script,
    start,
    target,
)
from tests.fixtures.assistant.native import response
from tests.fixtures.assistant.relationships import install_synthetic_measurements
from tests.fixtures.modeling.additive_saved import frozen
from tests.fixtures.workspace import op


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """Synthetic mixed input and saved probability output, without R or fitting."""
    with monkeypatch.context() as setup_patch:
        directory, view, reader, spec = frozen(tmp_path, setup_patch)
        run = tmp_path / "run"
        result = additive_service.fit_saved(directory, run, expected_input_id=view.input_id)

    def joint(meta, rows, request):
        keys = sorted({row["language_object_key"] for row in rows})
        return dict(
            input_id=view.input_id,
            result_id=result.result_id,
            seed=request["seed"],
            complete_joint=True,
            language_keys=keys,
            language_linear_predictors=[[v] * len(keys) for v in (-1, 0, 1)],
            category_coefficients={
                item["parameter"]: [i - 1, i, i + 2]
                for term in meta["terms"]
                if term.get("representation") == "index_variables"
                for i, item in enumerate(term["index_variable_mapping"])
            },
            continuous_coefficients={
                term["parameter"]: [-0.8, 0.2, 1.1]
                for term in meta["terms"]
                if term["kind"] == "continuous"
            },
            sampling={"method": "synthetic_only"},
        )

    produce_category_probabilities(
        directory,
        run,
        expected_input_id=view.input_id,
        expected_result_id=result.result_id,
        draws=3,
        seed=5,
        joint_draw_provider=joint,
    )
    monkeypatch.setattr(
        "tests.fixtures.assistant.relationships.reader_and_spec", lambda *a: (reader, spec)
    )
    return directory, run, view.input_id, result.result_id


@pytest.mark.parametrize(
    "read_diagnostics,stop_delivery", [(False, False), (True, False), (True, True)]
)
def test_saved_result_delivery_survives_a_progress_reply(
    action_lab, read_diagnostics, stop_delivery, monkeypatch
):
    o = action_lab
    target(o)
    measurements = install_synthetic_measurements(
        o.service.research.evidence, o.reader, monkeypatch
    )
    with o.service.database.session() as session:
        record = session.get(ResearchRecord, o.research["id"])
        o.workspace_plan = {
            **o.workspace_plan,
            "variables": [
                {**value, "measurement": measurements[value["measurement"]["id"]]}
                for value in o.workspace_plan["variables"]
            ],
        }
        record.payload = {
            **record.payload,
            "plans": [o.workspace_plan],
            "materials": o.workspace_plan["variables"],
        }
        session.commit()
    original = start(o, "Run this plan and explain its result")
    with o.service.database.session() as session:
        record = session.get(ResearchRecord, o.research["id"])
        source = session.get(TaskRow, original["id"])
        work = begin(
            session,
            record,
            o.workspace_plan,
            session.get(RelationshipJobRow, "saved-run"),
            "run",
            source=source,
            message=read_user_message(session, source),
            deliverable="analysis_result",
        )
        session.commit()

    # The submission turn already handed off the run. Its delegation still awaits delivery.
    finish(o, original)
    progress = start(o, "How is the original work going?")
    try:
        reply = run_script(
            o,
            progress,
            [
                lambda: {
                    "step": {"kind": "answer", "text": "The original delivery remains pending."},
                }
            ],
        )
    except AssertionError as error:
        raise AssertionError(
            o.runtime.store.events(o.owner, o.research["id"], progress["id"])
        ) from error
    assert reply["status"] == "succeeded"
    assert (
        o.service.research.get(o.owner, o.research["id"])["delegations"][0]["status"] == "waiting"
    )

    feedback(o.service.research, "run", "saved-run", 1)
    assert len(o.submitted) == 1
    delivery = o.submitted[0]
    assert delivery["background_delivery"] and delivery["delegation_id"] == work["id"]

    probability_facts = []

    def explain():
        observed = artifact(o, delivery, "analysis.result")
        assert observed["input"] == {
            "result_id": "saved-result",
        }
        model = compact(observed)["data"]
        native_context = json.dumps(calls[-1]["input"])
        assert "category_probabilities" in native_context and "continuous" in native_context
        probabilities = model["category_probabilities"]
        assert probabilities["status"] == "complete"
        assert probabilities["result"]["categories"]
        assert probabilities["result"]["continuous"][0]["difference"] is not None
        for prefix in (
            "/category_probabilities/result/differences/",
            "/category_probabilities/result/continuous/",
        ):
            probability_facts.append(
                next(
                    item["id"]
                    for item in located_facts(observed["data"]["value"], observed["result_ref"])
                    if item["pointer"].startswith(prefix)
                )
            )
        assert model["facts"]["state"] == "not_expanded"
        assert model["facts"]["records"] == len(observed["data"]["value"]["facts"])
        assert set(probability_facts) <= {
            fact["id"] for fact in located_facts(observed["data"]["value"], observed["result_ref"])
        }
        diagnostic_claims = []
        if read_diagnostics:
            diagnostic = artifact(o, delivery, "analysis.predictive")
            assert diagnostic["data"]["value"]["status"] == "not_performed"
            diagnostic_claims.append(
                {
                    "text": "The original posterior predictive check was not performed.",
                    "basis": "program_fact",
                    "evidence_refs": [diagnostic["result_ref"]],
                    "qualification": "Saved execution status only; no check was computed.",
                }
            )
        return {
            "step": {
                "kind": "finish",
                "report": {
                    "text": "Original saved result read by the deterministic substitute.",
                    "claims": diagnostic_claims,
                    "result_interpretations": [
                        {
                            "result_ref": observed["result_ref"],
                            "fact_refs": probability_facts,
                            "contrast_names": model["contrast_names"],
                            "claims": [
                                {
                                    "text": "Explanation bound to the original saved input.",
                                    "basis": "inference",
                                    "qualification": "Synthetic state-flow check only.",
                                    "analysis_fact_refs": probability_facts,
                                    "evidence_refs": probability_facts,
                                }
                            ],
                            "limitations": ["No scientific inference was evaluated."],
                        }
                    ],
                },
            }
        }

    decisions = []
    if read_diagnostics:
        decisions.extend(
            [
                lambda: {"step": {"kind": "skill", "name": "analysis", "part": "diagnostics"}},
                lambda: {"step": {"kind": "tools", "names": ["analysis.predictive"]}},
                lambda: {
                    "step": {
                        "kind": "tool",
                        "name": "analysis.predictive",
                        "arguments": {
                            "input_job_id": "input-job",
                            "kind": "posterior",
                            "result_id": "saved-result",
                        },
                    }
                },
            ]
        )
    decisions.append(
        lambda: {
            "step": {
                "kind": "tool",
                "name": "evidence.result",
                "arguments": {"result_ref": artifact(o, delivery, "analysis.result")["result_ref"]},
            }
        }
    )
    decisions.append(lambda: {"step": {"kind": "tools", "names": ["workspace.plan.read"]}})
    decisions.append(
        lambda: {
            "step": {
                "kind": "tool",
                "name": "workspace.plan.read",
                "arguments": {"plan_id": work["plan"]["id"], "part": "method"},
            }
        }
    )
    decisions.append(explain)
    calls, replies = [], []

    class Client:
        client = None

        async def respond(self, **kwargs):
            calls.append(kwargs)
            value = response(decisions.pop(0)())
            replies.append(value)
            if stop_delivery and not decisions:
                current = o.runtime.store.get(o.owner, o.research["id"], delivery["id"])
                o.runtime.store.command(
                    o.owner,
                    o.research["id"],
                    "stop",
                    TaskCommand(**op(expected_version=current["version"])),
                    delivery["id"],
                )
            return value, {"source": "synthetic_native_response"}

        async def close(self):
            pass

    o.runtime.client_factory = Client
    o.runtime._execute(o.owner, o.research["id"], delivery)
    final = o.runtime.store.get(o.owner, o.research["id"], delivery["id"])
    assert not decisions
    assert artifact(o, delivery, "workspace.plan.read")["data"]["value"] == work["plan"]
    if read_diagnostics:
        diagnostic = artifact(o, delivery, "analysis.predictive")
        assert diagnostic["input"]["input_job_id"] == "input-job"
        assert diagnostic["input"]["result_id"] == "saved-result"
        assert diagnostic["data"]["value"]["input_id"] == o.input_id
        assert diagnostic["data"]["value"]["content_result_id"] == o.result_id
        predictive_reply = next(
            reply
            for reply in replies
            if any(item.get("name") == "analysis__predictive" for item in reply["output"])
        )
        call_id = predictive_reply["output"][0]["call_id"]
        feedback_item = next(
            item
            for call in calls
            for item in call["input"]
            if item.get("type") == "function_call_output" and item["call_id"] == call_id
        )
        assert json.loads(feedback_item["output"])["status"] == "ok"
    if stop_delivery:
        assert final["status"] == "stopped"
        assert final["result"] is None
        shared = o.service.research.get(o.owner, o.research["id"])["delegations"][0]
        assert shared["status"] == "stopped"
        assert shared["result"]["result_handle"] == "saved-result"
        assert not o.service.executor.calls
        return
    assert final["status"] == "succeeded", final["error"]
    shared = o.service.research.get(o.owner, o.research["id"])["delegations"][0]
    assert shared["id"] == work["id"] and shared["status"] == "completed", final["result"].get(
        "delivery"
    )
    assert shared["task_id"] == delivery["id"]
    assert shared["result"]["result_handle"] == "saved-result"
    assert len(final["result"]["result_interpretations"]) == 1
    assert not o.service.executor.calls

    with o.service.database.session() as session:
        memory = snapshot(session, session.get(ResearchRecord, o.research["id"]))
    entries = [entry for entry in memory.entries if entry.source_task == delivery["id"]]
    explanation = next(entry for entry in entries if entry.basis == "inference")
    assert set(probability_facts) <= set(explanation.evidence_refs)
    assert explanation.qualification == "Synthetic state-flow check only."
    assert "No scientific inference was evaluated." in explanation.limitations
    assert o.input_id in explanation.text and o.result_id in explanation.text


@pytest.mark.parametrize("also_explains_fit", [False, True])
def test_question_gets_next_slot_and_only_explicit_fit_delivery_retires_reader(
    action_lab, monkeypatch, also_explains_fit
):
    import asyncio
    import threading

    from grammosaic.assistant.tasks.runtime import AssistantRuntime

    o = action_lab
    target(o)
    rid = o.research["id"]
    with o.service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        begin(
            session,
            record,
            o.workspace_plan,
            session.get(RelationshipJobRow, "saved-run"),
            "run",
            deliverable="analysis_result",
        )
        session.commit()

    entered, release = threading.Event(), threading.Event()
    order = []

    class Inert:
        async def close(self):
            pass

        async def respond(self, **args):
            user = "pending_fit_explanation" in json.dumps(args["input"])
            role = "question" if user else "background"
            order.append(role)
            count = order.count(role)
            if role == "background" and count == 1:
                entered.set()
                assert await asyncio.to_thread(release.wait, 15)
                step = {"kind": "skill", "name": "analysis", "part": "binary-results"}
            elif user and also_explains_fit and count == 1:
                step = {
                    "kind": "tool",
                    "name": "analysis.result",
                    "arguments": {"result_id": "saved-result", "reading": "findings"},
                }
            else:
                step = {
                    "kind": "finish",
                    "disposition": "answer",
                    "text": "Answer based on the saved synthetic observations.",
                }
                if user:
                    step["explained_pending_fit"] = also_explains_fit
            return response({"step": step}), {}

    runtime = o.runtime
    runtime.client_factory = Inert
    submit = AssistantRuntime.submit.__get__(runtime)
    monkeypatch.setattr(
        runtime,
        "submit",
        lambda who, study, task: None if task.get("worker") else submit(who, study, task),
    )
    try:
        feedback(o.service.research, "run", "saved-run", 1)
        background = o.service.research.get(o.owner, rid)["delegations"][0]["task_id"]
        future = runtime.active[background, 1]
        assert entered.wait(10)
        question = start(
            o, "看一下结果" if also_explains_fit else "什么是语法性别？", references=[]
        )
        runtime.submit(o.owner, rid, question)
        user_future = runtime.active[question["id"], 1]
        release.set()
        future.result(timeout=20)
        user_future.result(timeout=20)
        delivery = o.service.research.get(o.owner, rid)["delegations"][0]
        assert delivery["status"] == "completed"
        assert delivery["task_id"] == (question["id"] if also_explains_fit else background)
        assert runtime.store.get(o.owner, rid, question["id"])["status"] == "succeeded"
        assert order == (
            ["background", "question", "question"]
            if also_explains_fit
            else ["background", "question", "background"]
        )
    finally:
        release.set()


def test_discussion_can_deliver_a_published_fit_while_checks_continue(action_lab):
    from grammosaic.research.delegations import complete_fit_in_discussion, pending_fit_delivery

    o = action_lab
    target(o)
    rid = o.research["id"]
    question = start(o, "解释已经能看的结果", references=[])
    with o.service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        run = session.get(RelationshipJobRow, "saved-run")
        run.status = "running"
        begin(session, record, o.workspace_plan, run, "run", deliverable="analysis_result")
        pending = pending_fit_delivery(session, record)
        assert pending and pending["result_handle"] == run.payload["result_handle"]
        user = session.get(TaskRow, question["id"])
        complete_fit_in_discussion(
            session, o.service.research, user, {**pending, "input_id": "different-input"}
        )
        assert record.payload["delegations"][-1]["status"] == "waiting"
        complete_fit_in_discussion(session, o.service.research, user, pending)
        assert (
            run.status == "running" and record.payload["delegations"][-1]["status"] == "completed"
        )
        run.status = "succeeded"
        session.commit()
    feedback(o.service.research, "run", "saved-run", 1)
    assert o.submitted == []
